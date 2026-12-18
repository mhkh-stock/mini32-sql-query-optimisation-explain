"""Input validation for Mini #32 -- SQL Query Optimisation Pack.

The lessons compare query plans and result hashes, so the input
must be exactly what the pack claims: five SAMPLE CSVs with exact
columns, governed vocabularies, positive integer PKR amounts,
strict ISO dates/timestamps, unique ids (identical re-landed rows
absorbed and counted, conflicting duplicates fail -- compared
after integer normalisation, so "0001" and "1" are the same id),
no orphan foreign keys, order totals reconciling to their lines
(subtotal = SUM(line_total), total = subtotal - discount +
shipping, discount never above subtotal, line_total = quantity *
unit_price), signup on or before the customer's first order,
canonical governed cities (Lesson 4's LOWER() rewrite is only
equivalent when city case is canonical, so I enforce that here
instead of assuming it), unique SKUs and customer emails, and
exactly the payment shape the generator produces: at most one
payment per order, none for a Cancelled order, a non-NULL
customer matching the order's customer, payment status matching
order status (Refunded/Refunded, otherwise Paid), payment date
on or after the order date, amount matching the order total.
payments.customer_id may be empty (the planted legacy guest
rows) -- that is the one allowed blank. Integer fields are
bounded to what SQLite can store (money fields to a sane PKR
cap), and padded field values are rejected rather than silently
stripped, so the database holds exactly what the CSV says.

Every failure is a ValueError with a one-line "file line N: reason"
message; build.py turns it into a clean FAIL and leaves the
previous demo.db and outputs untouched.
"""

import csv
import re
from datetime import date, datetime
from pathlib import Path

COLUMNS = {
    "customers": ["customer_id", "customer_name", "city", "segment",
                  "email", "signup_date"],
    "products": ["product_id", "sku", "product_name", "category",
                 "brand", "unit_price_pkr", "description"],
    "orders": ["order_id", "customer_id", "order_date", "status",
               "channel", "warehouse_city", "subtotal_pkr",
               "discount_pkr", "shipping_pkr", "total_pkr",
               "shipping_address", "customer_note"],
    "order_items": ["order_item_id", "order_id", "product_id",
                    "quantity", "unit_price_pkr", "line_total_pkr"],
    "payments": ["payment_id", "order_id", "customer_id",
                 "payment_date", "method", "amount_pkr", "status"],
}
KEYS = {"customers": "customer_id", "products": "product_id",
        "orders": "order_id", "order_items": "order_item_id",
        "payments": "payment_id"}
GOVERNED = {
    ("customers", "segment"): ("Retail", "Wholesale"),
    ("orders", "status"): ("Completed", "Cancelled", "Refunded",
                           "Pending"),
    ("orders", "channel"): ("Online", "App", "Store", "Phone"),
    ("payments", "method"): ("Card", "Cash", "Bank", "Wallet"),
    ("payments", "status"): ("Paid", "Refunded"),
}
_INT = re.compile(r"^[0-9]+$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
# fields allowed to be blank: the planted legacy guest payments
NULLABLE = {("payments", "customer_id")}
# canonical city spellings; Lesson 4 relies on this (see above)
CITIES = ("Lahore", "Karachi", "Islamabad", "Peshawar", "Multan",
          "Faisalabad", "Rawalpindi", "Quetta", "Sialkot",
          "Hyderabad")
INT_FIELDS = {
    "customers": ("customer_id",),
    "products": ("product_id", "unit_price_pkr"),
    "orders": ("order_id", "customer_id", "subtotal_pkr",
               "discount_pkr", "shipping_pkr", "total_pkr"),
    "order_items": ("order_item_id", "order_id", "product_id",
                    "quantity", "unit_price_pkr", "line_total_pkr"),
    "payments": ("payment_id", "order_id", "amount_pkr"),
}
MONEY_FIELDS = {"unit_price_pkr", "subtotal_pkr", "discount_pkr",
                "shipping_pkr", "total_pkr", "line_total_pkr",
                "amount_pkr"}
MAX_SQLITE_INT = 2 ** 63 - 1
# per-order PKR cap: keeps SUM(total_pkr) over any plausible row
# count inside SQLite's signed 64-bit integers
MAX_PKR = 10 ** 12


def _read(path, columns):
    path = Path(path)
    if not path.exists():
        raise ValueError(f"{path.name}: file not found")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{path.name}: not valid UTF-8 text") from None
    lines = text.splitlines()
    if not lines or not lines[0].strip():
        raise ValueError(f"{path.name}: empty file, expected a header row")
    reader = csv.DictReader(lines)
    header = [h.strip() for h in (reader.fieldnames or [])]
    if sorted(header) != sorted(columns) or len(header) != len(columns):
        raise ValueError(
            f"{path.name}: expected columns {columns}, got {header}")
    rows = []
    for lineno, raw in enumerate(reader, start=2):
        if None in raw or any(v is None for v in raw.values()):
            raise ValueError(
                f"{path.name} line {lineno}: row does not have "
                f"{len(columns)} fields")
        row = {}
        for k, v in raw.items():
            if v != v.strip():
                raise ValueError(
                    f"{path.name} line {lineno}: field "
                    f"{k.strip()!r} has leading/trailing whitespace; "
                    f"I reject padded values instead of silently "
                    f"stripping them")
            row[k.strip()] = v
        if not any(row.values()):
            raise ValueError(f"{path.name} line {lineno}: blank row")
        row["_line"] = lineno
        rows.append(row)
    if not rows:
        raise ValueError(f"{path.name}: header only, no data rows")
    return rows


def _int(table, row, field, minimum):
    value = row[field]
    if isinstance(value, int):      # already normalised
        return value
    cap = MAX_PKR if field in MONEY_FIELDS else MAX_SQLITE_INT
    if not _INT.match(value) or not minimum <= int(value) <= cap:
        raise ValueError(
            f"{table}_SAMPLE.csv line {row['_line']}: {field} "
            f"{value!r} is not an integer in [{minimum}, {cap}]")
    row[field] = int(value)
    return row[field]


def _date(table, row, field):
    value = row[field]
    if not _DATE.match(value):
        raise ValueError(
            f"{table}_SAMPLE.csv line {row['_line']}: {field} "
            f"{value!r} is not an ISO date (YYYY-MM-DD)")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(
            f"{table}_SAMPLE.csv line {row['_line']}: {field} "
            f"{value!r} is not a real calendar date") from None


def _dedupe(table, rows):
    """Absorb identical re-landed rows; conflicting duplicates fail."""
    key = KEYS[table]
    seen, kept, absorbed = {}, [], 0
    for row in rows:
        ident = row[key]
        body = {k: v for k, v in row.items() if k != "_line"}
        if ident in seen:
            first_line, first_body = seen[ident]
            if body == first_body:
                absorbed += 1
                continue
            raise ValueError(
                f"{table}_SAMPLE.csv line {row['_line']}: duplicate "
                f"{key} {ident!r} conflicts with line {first_line}")
        seen[ident] = (row["_line"], body)
        kept.append(row)
    return kept, absorbed


def load_inputs(raw_dir):
    """Return (tables, duplicates_absorbed) or raise ValueError.

    tables maps table name -> list of row dicts with integer fields
    converted to int and payments.customer_id None where blank.
    """
    raw_dir = Path(raw_dir)
    tables, duplicates = {}, {}
    for table, columns in COLUMNS.items():
        rows = _read(raw_dir / f"{table}_SAMPLE.csv", columns)
        for row in rows:
            for field in columns:
                if not row[field] and (table, field) not in NULLABLE:
                    raise ValueError(
                        f"{table}_SAMPLE.csv line {row['_line']}: "
                        f"{field} is empty")
            for (t, field), allowed in GOVERNED.items():
                if t == table and row[field] not in allowed:
                    raise ValueError(
                        f"{table}_SAMPLE.csv line {row['_line']}: "
                        f"{field} {row[field]!r} is not one of "
                        f"{list(allowed)}")
            city_field = {"customers": "city",
                          "orders": "warehouse_city"}.get(table)
            if city_field and row[city_field] not in CITIES:
                raise ValueError(
                    f"{table}_SAMPLE.csv line {row['_line']}: "
                    f"{city_field} {row[city_field]!r} is not a "
                    f"canonical governed city {list(CITIES)}")
            # normalise integers BEFORE dedupe so "0001" and "1"
            # are recognised as the same id, not two rows that
            # later crash the SQLite load on the primary key
            for field in INT_FIELDS[table]:
                minimum = 0 if field in ("discount_pkr",
                                         "shipping_pkr") else 1
                _int(table, row, field, minimum)
            if table == "payments":
                if row["customer_id"] == "":
                    row["customer_id"] = None
                else:
                    _int(table, row, "customer_id", 1)
        rows, absorbed = _dedupe(table, rows)
        tables[table], duplicates[table] = rows, absorbed

    seen_email = {}
    for c in tables["customers"]:
        key = c["email"].lower()
        if key in seen_email:
            raise ValueError(
                f"customers_SAMPLE.csv line {c['_line']}: email "
                f"{c['email']!r} duplicates line {seen_email[key]}")
        seen_email[key] = c["_line"]
    seen_sku = {}
    for p in tables["products"]:
        if p["sku"] in seen_sku:
            raise ValueError(
                f"products_SAMPLE.csv line {p['_line']}: sku "
                f"{p['sku']!r} duplicates line {seen_sku[p['sku']]}")
        seen_sku[p["sku"]] = p["_line"]
    for c in tables["customers"]:
        _int("customers", c, "customer_id", 1)
        c["_signup"] = _date("customers", c, "signup_date")
    for p in tables["products"]:
        _int("products", p, "product_id", 1)
        _int("products", p, "unit_price_pkr", 1)
    customer_ids = {c["customer_id"] for c in tables["customers"]}
    product_ids = {p["product_id"] for p in tables["products"]}

    signup = {c["customer_id"]: c["_signup"]
              for c in tables["customers"]}
    for o in tables["orders"]:
        for f in ("order_id", "customer_id", "subtotal_pkr",
                  "total_pkr"):
            _int("orders", o, f, 1)
        for f in ("discount_pkr", "shipping_pkr"):
            _int("orders", o, f, 0)
        if o["customer_id"] not in customer_ids:
            raise ValueError(
                f"orders_SAMPLE.csv line {o['_line']}: customer_id "
                f"{o['customer_id']} has no customer row (orphan)")
        if not _STAMP.match(o["order_date"]):
            raise ValueError(
                f"orders_SAMPLE.csv line {o['_line']}: order_date "
                f"{o['order_date']!r} is not 'YYYY-MM-DD HH:MM:SS'")
        try:
            o["_date"] = datetime.strptime(
                o["order_date"], "%Y-%m-%d %H:%M:%S").date()
        except ValueError:
            raise ValueError(
                f"orders_SAMPLE.csv line {o['_line']}: order_date "
                f"{o['order_date']!r} is not a real timestamp") from None
        if signup[o["customer_id"]] > o["_date"]:
            raise ValueError(
                f"orders_SAMPLE.csv line {o['_line']}: order_date is "
                f"before customer {o['customer_id']}'s signup_date")
        if o["discount_pkr"] > o["subtotal_pkr"]:
            raise ValueError(
                f"orders_SAMPLE.csv line {o['_line']}: discount_pkr "
                f"{o['discount_pkr']} exceeds subtotal_pkr "
                f"{o['subtotal_pkr']}")
        if o["total_pkr"] != (o["subtotal_pkr"] - o["discount_pkr"]
                              + o["shipping_pkr"]):
            raise ValueError(
                f"orders_SAMPLE.csv line {o['_line']}: total_pkr "
                f"{o['total_pkr']} != subtotal - discount + shipping")
    order_by_id = {o["order_id"]: o for o in tables["orders"]}

    line_sum = {}
    for i in tables["order_items"]:
        for f in ("order_item_id", "order_id", "product_id",
                  "quantity", "unit_price_pkr", "line_total_pkr"):
            _int("order_items", i, f, 1)
        if i["order_id"] not in order_by_id:
            raise ValueError(
                f"order_items_SAMPLE.csv line {i['_line']}: order_id "
                f"{i['order_id']} has no order row (orphan)")
        if i["product_id"] not in product_ids:
            raise ValueError(
                f"order_items_SAMPLE.csv line {i['_line']}: "
                f"product_id {i['product_id']} has no product row")
        if i["line_total_pkr"] != i["quantity"] * i["unit_price_pkr"]:
            raise ValueError(
                f"order_items_SAMPLE.csv line {i['_line']}: "
                f"line_total_pkr != quantity * unit_price_pkr")
        line_sum[i["order_id"]] = (line_sum.get(i["order_id"], 0)
                                   + i["line_total_pkr"])
    for o in tables["orders"]:
        if line_sum.get(o["order_id"], 0) != o["subtotal_pkr"]:
            raise ValueError(
                f"orders_SAMPLE.csv line {o['_line']}: subtotal_pkr "
                f"{o['subtotal_pkr']} != sum of its order lines "
                f"{line_sum.get(o['order_id'], 0)}")

    paid_orders = {}
    for p in tables["payments"]:
        _int("payments", p, "payment_id", 1)
        _int("payments", p, "order_id", 1)
        _int("payments", p, "amount_pkr", 1)
        if p["customer_id"] is not None:
            if p["customer_id"] not in customer_ids:
                raise ValueError(
                    f"payments_SAMPLE.csv line {p['_line']}: "
                    f"customer_id {p['customer_id']} has no customer row")
        if p["order_id"] not in order_by_id:
            raise ValueError(
                f"payments_SAMPLE.csv line {p['_line']}: order_id "
                f"{p['order_id']} has no order row (orphan)")
        order = order_by_id[p["order_id"]]
        if p["order_id"] in paid_orders:
            raise ValueError(
                f"payments_SAMPLE.csv line {p['_line']}: order "
                f"{p['order_id']} already has a payment on line "
                f"{paid_orders[p['order_id']]} (one payment per "
                f"order in this pack)")
        paid_orders[p["order_id"]] = p["_line"]
        if order["status"] == "Cancelled":
            raise ValueError(
                f"payments_SAMPLE.csv line {p['_line']}: payment "
                f"for Cancelled order {p['order_id']}")
        if (p["customer_id"] is not None
                and p["customer_id"] != order["customer_id"]):
            raise ValueError(
                f"payments_SAMPLE.csv line {p['_line']}: "
                f"customer_id {p['customer_id']} != the order's "
                f"customer_id {order['customer_id']}")
        expected_status = ("Refunded" if order["status"] == "Refunded"
                           else "Paid")
        if p["status"] != expected_status:
            raise ValueError(
                f"payments_SAMPLE.csv line {p['_line']}: status "
                f"{p['status']!r} != {expected_status!r} for a "
                f"{order['status']} order")
        if _date("payments", p, "payment_date") < order["_date"]:
            raise ValueError(
                f"payments_SAMPLE.csv line {p['_line']}: "
                f"payment_date is before the order date")
        if p["amount_pkr"] != order["total_pkr"]:
            raise ValueError(
                f"payments_SAMPLE.csv line {p['_line']}: amount_pkr "
                f"!= the order's total_pkr")
    return tables, duplicates
