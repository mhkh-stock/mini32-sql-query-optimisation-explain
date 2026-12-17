"""Input validation for Mini #32 -- SQL Query Optimisation Pack.

The lessons compare query plans and result hashes, so the input
must be exactly what the pack claims: five SAMPLE CSVs with exact
columns, governed vocabularies, positive integer PKR amounts,
strict ISO dates/timestamps, unique ids (identical re-landed rows
absorbed and counted, conflicting duplicates fail), no orphan
foreign keys, order totals reconciling to their lines
(subtotal = SUM(line_total), total = subtotal - discount +
shipping, line_total = quantity * unit_price), signup on or
before the customer's first order, and payments that match their
order's total. payments.customer_id may be empty (the planted
legacy guest rows) -- that is the one allowed blank, and if it is
present it must reference a real customer.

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
        row = {k.strip(): v.strip() for k, v in raw.items()}
        if not any(row.values()):
            raise ValueError(f"{path.name} line {lineno}: blank row")
        row["_line"] = lineno
        rows.append(row)
    if not rows:
        raise ValueError(f"{path.name}: header only, no data rows")
    return rows


def _int(table, row, field, minimum):
    value = row[field]
    if not _INT.match(value) or int(value) < minimum:
        raise ValueError(
            f"{table}_SAMPLE.csv line {row['_line']}: {field} "
            f"{value!r} is not an integer >= {minimum}")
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
        rows, absorbed = _dedupe(table, rows)
        tables[table], duplicates[table] = rows, absorbed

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

    for p in tables["payments"]:
        _int("payments", p, "payment_id", 1)
        _int("payments", p, "order_id", 1)
        _int("payments", p, "amount_pkr", 1)
        if p["customer_id"] == "":
            p["customer_id"] = None       # legacy guest row, by design
        else:
            _int("payments", p, "customer_id", 1)
            if p["customer_id"] not in customer_ids:
                raise ValueError(
                    f"payments_SAMPLE.csv line {p['_line']}: "
                    f"customer_id {p['customer_id']} has no customer row")
        if p["order_id"] not in order_by_id:
            raise ValueError(
                f"payments_SAMPLE.csv line {p['_line']}: order_id "
                f"{p['order_id']} has no order row (orphan)")
        _date("payments", p, "payment_date")
        if p["amount_pkr"] != order_by_id[p["order_id"]]["total_pkr"]:
            raise ValueError(
                f"payments_SAMPLE.csv line {p['_line']}: amount_pkr "
                f"!= the order's total_pkr")
    return tables, duplicates
