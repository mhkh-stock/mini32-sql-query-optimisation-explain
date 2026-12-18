"""Deterministic SAMPLE data generator for Mini #32.

Swat Valley Stores is a fictional retail store invented for this
pack. Every row is synthetic (seed 321); nothing here is real
client data. The database is deliberately big enough for query
plans to matter (~100k order lines) and deliberately shipped with
NO secondary indexes -- the "as-found" state each lesson starts
from. Planted teaching traps, all documented in data/README.md:

* payments.customer_id is NULL on ~1.2% of rows (legacy guest
  checkout) -- the NOT IN trap in Lesson 6.
* orders is wide (address + note text) -- the SELECT * cost in
  Lesson 9.
* product_name starts with the product type ("Kettle ...") and the
  type word appears nowhere else in the name, so Lesson 4 can prove
  LIKE 'Kettle%' and LIKE '%Kettle%' return the same rows HERE
  (in general they do not -- the lesson says so).
* A few customers / products are much busier than average (skew),
  so selective predicates really are selective.

Run: python3 src/generate_data.py [--outdir DIR]
"""

import argparse
import csv
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = 321
N_CUSTOMERS = 10_000
ACTIVE_CUSTOMERS = 9_200          # ids above this never order;
# some inside the pool are also never picked (1,057 of 10,000
# customers have no order in the shipped SAMPLE data)
N_PRODUCTS = 600
N_ORDERS = 36_000
WINDOW_START = date(2023, 1, 1)
WINDOW_END = date(2025, 12, 31)

FIRST = ["Ahmed", "Fatima", "Ali", "Ayesha", "Bilal", "Hira", "Usman",
         "Maryam", "Hamza", "Zainab", "Omar", "Noor", "Yusuf", "Iqra",
         "Shahid", "Amna", "Tariq", "Sana", "Imran", "Mahnoor"]
LAST = ["Khan", "Malik", "Ahmed", "Raza", "Shah", "Iqbal", "Hussain",
        "Aslam", "Nazir", "Farooq", "Mehmood", "Akhtar", "Siddiqui",
        "Qureshi", "Butt", "Chaudhry"]
CITIES = ["Lahore", "Karachi", "Islamabad", "Peshawar", "Multan",
          "Faisalabad", "Rawalpindi", "Quetta", "Sialkot", "Hyderabad"]
CITY_W = [22, 20, 12, 10, 8, 8, 7, 5, 4, 4]
STREETS = ["Main Boulevard", "Canal Road", "University Road",
           "Station Road", "Mall Road", "Ring Road", "College Road",
           "Bazaar Street", "Garden Town", "Model Town"]
NOTES = [
    "Please deliver after 6pm, ring the bell twice, fragile items inside",
    "Leave with the guard at the gate if nobody answers the door",
    "Call on arrival, the house number is not visible from the street",
    "Gift order, please do not include the price slip in the parcel",
    "Deliver to the office reception on the second floor, ask for admin",
    "Fragile, keep upright, do not stack heavy boxes on top of this one",
    "Customer will collect from the warehouse counter after confirmation",
    "Please pack each item separately, this is a resale order for a shop",
]
# type word is FIRST in product_name and appears nowhere else in it
CATALOGUE = {
    "Kitchen": ["Kettle", "Toaster", "Blender", "Mixer", "Fryer",
                "Cooker", "Grinder"],
    "Home": ["Lamp", "Fan", "Heater", "Vacuum", "Iron", "Curtain"],
    "Electronics": ["Headphones", "Speaker", "Monitor", "Keyboard",
                    "Mouse", "Charger", "Router"],
    "Fitness": ["Dumbbell", "Yogamat", "Treadmill", "Cycle", "Rope"],
    "Beauty": ["Dryer", "Trimmer", "Straightener", "Brush"],
    "Office": ["Chair", "Desk", "Notebook", "Printer", "Shelf"],
}
BRANDS = ["Nordhaus", "Khyber", "Indus", "Mehran", "Sahara", "Baltoro",
          "Ravi", "Chenab", "Jhelum", "Sutlej"]


def write_csv(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def generate(outdir):
    rng = random.Random(SEED)
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    customers, signup = [], {}
    for cid in range(1, N_CUSTOMERS + 1):
        name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        city = rng.choices(CITIES, CITY_W)[0]
        segment = "Wholesale" if rng.random() < 0.12 else "Retail"
        su = date(2022, 1, 1) + timedelta(days=rng.randint(0, 1000))
        signup[cid] = su
        customers.append([cid, name, city, segment,
                          f"customer{cid}@example.pk", su.isoformat()])

    products, price = [], {}
    types = [(cat, t) for cat, ts in CATALOGUE.items() for t in ts]
    for pid in range(1, N_PRODUCTS + 1):
        cat, typ = types[(pid - 1) % len(types)]
        brand = BRANDS[rng.randrange(len(BRANDS))]
        model = f"{chr(65 + rng.randrange(26))}{rng.randint(100, 999)}"
        unit = rng.randrange(8, 400) * 50          # PKR 400 .. 19,950
        price[pid] = unit
        products.append([pid, f"SVS-{pid:04d}",
                         f"{typ} {brand} {model}", cat, brand, unit,
                         f"{cat} range, {brand} model {model}, "
                         f"one year store warranty, boxed with manual"])

    orders, items, payments = [], [], []
    item_id = payment_id = 0
    span_days = (WINDOW_END - WINDOW_START).days
    for oid in range(1, N_ORDERS + 1):
        # skew: low customer ids order far more often
        cid = 1 + int(ACTIVE_CUSTOMERS * rng.random() ** 1.35)
        earliest = max(WINDOW_START, signup[cid])
        room = (WINDOW_END - earliest).days
        # mild growth: later dates a little more likely
        offset = int(room * rng.random() ** 0.95)
        odate = earliest + timedelta(days=offset)
        stamp = (f"{odate.isoformat()} {rng.randint(0, 23):02d}:"
                 f"{rng.randint(0, 59):02d}:{rng.randint(0, 59):02d}")
        status = rng.choices(
            ["Completed", "Cancelled", "Refunded", "Pending"],
            [86, 8, 4, 2])[0]
        channel = rng.choices(["Online", "App", "Store", "Phone"],
                              [35, 30, 25, 10])[0]
        n_lines = rng.choices([1, 2, 3, 4, 5], [22, 30, 26, 14, 8])[0]
        subtotal = 0
        for _ in range(n_lines):
            # skew: low product ids sell far more often
            pid = 1 + int(N_PRODUCTS * rng.random() ** 1.6)
            qty = rng.choices([1, 2, 3], [72, 20, 8])[0]
            unit = price[pid]
            item_id += 1
            items.append([item_id, oid, pid, qty, unit, qty * unit])
            subtotal += qty * unit
        discount = int(subtotal * rng.choices(
            [0, 0.05, 0.10], [70, 20, 10])[0])
        shipping = 0 if subtotal - discount >= 10_000 else 250
        total = subtotal - discount + shipping
        city = rng.choices(CITIES, CITY_W)[0]
        orders.append([oid, cid, stamp, status, channel, city,
                       subtotal, discount, shipping, total,
                       f"House {rng.randint(1, 400)}, "
                       f"{rng.choice(STREETS)}, {city}",
                       rng.choice(NOTES)])
        has_payment = (status in ("Completed", "Refunded")
                       or (status == "Pending" and rng.random() < 0.25))
        if has_payment:
            payment_id += 1
            # ~1.2% legacy guest-checkout rows: customer_id NULL
            pay_cid = "" if rng.random() < 0.012 else cid
            # clamp inside the stated window: a payment for a
            # late-December order must not spill into January
            pdate = min(odate + timedelta(days=rng.randint(0, 2)),
                        WINDOW_END)
            payments.append([payment_id, oid, pay_cid, pdate.isoformat(),
                             rng.choices(["Card", "Cash", "Bank",
                                          "Wallet"], [40, 30, 15, 15])[0],
                             total,
                             "Refunded" if status == "Refunded"
                             else "Paid"])

    write_csv(outdir / "customers_SAMPLE.csv",
              ["customer_id", "customer_name", "city", "segment",
               "email", "signup_date"], customers)
    write_csv(outdir / "products_SAMPLE.csv",
              ["product_id", "sku", "product_name", "category", "brand",
               "unit_price_pkr", "description"], products)
    write_csv(outdir / "orders_SAMPLE.csv",
              ["order_id", "customer_id", "order_date", "status",
               "channel", "warehouse_city", "subtotal_pkr",
               "discount_pkr", "shipping_pkr", "total_pkr",
               "shipping_address", "customer_note"], orders)
    write_csv(outdir / "order_items_SAMPLE.csv",
              ["order_item_id", "order_id", "product_id", "quantity",
               "unit_price_pkr", "line_total_pkr"], items)
    write_csv(outdir / "payments_SAMPLE.csv",
              ["payment_id", "order_id", "customer_id", "payment_date",
               "method", "amount_pkr", "status"], payments)
    return {"customers": len(customers), "products": len(products),
            "orders": len(orders), "order_items": len(items),
            "payments": len(payments)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default=str(ROOT / "data" / "raw"))
    args = ap.parse_args()
    counts = generate(args.outdir)
    print("SAMPLE data (seed 321): " +
          ", ".join(f"{k}={v:,}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
