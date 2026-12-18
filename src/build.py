"""Build pipeline for Mini #32 -- SQL Query Optimisation Pack.

Validates the SAMPLE CSVs (src/validate.py), loads them into
SQLite (data/demo.db, gitignored, primary keys only -- the
as-found state), then replays each lesson in lessons/ on a fresh
copy of that database: setup DDL, before query, fix DDL, after
query, with the EXPLAIN QUERY PLAN from the lesson file checked
against the live plan.

Evidence standard (the point of the pack):
* IDENTICAL RESULT proof: SHA-256 over the ordered result rows;
  before/after must match (Lesson 6's buggy NOT IN and Lesson 9's
  shared-columns hash are the stated exceptions).
* WORK REDUCED, deterministic first: rows_examined and
  table_row_fetches are counted equivalents defined per variant
  below. rows_examined = table rows scanned + secondary-index
  entries walked, summed over every access path in the plan,
  correlated searches included (so Lesson 6's NOT EXISTS counts
  the payment-index entries it actually visits, and Lesson 7's
  after counts both indexes). Primary-key probes and the
  ephemeral IN-list probe are not index entries; they show up
  in table_row_fetches instead. table_row_fetches = table rows
  actually read: every row of a table SCAN, one per primary-key
  probe, and -- because SQLite defers the table lookup until a
  non-index column is needed (DeferredSeek) -- one per MATCH
  for a non-covering index, not one per entry walked. A
  covering index fetches none. I corrected three counts on
  18 Dec 2026 after re-auditing this definition against the
  plans: Lesson 4's date-function variant fetches 1,427 rows
  (the June matches), not 36,000; Lesson 6's NOT EXISTS
  examines 18,823, not 10,000 (and its LEFT JOIN twin examines
  42,226 -- it walks every matching payment entry); Lesson 7's
  after examines 105 index entries, not 76. Plan node types
  (SCAN vs SEARCH, COVERING, TEMP B-TREE) are asserted.
* Median-of-5 CPU-time (process_time) is supporting evidence
  only, labelled
  machine-dependent wherever it appears. VM instruction counts
  (sqlite3 progress handler) sit between the two.

Outputs are staged and swapped in only on full success, so a bad
input leaves the previous demo.db and outputs untouched.

Run: python3 src/build.py
"""

import csv
import hashlib
import json
import re
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate import COLUMNS, load_inputs  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

# ------------------------------------------------------------------
# Lesson registry: counted-equivalent work definitions, plan
# assertions, identical-result groups. The SQL itself lives in
# lessons/*.sql (single source of truth); this registry only says
# how to measure and what to assert.
#   examined / fetches: SQL returning one integer, run on the
#     lesson database at that variant's stage.
#   plan_has / plan_lacks: substrings of the joined plan text.
# ------------------------------------------------------------------
C = "SELECT COUNT(*) FROM "
LESSONS = [
    {"stem": "01_missing_index_filter",
     "title": "Missing index on a filter column",
     "pair": ("before", "after"), "identical": [["before", "after"]],
     "variants": {
         "before": {"examined": C + "orders",
                    "fetches": C + "orders",
                    "plan_has": ["SCAN orders", "TEMP B-TREE"],
                    "plan_lacks": ["SEARCH"]},
         "after": {"examined": C + "orders WHERE customer_id = 1",
                   "fetches": C + "orders WHERE customer_id = 1",
                   "plan_has": ["SEARCH orders", "idx_orders_customer_date"],
                   "plan_lacks": ["SCAN", "TEMP B-TREE"]}}},
    {"stem": "02_composite_index_column_order",
     "title": "Composite index column order (equality before range)",
     "pair": ("before", "after"), "identical": [["before", "after"]],
     "variants": {
         "before": {"examined": C + "orders WHERE order_date >= "
                    "'2025-06-01' AND order_date < '2025-07-01'",
                    "fetches": C + "orders WHERE status = 'Refunded' "
                    "AND order_date >= '2025-06-01' "
                    "AND order_date < '2025-07-01'",
                    "plan_has": ["SEARCH orders", "idx_orders_date_status",
                                 "TEMP B-TREE"],
                    "plan_lacks": ["status=?"]},
         "after": {"examined": C + "orders WHERE status = 'Refunded' "
                   "AND order_date >= '2025-06-01' "
                   "AND order_date < '2025-07-01'",
                   "fetches": C + "orders WHERE status = 'Refunded' "
                   "AND order_date >= '2025-06-01' "
                   "AND order_date < '2025-07-01'",
                   "plan_has": ["SEARCH orders", "status=?",
                                "idx_orders_status_date"],
                   "plan_lacks": ["SCAN", "TEMP B-TREE"]}}},
    {"stem": "03_covering_index",
     "title": "Covering index (index-only scan)",
     "pair": ("before", "after"), "identical": [["before", "after"]],
     "variants": {
         "before": {"examined": C + "order_items WHERE product_id = 1",
                    "fetches": C + "order_items WHERE product_id = 1",
                    "plan_has": ["SEARCH order_items", "USING INDEX"],
                    "plan_lacks": ["COVERING"]},
         "after": {"examined": C + "order_items WHERE product_id = 1",
                   "fetches": "SELECT 0",
                   "plan_has": ["SEARCH order_items",
                                "USING COVERING INDEX"],
                   "plan_lacks": ["SCAN", "TEMP B-TREE"]}}},
    {"stem": "04_sargable_predicates",
     "title": "Sargable predicates (function, LIKE, case)",
     "pair": ("before_date_function", "after_date_range"),
     "identical": [["before_date_function", "after_date_range"],
                   ["before_like_contains", "after_like_prefix"],
                   ["before_lower_city", "after_city_equality"]],
     "variants": {
         "before_date_function": {
             # SCAN USING INDEX walks all 36,000 date entries, but
             # DeferredSeek means the table row is read only for
             # the 1,427 June matches whose customer/total columns
             # are actually output
             "examined": C + "orders",
             "fetches": C + "orders WHERE order_date >= '2025-06-01' "
             "AND order_date < '2025-07-01'",
             "plan_has": ["SCAN orders"], "plan_lacks": ["SEARCH"]},
         "after_date_range": {
             "examined": C + "orders WHERE order_date >= '2025-06-01' "
             "AND order_date < '2025-07-01'",
             "fetches": C + "orders WHERE order_date >= '2025-06-01' "
             "AND order_date < '2025-07-01'",
             "plan_has": ["SEARCH orders", "idx_orders_order_date"],
             "plan_lacks": ["SCAN"]},
         "before_like_contains": {
             "examined": C + "products", "fetches": C + "products",
             "plan_has": ["SCAN products"], "plan_lacks": ["SEARCH"]},
         "after_like_prefix": {
             "examined": C + "products WHERE product_name "
             "LIKE 'Kettle%'",
             "fetches": C + "products WHERE product_name "
             "LIKE 'Kettle%'",
             "plan_has": ["SEARCH products", "idx_products_name"],
             "plan_lacks": ["SCAN"]},
         "before_lower_city": {
             "examined": C + "customers", "fetches": C + "customers",
             "plan_has": ["SCAN customers"], "plan_lacks": ["SEARCH"]},
         "after_city_equality": {
             "examined": C + "customers WHERE city = 'Lahore'",
             "fetches": C + "customers WHERE city = 'Lahore'",
             "plan_has": ["SEARCH customers", "idx_customers_city"],
             "plan_lacks": ["SCAN"]}}},
    {"stem": "05_or_in_union",
     "title": "OR -> IN / UNION (and what does the work)",
     "pair": ("before_or_no_index", "after_in"),
     "identical": [["before_or_no_index", "after_in",
                    "extra_or_with_index", "extra_union_all"]],
     "variants": {
         "before_or_no_index": {
             "examined": C + "orders", "fetches": C + "orders",
             "plan_has": ["SCAN orders"], "plan_lacks": ["SEARCH"]},
         "after_in": {
             "examined": C + "orders WHERE status IN "
             "('Refunded', 'Pending')",
             "fetches": C + "orders WHERE status IN "
             "('Refunded', 'Pending')",
             "plan_has": ["SEARCH orders", "idx_orders_status"],
             "plan_lacks": ["SCAN"]},
         "extra_or_with_index": {
             "examined": C + "orders WHERE status IN "
             "('Refunded', 'Pending')",
             "fetches": C + "orders WHERE status IN "
             "('Refunded', 'Pending')",
             "plan_has": ["SEARCH orders", "idx_orders_status"],
             "plan_lacks": ["SCAN"]},
         "extra_union_all": {
             "examined": C + "orders WHERE status IN "
             "('Refunded', 'Pending')",
             "fetches": C + "orders WHERE status IN "
             "('Refunded', 'Pending')",
             "plan_has": ["SEARCH orders", "UNION ALL"],
             "plan_lacks": ["SCAN"]}}},
    {"stem": "06_not_in_vs_not_exists_nulls",
     "title": "NOT IN vs NOT EXISTS (the NULL trap)",
     "pair": ("fixed_not_in", "after_not_exists"),
     "identical": [["fixed_not_in", "after_not_exists",
                    "extra_left_join"]],
     "variants": {
         "buggy_not_in": {
             "examined": "SELECT (SELECT COUNT(*) FROM customers) + "
             "(SELECT COUNT(*) FROM payments)",
             "fetches": "SELECT (SELECT COUNT(*) FROM customers) + "
             "(SELECT COUNT(*) FROM payments)",
             "plan_has": ["SCAN customers", "LIST SUBQUERY",
                          "SCAN payments"],
             "plan_lacks": ["SEARCH"]},
         "fixed_not_in": {
             "examined": "SELECT (SELECT COUNT(*) FROM customers) + "
             "(SELECT COUNT(*) FROM payments "
             "WHERE customer_id IS NOT NULL)",
             "fetches": "SELECT (SELECT COUNT(*) FROM customers) + "
             "(SELECT COUNT(*) FROM payments "
             "WHERE customer_id IS NOT NULL)",
             "plan_has": ["LIST SUBQUERY", "SCAN payments"],
             "plan_lacks": ["SEARCH"]},
         "after_not_exists": {
             # customers scan + one payment-index entry visited
             # per customer who HAS a payment (EXISTS stops at
             # the first match; never-paid customers visit none)
             "examined": "SELECT (SELECT COUNT(*) FROM customers) + "
             "(SELECT COUNT(DISTINCT customer_id) FROM payments "
             "WHERE customer_id IS NOT NULL)",
             "fetches": C + "customers",
             "plan_has": ["SCAN c", "SEARCH p",
                          "idx_payments_customer"],
             "plan_lacks": ["LIST SUBQUERY"]},
         "extra_left_join": {
             # LEFT JOIN cannot stop at the first match: it walks
             # EVERY non-NULL payment entry, so its examined
             # count equals fixed_not_in's -- the saving versus
             # NOT IN is table fetches, not entries examined
             "examined": "SELECT (SELECT COUNT(*) FROM customers) + "
             "(SELECT COUNT(*) FROM payments "
             "WHERE customer_id IS NOT NULL)",
             "fetches": C + "customers",
             "plan_has": ["SCAN c", "SEARCH p", "LEFT-JOIN"],
             "plan_lacks": ["LIST SUBQUERY"]}}},
    {"stem": "07_join_fk_index",
     "title": "Join order and the foreign-key index",
     "pair": ("before", "after"),
     "identical": [["before", "half_fix", "after"]],
     "variants": {
         "before": {
             "examined": C + "order_items",
             # items scan + one orders PK probe per line + one
             # products PK probe per surviving line
             "fetches": "SELECT (SELECT COUNT(*) FROM order_items) * 2 "
             "+ (SELECT COUNT(*) FROM order_items i JOIN orders o "
             "ON o.order_id = i.order_id WHERE o.customer_id = 2)",
             "plan_has": ["SCAN i", "SEARCH o"],
             "plan_lacks": ["idx_items_order"]},
         "half_fix": {
             "examined": "SELECT (SELECT COUNT(*) FROM orders "
             "WHERE customer_id = 2) + "
             "(SELECT COUNT(*) FROM orders "
             "WHERE customer_id = 2) * "
             "(SELECT COUNT(*) FROM order_items)",
             "fetches": "SELECT (SELECT COUNT(*) FROM orders "
             "WHERE customer_id = 2) * "
             "(SELECT COUNT(*) FROM order_items) + "
             "(SELECT COUNT(*) FROM orders WHERE customer_id = 2) + "
             "(SELECT COUNT(*) FROM order_items i JOIN orders o "
             "ON o.order_id = i.order_id WHERE o.customer_id = 2)",
             "plan_has": ["SEARCH o USING INDEX", "SCAN i"],
             "plan_lacks": ["SEARCH i"]},
         "after": {
             # both indexes count: customer 2's order entries
             # plus that customer's line entries
             "examined": "SELECT (SELECT COUNT(*) FROM orders "
             "WHERE customer_id = 2) + "
             "(SELECT COUNT(*) FROM order_items i "
             "JOIN orders o ON o.order_id = i.order_id "
             "WHERE o.customer_id = 2)",
             "fetches": "SELECT (SELECT COUNT(*) FROM orders "
             "WHERE customer_id = 2) + 2 * "
             "(SELECT COUNT(*) FROM order_items i JOIN orders o "
             "ON o.order_id = i.order_id WHERE o.customer_id = 2)",
             "plan_has": ["SEARCH o", "SEARCH i", "idx_items_order"],
             "plan_lacks": ["SCAN"]}}},
    {"stem": "08_group_by_sorted_index",
     "title": "GROUP BY with a sorted covering index",
     "pair": ("before", "after"), "identical": [["before", "after"]],
     "variants": {
         "before": {"examined": C + "orders",
                    "fetches": C + "orders",
                    "plan_has": ["SCAN orders",
                                 "TEMP B-TREE FOR GROUP BY"],
                    "plan_lacks": ["COVERING"]},
         "after": {"examined": C + "orders",
                   "fetches": "SELECT 0",
                   "plan_has": ["SCAN orders USING COVERING INDEX"],
                   "plan_lacks": ["TEMP B-TREE"]}}},
    {"stem": "09_select_only_needed_columns",
     "title": "SELECT only the columns you need",
     "pair": ("before_select_star", "after_narrow_columns"),
     "identical": [["before_select_star", "after_narrow_columns"]],
     "hash_columns": ["order_id", "customer_id", "order_date",
                      "total_pkr"],
     "variants": {
         "before_select_star": {
             "examined": C + "orders WHERE status = 'Completed' AND "
             "order_date >= '2025-06-01' AND order_date < '2025-07-01'",
             "fetches": C + "orders WHERE status = 'Completed' AND "
             "order_date >= '2025-06-01' AND order_date < '2025-07-01'",
             "plan_has": ["SEARCH orders", "USING INDEX"],
             "plan_lacks": ["COVERING", "SCAN"]},
         "after_narrow_columns": {
             "examined": C + "orders WHERE status = 'Completed' AND "
             "order_date >= '2025-06-01' AND order_date < '2025-07-01'",
             "fetches": "SELECT 0",
             "plan_has": ["SEARCH orders", "USING COVERING INDEX"],
             "plan_lacks": ["SCAN", "TEMP B-TREE"]}}},
    {"stem": "10_pagination_offset_vs_keyset",
     "title": "Pagination: OFFSET vs keyset",
     "pair": ("before_offset", "after_keyset"),
     "identical": [["before_offset", "after_keyset"]],
     "variants": {
         "before_offset": {
             # walks OFFSET+LIMIT index entries (capped at the
             # table size); DeferredSeek fetches only the page
             "examined": "SELECT MIN(20020, "
             "(SELECT COUNT(*) FROM orders))",
             "fetches": "SELECT MAX(0, MIN(20, "
             "(SELECT COUNT(*) FROM orders) - 20000))",
             "plan_has": ["SCAN orders USING INDEX idx_orders_newest"],
             "plan_lacks": ["SEARCH"]},
         "after_keyset": {
             "examined": "SELECT MIN(20, COUNT(*)) FROM orders "
             "WHERE (order_date, order_id) < "
             "('2024-10-10 11:29:30', 16710)",
             "fetches": "SELECT MIN(20, COUNT(*)) FROM orders "
             "WHERE (order_date, order_id) < "
             "('2024-10-10 11:29:30', 16710)",
             "plan_has": ["SEARCH orders", "idx_orders_newest"],
             "plan_lacks": ["SCAN"]}}},
]

WRITE_COST_INDEXES = [
    "CREATE INDEX wc_customer ON orders (customer_id, order_date)",
    "CREATE INDEX wc_status_date ON orders (status, order_date)",
    "CREATE INDEX wc_channel ON orders (channel, status)",
    "CREATE INDEX wc_newest ON orders (order_date DESC, order_id DESC)",
    "CREATE INDEX wc_city_total ON orders (warehouse_city, total_pkr)",
]
WRITE_BATCH = 5000


def parse_lesson(path):
    """Split a lesson file into ordered (kind, name, sql) sections.

    Markers are comment lines: -- @setup: name / -- @fix: name /
    -- @query: variant / -- @plan: variant. Comment lines inside a
    section are dropped; what remains must be SQL.
    """
    sections, kind, name, buf = [], None, None, []
    marker = re.compile(r"^--\s*@(setup|fix|query|plan):\s*(\S+)\s*$")
    for line in Path(path).read_text().splitlines():
        m = marker.match(line.strip())
        if m:
            if kind:
                sections.append((kind, name, "\n".join(buf).strip()))
            kind, name, buf = m.group(1), m.group(2), []
        elif kind and not line.strip().startswith("--"):
            buf.append(line)
    if kind:
        sections.append((kind, name, "\n".join(buf).strip()))
    seen = set()
    for kind, name, sql in sections:
        if not sql:
            raise SystemExit(f"FAIL: {path} section @{kind}: {name} "
                             f"has no SQL")
        if (kind, name) in seen:
            raise SystemExit(f"FAIL: {path} repeats section "
                             f"@{kind}: {name}")
        seen.add((kind, name))
    return sections


def result_hash(columns, rows, hash_columns=None):
    """SHA-256 over an unambiguous encoding of the ordered rows.

    Each value is JSON-encoded as [type, value], so a value
    containing "|" or a newline, a NULL versus an empty string,
    and the integer 1 versus the text "1" can never collide the
    way a naive "|"-join allowed. (I found that collision by
    feeding the old encoding crafted rows; every hash in
    summary.json changed when I fixed it, the row sets did not.)
    """
    idx = ([columns.index(c) for c in hash_columns]
           if hash_columns else range(len(columns)))
    payload = json.dumps(
        [[[type(r[i]).__name__, r[i]] for i in idx] for r in rows],
        ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def bytes_returned(rows):
    """Pipe-joined UTF-8 bytes plus one newline per row.

    A stated serialisation equivalent for comparing column
    lists (Lesson 9), not a wire-protocol measurement.
    """
    return sum(len("|".join("" if v is None else str(v)
                             for v in r).encode()) + 1 for r in rows)


def measure(conn, sql):
    """Rows, hash inputs, VM instructions, median CPU ms.

    Timing: 1 warmup, then 5 samples; each sample repeats the
    query enough times to take ~50ms (capped), so fast queries
    are not timed at timer resolution. I time with
    time.process_time() (CPU time) rather than wall clock: on
    a shared build machine wall-clock medians were distorted
    several-fold by other load and even turned the write-cost
    curve non-monotonic, while CPU time stays close to the
    work the query itself does. Still machine-dependent by
    nature -- supporting evidence only.
    """
    cur = conn.execute(sql)
    columns = [d[0] for d in cur.description]
    rows = cur.fetchall()

    calls = [0]

    def handler():
        calls[0] += 1
        return 0

    conn.set_progress_handler(handler, 100)
    conn.execute(sql).fetchall()
    conn.set_progress_handler(None, 0)
    vm_approx = calls[0] * 100

    start = time.process_time()
    conn.execute(sql).fetchall()
    single = max(time.process_time() - start, 1e-6)
    repeats = max(1, min(200, int(0.05 / single)))
    samples = []
    for _ in range(5):
        start = time.process_time()
        for _ in range(repeats):
            conn.execute(sql).fetchall()
        samples.append((time.process_time() - start) * 1000 / repeats)
    return columns, rows, vm_approx, statistics.median(samples)


def load_base(tables, schema_sql, db_path=None):
    conn = sqlite3.connect(db_path or ":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(schema_sql)
    for table, columns in COLUMNS.items():
        rows = [[r[c] for c in columns] for r in tables[table]]
        conn.executemany(
            f"INSERT INTO {table} ({', '.join(columns)}) "
            f"VALUES ({', '.join('?' * len(columns))})", rows)
    conn.commit()
    return conn


def fresh_copy(base):
    conn = sqlite3.connect(":memory:")
    base.backup(conn)
    return conn


def run_lesson(base, lesson, lessons_dir):
    sections = parse_lesson(lessons_dir / f"{lesson['stem']}.sql")
    plans = {name: sql for kind, name, sql in sections
             if kind == "plan"}
    queries = {name for kind, name, _ in sections if kind == "query"}
    if queries != set(lesson["variants"]):
        raise SystemExit(
            f"FAIL: {lesson['stem']} lesson queries {sorted(queries)} "
            f"!= registry variants {sorted(lesson['variants'])}")
    conn = fresh_copy(base)
    variants, index_bytes, raw_medians = {}, {}, {}
    for kind, name, sql in sections:
        if kind in ("setup", "fix"):
            conn.executescript(sql)
            conn.commit()
            for idx in re.findall(
                    r"CREATE (?:UNIQUE )?INDEX "
                    r"(?:IF NOT EXISTS )?\"?([A-Za-z_]\w*)\"?", sql):
                size = conn.execute(
                    "SELECT COALESCE(SUM(pgsize), 0) FROM dbstat "
                    "WHERE name = ?", (idx,)).fetchone()[0]
                index_bytes[idx] = size
        elif kind == "query":
            spec = lesson["variants"][name]
            plan_rows = conn.execute(
                "EXPLAIN QUERY PLAN " + sql.rstrip(";")).fetchall()
            plan_text = " ;; ".join(r[3] for r in plan_rows)
            # the lesson file's own plan query must match live plan
            if name not in plans:
                raise SystemExit(f"FAIL: {lesson['stem']} variant "
                                 f"{name} has no @plan section")
            file_plan = conn.execute(plans[name].rstrip(";")).fetchall()
            if [r[3] for r in file_plan] != [r[3] for r in plan_rows]:
                raise SystemExit(f"FAIL: {lesson['stem']} variant "
                                 f"{name} @plan query disagrees with "
                                 f"the live plan")
            for needle in spec["plan_has"]:
                if needle not in plan_text:
                    raise SystemExit(
                        f"FAIL: {lesson['stem']} {name} plan lacks "
                        f"{needle!r}: {plan_text}")
            for needle in spec["plan_lacks"]:
                if needle in plan_text:
                    raise SystemExit(
                        f"FAIL: {lesson['stem']} {name} plan must not "
                        f"contain {needle!r}: {plan_text}")
            columns, rows, vm, median_raw = measure(conn, sql)
            raw_medians[name] = median_raw
            variants[name] = {
                "rows_returned": len(rows),
                "result_sha256": result_hash(
                    columns, rows, lesson.get("hash_columns")),
                "rows_examined": conn.execute(
                    spec["examined"]).fetchone()[0],
                "table_row_fetches": conn.execute(
                    spec["fetches"]).fetchone()[0],
                "bytes_returned": bytes_returned(rows),
                "vm_instructions_approx": vm,
                "median_ms": round(median_raw, 3),
                "plan": plan_text,
                "columns": columns,
            }
    conn.close()
    for group in lesson["identical"]:
        hashes = {variants[v]["result_sha256"] for v in group}
        counts = {variants[v]["rows_returned"] for v in group}
        if len(hashes) != 1 or len(counts) != 1:
            raise SystemExit(
                f"FAIL: {lesson['stem']} identical group {group} "
                f"disagrees: rows={counts} hashes={hashes}")
    before, after = lesson["pair"]
    b, a = variants[before], variants[after]
    return {
        "stem": lesson["stem"], "title": lesson["title"],
        "pair": [before, after],
        "identical_groups": lesson["identical"],
        "index_bytes": index_bytes,
        "variants": variants,
        "examined_reduction_x": (round(b["rows_examined"] /
                                       a["rows_examined"], 1)
                                 if a["rows_examined"] else None),
        # ratio from the unrounded medians, so a fast after-query
        # is not distorted by rounding to 3 decimals first
        "median_ms_speedup_x": (
            round(raw_medians[before] / raw_medians[after], 1)
            if raw_medians[after] else None),
    }


def write_cost(base):
    """Insert-batch cost vs number of secondary indexes on orders.

    Median CPU time of 5 fresh copies per index count; index
    bytes from dbstat (deterministic). Timing is
    machine-dependent.
    """
    batch = []
    for i in range(WRITE_BATCH):
        oid = 900_001 + i
        batch.append((oid, 1 + (i % 9000),
                      f"2026-01-{(i % 28) + 1:02d} 10:00:00",
                      "Completed", "Online", "Lahore", 5000, 0, 250,
                      5250, "House 1, Main Boulevard, Lahore",
                      "write-cost probe row, SAMPLE only"))
    sql = ("INSERT INTO orders VALUES "
           "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")
    results = []
    for n_idx in (0, 1, 3, 5):
        samples, index_bytes = [], 0
        for _ in range(5):
            conn = fresh_copy(base)
            for ddl in WRITE_COST_INDEXES[:n_idx]:
                conn.execute(ddl)
            conn.commit()
            index_bytes = conn.execute(
                "SELECT COALESCE(SUM(pgsize), 0) FROM dbstat WHERE "
                "name LIKE 'wc_%'").fetchone()[0]
            start = time.process_time()
            conn.executemany(sql, batch)
            conn.commit()
            samples.append((time.process_time() - start) * 1000)
            conn.close()
        results.append({
            "secondary_indexes": n_idx,
            "index_bytes": index_bytes,
            "insert_batch_rows": WRITE_BATCH,
            "median_insert_ms": round(statistics.median(samples), 1),
        })
    base_ms = results[0]["median_insert_ms"]
    for r in results:
        r["insert_cost_vs_no_index_x"] = (
            round(r["median_insert_ms"] / base_ms, 2) if base_ms
            else None)
    return results


def make_charts(stage, summary):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    lessons = summary["lessons"]
    labels = [f"L{l['stem'][:2]}" for l in lessons]
    before = [l["variants"][l["pair"][0]]["rows_examined"]
              for l in lessons]
    after = [l["variants"][l["pair"][1]]["rows_examined"]
             for l in lessons]
    x = range(len(lessons))
    fig, ax = plt.subplots(figsize=(10, 4.6))
    ax.bar([i - 0.2 for i in x], before, 0.4, label="before",
           color="#c0392b")
    ax.bar([i + 0.2 for i in x], after, 0.4, label="after",
           color="#1f4e79")
    ax.set_yscale("log")
    ax.set_xticks(list(x), labels)
    ax.set_ylabel("rows examined (counted equivalent, log scale)")
    ax.set_title("Rows examined, headline pair per lesson "
                 "(SAMPLE data)\nL3/L8/L9 examine the same rows by "
                 "design -- their saving is table fetches, see guide")
    ax.grid(axis="y", alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(stage / "chart_rows_examined.png", dpi=160)
    plt.close(fig)

    b_ms = [max(l["variants"][l["pair"][0]]["median_ms"], 0.001)
            for l in lessons]
    a_ms = [max(l["variants"][l["pair"][1]]["median_ms"], 0.001)
            for l in lessons]
    fig, ax = plt.subplots(figsize=(10, 4.6))
    ax.bar([i - 0.2 for i in x], b_ms, 0.4, label="before",
           color="#c0392b")
    ax.bar([i + 0.2 for i in x], a_ms, 0.4, label="after",
           color="#1f4e79")
    ax.set_yscale("log")
    ax.set_xticks(list(x), labels)
    ax.set_ylabel("median CPU ms (log scale)")
    ax.set_title("Median query time, headline pair per lesson "
                 "(supporting evidence only)\nmachine-dependent; "
                 "the deterministic proof is rows examined + plan")
    ax.grid(axis="y", alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(stage / "chart_median_ms.png", dpi=160)
    plt.close(fig)

    wc = summary["write_cost"]
    fig, ax = plt.subplots(figsize=(10, 4.6))
    ax.bar([str(r["secondary_indexes"]) for r in wc],
           [r["median_insert_ms"] for r in wc], 0.5, color="#1f4e79",
           label="median insert batch ms")
    ax.set_xlabel("secondary indexes on orders")
    ax.set_ylabel(f"median CPU ms to insert {WRITE_BATCH:,} orders")
    ax2 = ax.twinx()
    ax2.plot([str(r["secondary_indexes"]) for r in wc],
             [r["index_bytes"] / 1e6 for r in wc], color="#c0392b",
             marker="o", label="index size MB (dbstat)")
    ax2.set_ylabel("total index size, MB")
    ax.set_title("When indexes hurt: write cost and storage grow "
                 "with every index\n(timing machine-dependent; "
                 "index bytes deterministic)")
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(stage / "chart_write_cost.png", dpi=160)
    plt.close(fig)


def fmt(n):
    return f"{n:,}"


def guide_lines(s):
    raw, lessons = s["raw"], s["lessons"]
    lines = [
        "# Mini #32 guide -- SQL query optimisation & EXPLAIN",
        "",
        "SAMPLE data only (fictional Swat Valley Stores, seed 321). "
        f"{fmt(raw['orders'])} orders, {fmt(raw['order_items'])} "
        f"order lines, {fmt(raw['customers'])} customers, "
        f"{fmt(raw['products'])} products, {fmt(raw['payments'])} "
        "payments, Jan 2023 - Dec 2025, SQLite. The shipped schema "
        "has primary keys only; every index in this pack is created "
        "inside its lesson.",
        "",
        "## How to read EXPLAIN QUERY PLAN",
        "",
        "- `SCAN t` -- read every row of t. Fine for small tables "
        "and whole-table aggregates; a red flag under a selective "
        "filter.",
        "- `SEARCH t USING INDEX i (col=?)` -- seek into index i "
        "and walk only matching entries. The parenthesised part "
        "shows which columns actually constrained the seek; a "
        "column missing there was filtered row by row.",
        "- `USING COVERING INDEX` -- every column the query needs "
        "is in the index; the table itself is never opened.",
        "- `USE TEMP B-TREE FOR ORDER BY / GROUP BY` -- an extra "
        "sort pass. An index delivering rows in the needed order "
        "removes it.",
        "- `LIST SUBQUERY` / `CORRELATED SCALAR SUBQUERY` -- a "
        "subquery materialised once, or re-run per outer row.",
        "- `MULTI-INDEX OR` -- SQLite already split an OR into "
        "per-branch seeks; rewriting it may change nothing.",
        "",
        "Read the plan for the node types and the seek columns "
        "first; only then look at timings. Timings move with the "
        "machine, cache and load -- plan shape and rows examined "
        "are the durable evidence, which is why every lesson in "
        "this pack proves (1) identical result hash, (2) rows "
        "examined / table fetches as counted equivalents, and "
        "only (3) median CPU time as support.",
        "",
        "## The 10 lessons (headline pair per lesson)",
        "",
        "| # | Lesson | Rows | Examined before -> after | "
        "Table fetches before -> after | Median CPU ms before -> after* |",
        "|---|---|---|---|---|---|",
    ]
    for l in lessons:
        b = l["variants"][l["pair"][0]]
        a = l["variants"][l["pair"][1]]
        lines.append(
            f"| {l['stem'][:2]} | {l['title']} "
            f"(`lessons/{l['stem']}.sql`) | {fmt(a['rows_returned'])} "
            f"| {fmt(b['rows_examined'])} -> {fmt(a['rows_examined'])} "
            f"| {fmt(b['table_row_fetches'])} -> "
            f"{fmt(a['table_row_fetches'])} "
            f"| {b['median_ms']} -> {a['median_ms']} |")
    wc = s["write_cost"]
    lines += [
        "",
        "\\* Median CPU time of 5 runs on the build machine; "
        "machine-dependent, supporting evidence only.",
        "",
        "Lesson 6's buggy NOT IN variant returns 0 rows (the NULL "
        "trap) and is excluded from the identical-result proof on "
        "purpose; its headline pair is the corrected NOT IN "
        "against NOT EXISTS. The LEFT JOIN twin of NOT EXISTS "
        "examines 42,226 entries -- it walks every matching "
        "payment entry instead of stopping at the first -- so "
        "NOT EXISTS is the cheaper correct form here, not just "
        "the clearer one. Lesson 9's proof hashes the four "
        "shared columns because the column lists differ by "
        "design. Lessons 3, 8 and 9 examine the same number of "
        "rows before and after; their saving is table fetches "
        "(and, in 9, bytes returned), reported as such.",
        "",
        "## Index design rules (what the lessons add up to)",
        "",
        "1. Index foreign keys and selective filter columns "
        "(Lessons 1, 7). SQLite and Postgres do not do this for "
        "you.",
        "2. Composite order: equality columns first, then one "
        "range column, then ORDER BY columns (Lesson 2).",
        "3. Cover the columns a hot query reads, if the index "
        "size is worth it (Lessons 3, 8, 9). SQLite: extra key "
        "columns; Postgres/SQL Server: INCLUDE (...).",
        "4. Keep predicates sargable: no function on the column, "
        "half-open date ranges, LIKE prefix not contains "
        "(Lesson 4).",
        "5. IN / UNION shape matters less than having the index; "
        "check whether the planner already rewrote your OR "
        "(Lesson 5).",
        "6. NOT EXISTS over NOT IN whenever the subquery column "
        "can be NULL (Lesson 6).",
        "7. Let an index deliver GROUP BY / ORDER BY order "
        "instead of sorting (Lessons 1, 8).",
        "8. Name your columns; SELECT * fetches bytes nobody "
        "reads and breaks when the schema changes (Lesson 9).",
        "9. Paginate by keyset cursor, not deep OFFSET "
        "(Lesson 10).",
        "10. Re-check the plan after data growth: the planner "
        "chooses by estimated cost, and ANALYZE (sqlite_stat1) "
        "sharpens those estimates on skewed data.",
        "",
        "## When indexes hurt",
        "",
        f"Inserting {fmt(WRITE_BATCH)} orders into a copy of "
        "this database, median of 5 (timing machine-dependent; "
        "index bytes from dbstat on the 36,000-order database "
        "before the batch, deterministic):",
        "",
        "| Secondary indexes on orders | Index size | Median "
        "insert ms | vs no index |",
        "|---|---|---|---|",
    ]
    for r in wc:
        lines.append(
            f"| {r['secondary_indexes']} | "
            f"{r['index_bytes'] / 1e6:.2f} MB | "
            f"{r['median_insert_ms']} | "
            f"{r['insert_cost_vs_no_index_x']}x |")
    lines += [
        "",
        "Every index is a second copy of its columns that every "
        "INSERT/UPDATE/DELETE must maintain, plus storage and "
        "cache pressure. Index for the queries you actually run; "
        "drop indexes nothing uses; be suspicious of indexing "
        "low-selectivity columns alone (a status index helps "
        "here only because Refunded/Pending are rare -- for "
        "Completed at 86% of rows the planner may rightly prefer "
        "a scan).",
        "",
        "## Honest limits",
        "",
        "- SAMPLE data with planted traps; sizes and skew are "
        "chosen so plans are visible, not measured from a real "
        "store.",
        "- Plans are SQLite plans. The principles (seek vs scan, "
        "covering, sargable, keyset) transfer to Postgres/MySQL; "
        "syntax and planner details differ (INCLUDE, EXPLAIN "
        "ANALYZE output, index types).",
        "- Rows examined / table fetches are counted equivalents "
        "defined per lesson (see src/build.py registry), not a "
        "hardware counter: examined = table rows scanned plus "
        "secondary-index entries walked over every access path "
        "(correlated searches included); fetches = table rows "
        "actually read (DeferredSeek means a non-covering index "
        "fetches one row per match, not per entry walked). VM "
        "instruction counts are approximate (progress-handler "
        "granularity). Bytes returned is pipe-joined UTF-8 plus "
        "a newline per row, a serialisation equivalent.",
        "- Median CPU ms values are from one build machine and "
        "will differ elsewhere; no headline claim rests on "
        "them.",
        "- One database size, one skew profile. At 10x or 0.1x "
        "the data, some planner choices flip -- which is itself "
        "the lesson: measure on data shaped like yours.",
        "",
    ]
    return lines


def make_guide(stage, summary):
    lines = guide_lines(summary)
    (stage / "query_optimisation_guide.md").write_text(
        "\n".join(lines))

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (Image, Paragraph, SimpleDocTemplate,
                                    Spacer, Table, TableStyle)
    styles = getSampleStyleSheet()
    body, h1, h2 = styles["BodyText"], styles["Title"], styles["Heading2"]
    body.fontSize = 9.5
    body.leading = 13
    doc = SimpleDocTemplate(
        str(stage / "query_optimisation_guide.pdf"), pagesize=A4,
        topMargin=15 * mm, bottomMargin=15 * mm,
        leftMargin=15 * mm, rightMargin=15 * mm)
    raw = summary["raw"]
    story = [
        Paragraph("Mini #32 — SQL Query Optimisation &amp; EXPLAIN "
                  "Pack", h1),
        Paragraph(
            "Swat Valley Stores is a fictional store; every number "
            f"below is SAMPLE data (seed 321): {fmt(raw['orders'])} "
            f"orders, {fmt(raw['order_items'])} order lines, "
            "SQLite, primary keys only until each lesson's fix.",
            body),
        Spacer(1, 4 * mm),
        Paragraph("How to read EXPLAIN QUERY PLAN", h2),
        Paragraph(
            "SCAN reads every row. SEARCH seeks an index and walks "
            "only matching entries; the parenthesised columns are "
            "the ones that constrained the seek. USING COVERING "
            "INDEX means the table is never opened. USE TEMP "
            "B-TREE is an extra sort pass. Every lesson proves an "
            "identical result hash and reduced counted work "
            "(rows examined / table fetches); median CPU time "
            "is supporting, machine-dependent evidence only.",
            body),
        Spacer(1, 3 * mm),
        Paragraph("The 10 lessons (headline pair)", h2),
    ]
    cell = styles["BodyText"].clone("cell")
    cell.fontSize = 8
    cell.leading = 10
    table_data = [["#", "Lesson", "Rows", "Examined", "Fetches",
                   "Median CPU ms*"]]
    for l in summary["lessons"]:
        b = l["variants"][l["pair"][0]]
        a = l["variants"][l["pair"][1]]
        table_data.append([
            l["stem"][:2], Paragraph(l["title"], cell),
            fmt(a["rows_returned"]),
            f"{fmt(b['rows_examined'])} -> {fmt(a['rows_examined'])}",
            f"{fmt(b['table_row_fetches'])} -> "
            f"{fmt(a['table_row_fetches'])}",
            f"{b['median_ms']} -> {a['median_ms']}"])
    # column widths sum to 180mm = A4 width minus both margins
    t = Table(table_data, colWidths=[10 * mm, 56 * mm, 16 * mm,
                                     38 * mm, 32 * mm, 28 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f4e79")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b0b0b0")),
        ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [t, Spacer(1, 2 * mm),
              Paragraph("* Median CPU time of 5, build machine; "
                        "machine-dependent.", body),
              Spacer(1, 3 * mm),
              Paragraph("Rows examined before/after", h2),
              Image(str(stage / "chart_rows_examined.png"),
                    width=170 * mm, height=78 * mm),
              Spacer(1, 3 * mm),
              Paragraph("Median time before/after (supporting "
                        "evidence)", h2),
              Image(str(stage / "chart_median_ms.png"),
                    width=170 * mm, height=78 * mm),
              Spacer(1, 3 * mm),
              Paragraph("When indexes hurt: write cost", h2),
              Image(str(stage / "chart_write_cost.png"),
                    width=170 * mm, height=78 * mm),
              Spacer(1, 3 * mm),
              Paragraph("Honest limits", h2),
              Paragraph(
                  "SQLite plans; principles transfer to "
                  "Postgres/MySQL, syntax differs (INCLUDE, "
                  "EXPLAIN ANALYZE). Rows examined are counted "
                  "equivalents defined per lesson, not hardware "
                  "counters. Lesson 6's buggy NOT IN returns 0 "
                  "rows by design (NULL trap) and is excluded "
                  "from the identical-result proof. SAMPLE data "
                  "throughout — method, not a real store.",
                  body)]
    doc.build(story)


def build(root, stage, tmp_db, tables, duplicates):
    schema_sql = (root / "data" / "schema.sql").read_text()
    base = load_base(tables, schema_sql)
    # demo.db is the as-found database (no lesson indexes)
    disk = sqlite3.connect(tmp_db)
    base.backup(disk)
    disk.close()

    lesson_results = [run_lesson(base, lesson, root / "lessons")
                      for lesson in LESSONS]
    for l in lesson_results:
        rows = []
        for name, v in l["variants"].items():
            rows.append([l["stem"], name, v["rows_returned"],
                         v["result_sha256"], v["rows_examined"],
                         v["table_row_fetches"], v["bytes_returned"],
                         v["vm_instructions_approx"], v["median_ms"],
                         v["plan"]])
        with open(stage / f"lesson_{l['stem']}.csv", "w",
                  newline="") as f:
            w = csv.writer(f)
            w.writerow(["lesson", "variant", "rows_returned",
                        "result_sha256", "rows_examined",
                        "table_row_fetches", "bytes_returned",
                        "vm_instructions_approx", "median_ms", "plan"])
            w.writerows(rows)

    def count(sql):
        return base.execute(sql).fetchone()[0]

    by_status = {r[0]: {"orders": r[1], "total_pkr": r[2]}
                 for r in base.execute(
                     "SELECT status, COUNT(*), SUM(total_pkr) "
                     "FROM orders GROUP BY status ORDER BY status")}
    summary = {
        "pack": "Mini #32 — SQL Query Optimisation & EXPLAIN Pack",
        "store_sample": "Swat Valley Stores (fictional, SAMPLE "
                        "data only)",
        "engine": "SQLite (EXPLAIN QUERY PLAN); principles transfer "
                  "to Postgres/MySQL, syntax differs",
        "evidence_standard": "identical result SHA-256 + counted "
                             "rows examined / table fetches + "
                             "asserted plan nodes; median CPU ms is "
                             "machine-dependent support only",
        "raw": {t: len(tables[t]) for t in COLUMNS},
        "duplicates_absorbed": duplicates,
        "orders_by_status": by_status,
        "payments_null_customer_id": count(
            "SELECT COUNT(*) FROM payments "
            "WHERE customer_id IS NULL"),
        "customers_never_paid": count(
            "SELECT COUNT(*) FROM customers c WHERE NOT EXISTS "
            "(SELECT 1 FROM payments p "
            "WHERE p.customer_id = c.customer_id)"),
        "lessons": lesson_results,
        "write_cost": write_cost(base),
    }
    biggest = max(lesson_results,
                  key=lambda l: l["examined_reduction_x"] or 0)
    summary["biggest_examined_reduction"] = {
        "lesson": biggest["stem"],
        "x": biggest["examined_reduction_x"],
        "before": biggest["variants"][biggest["pair"][0]]
        ["rows_examined"],
        "after": biggest["variants"][biggest["pair"][1]]
        ["rows_examined"],
    }
    (stage / "summary.json").write_text(
        json.dumps(summary, indent=2) + "\n")
    make_charts(stage, summary)
    make_guide(stage, summary)
    base.close()
    return summary


def main(root=ROOT):
    root = Path(root)
    try:
        tables, duplicates = load_inputs(root / "data" / "raw")
    except ValueError as exc:
        raise SystemExit(f"FAIL: {exc}") from None
    out = root / "outputs"
    stage = Path(tempfile.mkdtemp(prefix=".build-stage-", dir=root))
    tmp_db = root / "data" / "demo.tmp.db"
    try:
        try:
            summary = build(root, stage, tmp_db, tables, duplicates)
        except (sqlite3.Error, OverflowError) as exc:
            raise SystemExit(f"FAIL: {exc}") from None
        out.mkdir(parents=True, exist_ok=True)
        for f in sorted(stage.iterdir()):
            shutil.move(str(f), out / f.name)
        tmp_db.replace(root / "data" / "demo.db")
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        tmp_db.unlink(missing_ok=True)
    raw = summary["raw"]
    print(f"orders={raw['orders']:,} "
          f"order_items={raw['order_items']:,} "
          f"lessons={len(summary['lessons'])} "
          f"biggest_examined_reduction="
          f"{summary['biggest_examined_reduction']['x']}x "
          f"({summary['biggest_examined_reduction']['lesson']})")
    print("build OK -> outputs/ (demo.db rebuilt, gitignored)")
    return summary


if __name__ == "__main__":
    main()
