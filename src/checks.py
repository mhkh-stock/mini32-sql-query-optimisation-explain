"""Independent checks for Mini #32 -- SQL Query Optimisation Pack.

Recomputes every headline number and every lesson's expected
result set from data/raw/*_SAMPLE.csv with the standard library
(no SQL for the expected values), then replays the lesson files
on a freshly built database to assert plan shapes, identical
result hashes, counted rows examined / table fetches, and index
sizes against outputs/summary.json and the per-lesson CSVs.
Also proves: the NULL trap really returns zero rows, the LIKE
prefix/contains equality is a checked property of this SAMPLE
data (and that a plain BINARY index cannot serve the LIKE seek
where the COLLATE NOCASE one can), the LOWER() rewrite really
would drop rows on mixed-case cities, keyset paging agrees
with OFFSET even when every timestamp ties, the result hash
encoding cannot be collided by "|" / NULL / type tricks, the
keyset cursor really is the 20,000th row, the generator is
deterministic, the build is reproducible in its deterministic
fields, the validator rejects bad inputs (including the
leading-zero duplicate id and oversized integers that used to
crash the SQLite load instead of failing cleanly), and the
LICENSE is byte-identical to the canonical proprietary text.

Median-ms values are machine-dependent: checked only for
presence/positivity, never equality.

Run: python3 src/checks.py   (exit 0 = all checks pass)
"""

import csv
import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW, OUT = ROOT / "data" / "raw", ROOT / "outputs"
PY = sys.executable
sys.path.insert(0, str(ROOT / "src"))
from validate import COLUMNS, load_inputs  # noqa: E402

PASSED, FAILED = 0, []
LICENSE_SHA256 = ("a9558a36a46a778cbe40c70efaaddab24a02b3160e84227"
                  "e4c5f5bdcd4a52893")


def check(name, ok, detail=""):
    global PASSED
    if ok:
        PASSED += 1
    else:
        FAILED.append(f"{name} :: {detail}")


def hash_rows(rows):
    # same unambiguous encoding build.py documents: JSON
    # [type, value] pairs, so "|" in a value, NULL vs "", and
    # 1 vs "1" can never collide
    payload = json.dumps(
        [[[type(v).__name__, v] for v in r] for r in rows],
        ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def parse_lesson(path):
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
    return sections


# plan substrings each variant must / must not contain, stated
# independently of build.py's registry
PLAN_EXPECT = {
    ("01", "before"): (["SCAN orders", "TEMP B-TREE"], ["SEARCH"]),
    ("01", "after"): (["SEARCH orders"], ["SCAN", "TEMP B-TREE"]),
    ("02", "before"): (["SEARCH orders", "TEMP B-TREE"], ["status=?"]),
    ("02", "after"): (["SEARCH orders", "status=?"],
                      ["SCAN", "TEMP B-TREE"]),
    ("03", "before"): (["SEARCH order_items", "USING INDEX"],
                       ["COVERING"]),
    ("03", "after"): (["USING COVERING INDEX"], ["SCAN",
                                                  "TEMP B-TREE"]),
    ("04", "before_date_function"): (["SCAN orders"], ["SEARCH"]),
    ("04", "after_date_range"): (["SEARCH orders"], ["SCAN"]),
    ("04", "before_like_contains"): (["SCAN products"], ["SEARCH"]),
    ("04", "after_like_prefix"): (["SEARCH products"], ["SCAN"]),
    ("04", "before_lower_city"): (["SCAN customers"], ["SEARCH"]),
    ("04", "after_city_equality"): (["SEARCH customers"], ["SCAN"]),
    ("05", "before_or_no_index"): (["SCAN orders"], ["SEARCH"]),
    ("05", "after_in"): (["SEARCH orders"], ["SCAN"]),
    ("05", "extra_or_with_index"): (["SEARCH orders"], ["SCAN"]),
    ("05", "extra_union_all"): (["SEARCH orders", "UNION ALL"],
                                ["SCAN"]),
    ("06", "buggy_not_in"): (["LIST SUBQUERY", "SCAN payments"],
                             ["SEARCH"]),
    ("06", "fixed_not_in"): (["LIST SUBQUERY", "SCAN payments"],
                             ["SEARCH"]),
    ("06", "after_not_exists"): (["SEARCH p"], ["LIST SUBQUERY"]),
    ("06", "extra_left_join"): (["SEARCH p", "LEFT-JOIN"],
                                ["LIST SUBQUERY"]),
    ("07", "before"): (["SCAN i"], ["SEARCH i"]),
    ("07", "half_fix"): (["SEARCH o USING INDEX", "SCAN i"],
                         ["SEARCH i"]),
    ("07", "after"): (["SEARCH o", "SEARCH i"], ["SCAN"]),
    ("08", "before"): (["SCAN orders", "TEMP B-TREE FOR GROUP BY"],
                       ["COVERING"]),
    ("08", "after"): (["SCAN orders USING COVERING INDEX"],
                      ["TEMP B-TREE"]),
    ("09", "before_select_star"): (["SEARCH orders", "USING INDEX"],
                                   ["COVERING", "SCAN"]),
    ("09", "after_narrow_columns"): (["USING COVERING INDEX"],
                                     ["SCAN", "TEMP B-TREE"]),
    ("10", "before_offset"): (["SCAN orders USING INDEX"], ["SEARCH"]),
    ("10", "after_keyset"): (["SEARCH orders"], ["SCAN"]),
}


def main():
    tables, duplicates = load_inputs(RAW)
    cust = tables["customers"]
    prod = tables["products"]
    orders = tables["orders"]
    items = tables["order_items"]
    pays = tables["payments"]
    summary = json.loads((OUT / "summary.json").read_text())
    readme = (ROOT / "README.md").read_text()
    guide = (OUT / "query_optimisation_guide.md").read_text()
    lessons = {l["stem"]: l for l in summary["lessons"]}

    # --- raw + headline, recomputed in Python ----------------------
    for t in COLUMNS:
        check(f"raw count {t}", summary["raw"][t] == len(tables[t]))
        check(f"no duplicates absorbed {t}", duplicates[t] == 0)
    by_status = Counter(o["status"] for o in orders)
    for status, n in by_status.items():
        got = summary["orders_by_status"][status]
        check(f"status {status} count", got["orders"] == n)
        check(f"status {status} total", got["total_pkr"] == sum(
            o["total_pkr"] for o in orders if o["status"] == status))
    null_pays = [p for p in pays if p["customer_id"] is None]
    check("null payment customer rows",
          summary["payments_null_customer_id"] == len(null_pays)
          and len(null_pays) > 0)
    paid_customers = {p["customer_id"] for p in pays
                      if p["customer_id"] is not None}
    never_paid = [c for c in cust
                  if c["customer_id"] not in paid_customers]
    check("customers never paid",
          summary["customers_never_paid"] == len(never_paid))

    # --- expected result sets, pure Python -------------------------
    def june(o):
        return "2025-06-01" <= o["order_date"] < "2025-07-01"

    cust1 = sorted([o for o in orders if o["customer_id"] == 1],
                   key=lambda o: (o["order_date"], o["order_id"]))
    exp = {}
    exp["01_missing_index_filter"] = [
        (o["order_id"], o["order_date"], o["status"], o["total_pkr"])
        for o in cust1]
    exp["02_composite_index_column_order"] = [
        (o["order_id"], o["customer_id"], o["order_date"],
         o["total_pkr"])
        for o in sorted([o for o in orders
                         if o["status"] == "Refunded" and june(o)],
                        key=lambda o: (o["order_date"],
                                       o["order_id"]))]
    exp["03_covering_index"] = [
        (i["order_id"], i["quantity"], i["line_total_pkr"])
        for i in sorted([i for i in items if i["product_id"] == 1],
                        key=lambda i: (i["order_id"],
                                       i["order_item_id"]))]
    june_orders = sorted([o for o in orders if june(o)],
                         key=lambda o: (o["order_date"], o["order_id"]))
    exp["04_date"] = [(o["order_id"], o["customer_id"],
                       o["order_date"], o["total_pkr"])
                      for o in june_orders]
    kettle = sorted([p for p in prod
                     if p["product_name"].startswith("Kettle")],
                    key=lambda p: p["product_id"])
    exp["04_like"] = [(p["product_id"], p["product_name"],
                       p["category"], p["unit_price_pkr"])
                      for p in kettle]
    lahore = sorted([c for c in cust if c["city"] == "Lahore"],
                    key=lambda c: c["customer_id"])
    exp["04_city"] = [(c["customer_id"], c["customer_name"], c["city"])
                      for c in lahore]
    exp["05_or_in_union"] = [
        (o["order_id"], o["customer_id"], o["order_date"],
         o["status"], o["total_pkr"])
        for o in sorted([o for o in orders if o["status"] in
                         ("Refunded", "Pending")],
                        key=lambda o: o["order_id"])]
    exp["06_not_in_vs_not_exists_nulls"] = [
        (c["customer_id"], c["customer_name"], c["city"])
        for c in sorted(never_paid, key=lambda c: c["customer_id"])]
    prod_by_id = {p["product_id"]: p for p in prod}
    order_by_id = {o["order_id"]: o for o in orders}
    cust2_items = sorted(
        [i for i in items
         if order_by_id[i["order_id"]]["customer_id"] == 2],
        key=lambda i: (i["order_id"], i["order_item_id"]))
    exp["07_join_fk_index"] = [
        (i["order_id"], order_by_id[i["order_id"]]["order_date"],
         prod_by_id[i["product_id"]]["product_name"], i["quantity"],
         i["line_total_pkr"]) for i in cust2_items]
    groups = defaultdict(lambda: [0, 0])
    for o in orders:
        g = groups[(o["status"], o["channel"])]
        g[0] += 1
        g[1] += o["total_pkr"]
    exp["08_group_by_sorted_index"] = [
        (s, ch, n, rev) for (s, ch), (n, rev) in sorted(groups.items())]
    exp["09_select_only_needed_columns"] = [
        (o["order_id"], o["customer_id"], o["order_date"],
         o["total_pkr"])
        for o in june_orders if o["status"] == "Completed"]
    newest = sorted(orders,
                    key=lambda o: (o["order_date"], o["order_id"]),
                    reverse=True)
    exp["10_pagination_offset_vs_keyset"] = [
        (o["order_id"], o["order_date"], o["customer_id"],
         o["status"], o["total_pkr"]) for o in newest[20000:20020]]

    # parameter sanity: the lessons' literals are what they claim
    order_counts = Counter(o["customer_id"] for o in orders)
    check("customer 1 is busiest",
          order_counts.most_common(1)[0][0] == 1)
    line_counts = Counter(i["product_id"] for i in items)
    check("product 1 is top seller by lines",
          line_counts.most_common(1)[0][0] == 1)
    cursor = newest[19999]
    lesson10 = (ROOT / "lessons"
                / "10_pagination_offset_vs_keyset.sql").read_text()
    check("keyset cursor is 20000th row",
          f"('{cursor['order_date']}', {cursor['order_id']})"
          in lesson10,
          f"cursor={cursor['order_date']},{cursor['order_id']}")
    contains = {p["product_id"] for p in prod
                if "kettle" in p["product_name"].lower()}
    check("LIKE contains == prefix on this SAMPLE data",
          contains == {p["product_id"] for p in kettle})
    check("type word never repeats in product_name",
          all(p["product_name"].split()[0].lower()
              not in " ".join(p["product_name"].split()[1:]).lower()
              for p in prod))

    # expected counted work, from Python counts
    n_o, n_i, n_c, n_p = len(orders), len(items), len(cust), len(prod)
    cust2_orders = order_counts[2]
    work = {
        ("01", "before"): (n_o, n_o),
        ("01", "after"): (len(cust1), len(cust1)),
        ("02", "before"): (len(june_orders),
                           len(exp["02_composite_index_column_order"])),
        ("02", "after"): (len(exp["02_composite_index_column_order"]),
                          len(exp["02_composite_index_column_order"])),
        ("03", "before"): (len(exp["03_covering_index"]),
                           len(exp["03_covering_index"])),
        ("03", "after"): (len(exp["03_covering_index"]), 0),
        # DeferredSeek: all date entries walked, only June
        # matches fetched from the table
        ("04", "before_date_function"): (n_o, len(june_orders)),
        ("04", "after_date_range"): (len(june_orders),
                                     len(june_orders)),
        ("04", "before_like_contains"): (n_p, n_p),
        ("04", "after_like_prefix"): (len(kettle), len(kettle)),
        ("04", "before_lower_city"): (n_c, n_c),
        ("04", "after_city_equality"): (len(lahore), len(lahore)),
        ("05", "before_or_no_index"): (n_o, n_o),
        ("05", "after_in"): (len(exp["05_or_in_union"]),
                             len(exp["05_or_in_union"])),
        ("05", "extra_or_with_index"): (len(exp["05_or_in_union"]),
                                        len(exp["05_or_in_union"])),
        ("05", "extra_union_all"): (len(exp["05_or_in_union"]),
                                    len(exp["05_or_in_union"])),
        ("06", "buggy_not_in"): (n_c + len(pays), n_c + len(pays)),
        ("06", "fixed_not_in"): (n_c + len(pays) - len(null_pays),
                                 n_c + len(pays) - len(null_pays)),
        # NOT EXISTS visits one payment entry per customer who
        # has paid; LEFT JOIN walks every non-NULL entry
        ("06", "after_not_exists"): (n_c + len(paid_customers), n_c),
        ("06", "extra_left_join"): (
            n_c + len(pays) - len(null_pays), n_c),
        ("07", "before"): (n_i, 2 * n_i + len(cust2_items)),
        ("07", "half_fix"): (cust2_orders + cust2_orders * n_i,
                             cust2_orders * n_i + cust2_orders
                             + len(cust2_items)),
        ("07", "after"): (cust2_orders + len(cust2_items),
                          cust2_orders + 2 * len(cust2_items)),
        ("08", "before"): (n_o, n_o),
        ("08", "after"): (n_o, 0),
        ("09", "before_select_star"): (
            len(exp["09_select_only_needed_columns"]),
            len(exp["09_select_only_needed_columns"])),
        ("09", "after_narrow_columns"): (
            len(exp["09_select_only_needed_columns"]), 0),
        ("10", "before_offset"): (20020, 20),
        ("10", "after_keyset"): (20, 20),
    }
    expected_for = {
        "01": exp["01_missing_index_filter"],
        "02": exp["02_composite_index_column_order"],
        "03": exp["03_covering_index"],
        "05": exp["05_or_in_union"],
        "06": exp["06_not_in_vs_not_exists_nulls"],
        "07": exp["07_join_fk_index"],
        "08": exp["08_group_by_sorted_index"],
        "09": exp["09_select_only_needed_columns"],
        "10": exp["10_pagination_offset_vs_keyset"],
    }

    # --- replay lessons on a fresh DB ------------------------------
    base = sqlite3.connect(":memory:")
    base.executescript((ROOT / "data" / "schema.sql").read_text())
    for table, columns in COLUMNS.items():
        base.executemany(
            f"INSERT INTO {table} ({', '.join(columns)}) VALUES "
            f"({', '.join('?' * len(columns))})",
            [[r[c] for c in columns] for r in tables[table]])
    base.commit()
    check("as-found schema has no secondary indexes",
          base.execute("SELECT COUNT(*) FROM sqlite_master WHERE "
                       "type='index'").fetchone()[0] == 0)

    for stem, lesson in lessons.items():
        num = stem[:2]
        conn = sqlite3.connect(":memory:")
        base.backup(conn)
        sections = parse_lesson(ROOT / "lessons" / f"{stem}.sql")
        check(f"{stem} has plan section per query",
              {n for k, n, _ in sections if k == "query"}
              == {n for k, n, _ in sections if k == "plan"})
        csv_rows = {r["variant"]: r for r in csv.DictReader(
            open(OUT / f"lesson_{stem}.csv"))}
        for kind, name, sql in sections:
            if kind in ("setup", "fix"):
                conn.executescript(sql)
                conn.commit()
                for idx in re.findall(
                        r"CREATE (?:UNIQUE )?INDEX "
                        r"(?:IF NOT EXISTS )?\"?(\w+)\"?", sql):
                    size = conn.execute(
                        "SELECT COALESCE(SUM(pgsize),0) FROM dbstat "
                        "WHERE name=?", (idx,)).fetchone()[0]
                    check(f"{stem} index bytes {idx}",
                          lesson["index_bytes"][idx] == size
                          and size > 0)
                continue
            if kind != "query":
                continue
            v = lesson["variants"][name]
            plan = " ;; ".join(r[3] for r in conn.execute(
                "EXPLAIN QUERY PLAN " + sql.rstrip(";")))
            check(f"{stem} {name} plan matches summary",
                  plan == v["plan"])
            has, lacks = PLAN_EXPECT[(num, name)]
            for needle in has:
                check(f"{stem} {name} plan has {needle!r}",
                      needle in plan, plan)
            for needle in lacks:
                check(f"{stem} {name} plan lacks {needle!r}",
                      needle not in plan, plan)
            cur = conn.execute(sql)
            columns = [d[0] for d in cur.description]
            rows = cur.fetchall()
            check(f"{stem} {name} row count",
                  len(rows) == v["rows_returned"])
            if stem.startswith("09"):
                idx = [columns.index(c) for c in
                       ("order_id", "customer_id", "order_date",
                        "total_pkr")]
                hashed = hash_rows([tuple(r[i] for i in idx)
                                    for r in rows])
            else:
                hashed = hash_rows(rows)
            check(f"{stem} {name} hash matches summary",
                  hashed == v["result_sha256"])
            exp_rows = None
            if num == "04":
                exp_rows = (exp["04_date"] if "date" in name else
                            exp["04_like"] if "like" in name else
                            exp["04_city"])
            elif not (num == "06" and name == "buggy_not_in"):
                exp_rows = expected_for[num]
            if exp_rows is not None:
                check(f"{stem} {name} rows == Python recomputation",
                      hash_rows(exp_rows) == v["result_sha256"]
                      and len(exp_rows) == v["rows_returned"])
            examined, fetches = work[(num, name)]
            check(f"{stem} {name} rows examined",
                  v["rows_examined"] == examined,
                  f"{v['rows_examined']} != {examined}")
            check(f"{stem} {name} table fetches",
                  v["table_row_fetches"] == fetches)
            check(f"{stem} {name} bytes returned",
                  v["bytes_returned"] == sum(
                      len("|".join("" if x is None else str(x)
                                   for x in r).encode()) + 1
                      for r in rows))
            check(f"{stem} {name} median ms present",
                  isinstance(v["median_ms"], (int, float))
                  and v["median_ms"] > 0)
            crow = csv_rows.get(name)
            check(f"{stem} {name} lesson CSV matches summary",
                  crow is not None
                  and int(crow["rows_returned"]) == v["rows_returned"]
                  and crow["result_sha256"] == v["result_sha256"]
                  and int(crow["rows_examined"])
                  == v["rows_examined"]
                  and crow["plan"] == v["plan"])
        conn.close()
        for group in lesson["identical_groups"]:
            check(f"{stem} identical group {group}",
                  len({lesson["variants"][g]["result_sha256"]
                       for g in group}) == 1)
    check("buggy NOT IN returns zero rows (NULL trap)",
          lessons["06_not_in_vs_not_exists_nulls"]["variants"]
          ["buggy_not_in"]["rows_returned"] == 0
          and len(never_paid) > 0)
    biggest = summary["biggest_examined_reduction"]
    # after the 18 Dec recount (Lesson 7 after = 105 entries,
    # 879.8x), keyset pagination is the biggest reduction
    check("biggest reduction is lesson 10",
          biggest["lesson"] == "10_pagination_offset_vs_keyset"
          and biggest["before"] == 20020
          and biggest["after"] == 20
          and biggest["x"] == 1001.0)

    # --- write cost: index bytes deterministic ---------------------
    wc_indexes = [
        "CREATE INDEX wc_customer ON orders (customer_id, order_date)",
        "CREATE INDEX wc_status_date ON orders (status, order_date)",
        "CREATE INDEX wc_channel ON orders (channel, status)",
        "CREATE INDEX wc_newest ON orders (order_date DESC, "
        "order_id DESC)",
        "CREATE INDEX wc_city_total ON orders (warehouse_city, "
        "total_pkr)"]
    for entry in summary["write_cost"]:
        conn = sqlite3.connect(":memory:")
        base.backup(conn)
        for ddl in wc_indexes[:entry["secondary_indexes"]]:
            conn.execute(ddl)
        size = conn.execute(
            "SELECT COALESCE(SUM(pgsize),0) FROM dbstat WHERE "
            "name LIKE 'wc_%'").fetchone()[0]
        check(f"write-cost index bytes x{entry['secondary_indexes']}",
              size == entry["index_bytes"])
        check(f"write-cost median present x"
              f"{entry['secondary_indexes']}",
              entry["median_insert_ms"] > 0
              and entry["insert_batch_rows"] == 5000)
        conn.close()

    # --- artefacts, licence, docs carry the numbers ----------------
    for chart in ("chart_rows_examined.png", "chart_median_ms.png",
                  "chart_write_cost.png"):
        data = (OUT / chart).read_bytes()
        check(f"{chart} is a real PNG",
              data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 10000)
    pdf = (OUT / "query_optimisation_guide.pdf").read_bytes()
    check("guide PDF is real", pdf[:4] == b"%PDF" and len(pdf) > 20000)
    licence = (ROOT / "LICENSE").read_bytes()
    check("LICENSE byte-identical to canonical (270 bytes)",
          len(licence) == 270
          and hashlib.sha256(licence).hexdigest() == LICENSE_SHA256)
    for token in (f"{n_o:,}", f"{n_i:,}", f"{len(never_paid):,}",
                  "SAMPLE", "machine-dependent"):
        check(f"README mentions {token}", token in readme)
        check(f"guide mentions {token}", token in guide)
    check("README states published status honestly",
          "published 17 Dec 2026" in readme)
    # headline numbers in the README must match summary.json, so
    # a stale hand-written figure (the write-cost range once
    # disagreed with the measured summary) fails here
    l6 = lessons["06_not_in_vs_not_exists_nulls"]["variants"]
    l7 = lessons["07_join_fk_index"]["variants"]
    l9 = lessons["09_select_only_needed_columns"]["variants"]
    wc5 = summary["write_cost"][-1]
    for token in (
            f"{biggest['before']:,} rows examined → "
            f"{biggest['after']} ({biggest['x']}x)",
            f"{l6['fixed_not_in']['rows_examined']:,} → "
            f"{l6['after_not_exists']['rows_examined']:,}",
            f"{l7['half_fix']['rows_examined']:,}",
            f"{l9['before_select_star']['bytes_returned']:,} → "
            f"{l9['after_narrow_columns']['bytes_returned']:,}",
            # write-cost timing ratio is machine-dependent, so
            # only its deterministic index size is pinned here
            f"{wc5['index_bytes'] / 1e6:.2f} MB"):
        check(f"README headline matches summary: {token}",
              token in readme)
    check("lesson 08 sum is order value, not revenue",
          lessons["08_group_by_sorted_index"]["variants"]["after"]
          ["columns"] == ["status", "channel", "orders",
                          "order_value_pkr"])

    # --- synthetic claim checks (variant inputs) --------------------
    check("hash encoding: pipe in value cannot collide",
          hash_rows([("a|b", "c")]) != hash_rows([("a", "b|c")]))
    check("hash encoding: NULL vs empty cannot collide",
          hash_rows([(None, "x")]) != hash_rows([("", "x")]))
    check("hash encoding: int vs text cannot collide",
          hash_rows([(1, "x")]) != hash_rows([("1", "x")]))
    syn = sqlite3.connect(":memory:")
    syn.execute("CREATE TABLE products (product_id INTEGER "
                "PRIMARY KEY, product_name TEXT)")
    syn.executemany("INSERT INTO products VALUES (?, ?)",
                    [(i, f"Kettle model {i}") for i in range(1, 51)]
                    + [(100 + i, f"Lamp model {i}")
                       for i in range(1, 51)])
    syn.execute("CREATE INDEX plain_name ON products (product_name)")
    plain_plan = " ".join(r[3] for r in syn.execute(
        "EXPLAIN QUERY PLAN SELECT product_id FROM products "
        "WHERE product_name LIKE 'Kettle%'"))
    syn.execute("DROP INDEX plain_name")
    syn.execute("CREATE INDEX nocase_name ON products "
                "(product_name COLLATE NOCASE)")
    nocase_plan = " ".join(r[3] for r in syn.execute(
        "EXPLAIN QUERY PLAN SELECT product_id FROM products "
        "WHERE product_name LIKE 'Kettle%'"))
    check("LIKE prefix needs the NOCASE index to SEARCH",
          "SCAN" in plain_plan and "SEARCH" in nocase_plan,
          f"plain={plain_plan} nocase={nocase_plan}")
    syn.execute("CREATE TABLE cities (city TEXT)")
    syn.executemany("INSERT INTO cities VALUES (?)",
                    [("Lahore",), ("lahore",), ("LAHORE",)])
    check("LOWER rewrite drops rows on mixed-case data",
          syn.execute("SELECT COUNT(*) FROM cities WHERE "
                      "LOWER(city) = 'lahore'").fetchone()[0] == 3
          and syn.execute("SELECT COUNT(*) FROM cities WHERE "
                          "city = 'Lahore'").fetchone()[0] == 1)
    syn.execute("CREATE TABLE tied (order_id INTEGER, "
                "order_date TEXT)")
    syn.executemany("INSERT INTO tied VALUES (?, "
                    "'2025-01-01 10:00:00')",
                    [(i,) for i in range(1, 31)])
    offset_page = syn.execute(
        "SELECT order_id FROM tied ORDER BY order_date DESC, "
        "order_id DESC LIMIT 5 OFFSET 10").fetchall()
    keyset_page = syn.execute(
        "SELECT order_id FROM tied WHERE (order_date, order_id) "
        "< ('2025-01-01 10:00:00', 21) ORDER BY order_date DESC, "
        "order_id DESC LIMIT 5").fetchall()
    check("keyset == OFFSET page when every timestamp ties",
          offset_page == keyset_page == [(20,), (19,), (18,),
                                         (17,), (16,)])
    syn.close()

    # --- validator edge cases ---------------------------------------
    def mutated(mutate):
        tmp = Path(tempfile.mkdtemp())
        for f in RAW.iterdir():
            shutil.copy(f, tmp / f.name)
        mutate(tmp)
        try:
            load_inputs(tmp)
            return None
        except ValueError as exc:
            return str(exc)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def edit_csv(tmp, name, fn):
        path = tmp / name
        rows = list(csv.reader(open(path)))
        fn(rows)
        with open(path, "w", newline="") as f:
            csv.writer(f).writerows(rows)

    err = mutated(lambda t: edit_csv(
        t, "orders_SAMPLE.csv",
        lambda r: r[1].__setitem__(3, "Shipped")))
    check("validator rejects unknown status", err is not None, err)
    err = mutated(lambda t: edit_csv(
        t, "order_items_SAMPLE.csv",
        lambda r: r[1].__setitem__(1, "999999")))
    check("validator rejects orphan order item", err is not None, err)
    err = mutated(lambda t: edit_csv(
        t, "orders_SAMPLE.csv",
        lambda r: r[1].__setitem__(9, "1")))
    check("validator rejects total mismatch", err is not None, err)
    err = mutated(lambda t: edit_csv(
        t, "customers_SAMPLE.csv",
        lambda r: r[1].__setitem__(2, "")))
    check("validator rejects blank non-nullable", err is not None, err)
    err = mutated(lambda t: edit_csv(
        t, "payments_SAMPLE.csv",
        lambda r: r[1].__setitem__(2, "999999")))
    check("validator rejects orphan payment customer",
          err is not None, err)
    err = mutated(lambda t: edit_csv(
        t, "products_SAMPLE.csv",
        lambda r: r.append([r[1][0]] + ["X"] * 6)))
    check("validator rejects conflicting duplicate",
          err is not None, err)
    tmp = Path(tempfile.mkdtemp())
    for f in RAW.iterdir():
        shutil.copy(f, tmp / f.name)
    edit_csv(tmp, "products_SAMPLE.csv", lambda r: r.append(r[1]))
    _, dup = load_inputs(tmp)
    check("validator absorbs identical duplicate",
          dup["products"] == 1)
    shutil.rmtree(tmp, ignore_errors=True)
    # variant inputs that used to slip through (18 Dec review):
    # leading-zero duplicate id crashed the SQLite load, huge
    # integers overflowed it, lowercase city broke Lesson 4's
    # equivalence, and payment rows could contradict their order
    tmp = Path(tempfile.mkdtemp())
    for f in RAW.iterdir():
        shutil.copy(f, tmp / f.name)
    edit_csv(tmp, "customers_SAMPLE.csv",
             lambda r: r.append(["0001"] + r[1][1:]))
    _, dup = load_inputs(tmp)
    check("validator absorbs leading-zero identical duplicate",
          dup["customers"] == 1)
    shutil.rmtree(tmp, ignore_errors=True)
    err = mutated(lambda t: edit_csv(
        t, "customers_SAMPLE.csv",
        lambda r: r.append(["0001", "Different Name"] + r[1][2:])))
    check("validator rejects leading-zero conflicting duplicate",
          err is not None, err)
    err = mutated(lambda t: edit_csv(
        t, "products_SAMPLE.csv",
        lambda r: r[1].__setitem__(5, "99999999999999999999")))
    check("validator rejects integer SQLite cannot store",
          err is not None, err)
    err = mutated(lambda t: edit_csv(
        t, "customers_SAMPLE.csv",
        lambda r: r[1].__setitem__(2, "lahore")))
    check("validator rejects non-canonical city case",
          err is not None, err)
    err = mutated(lambda t: edit_csv(
        t, "customers_SAMPLE.csv",
        lambda r: r[1].__setitem__(2, " Lahore ")))
    check("validator rejects padded field value",
          err is not None, err)
    err = mutated(lambda t: edit_csv(
        t, "products_SAMPLE.csv",
        lambda r: r[2].__setitem__(1, r[1][1])))
    check("validator rejects duplicate SKU", err is not None, err)
    err = mutated(lambda t: edit_csv(
        t, "customers_SAMPLE.csv",
        lambda r: r[2].__setitem__(4, r[1][4])))
    check("validator rejects duplicate email", err is not None, err)

    def payment_mismatch(tmp):
        def fn(rows):
            for row in rows[1:]:
                if row[2]:
                    row[2] = "2" if row[2] != "2" else "3"
                    break
        edit_csv(tmp, "payments_SAMPLE.csv", fn)
    err = mutated(payment_mismatch)
    check("validator rejects payment customer != order customer",
          err is not None, err)
    err = mutated(lambda t: edit_csv(
        t, "payments_SAMPLE.csv",
        lambda r: r.append(["999999"] + r[1][1:])))
    check("validator rejects second payment for one order",
          err is not None, err)
    err = mutated(lambda t: edit_csv(
        t, "payments_SAMPLE.csv",
        lambda r: r[1].__setitem__(
            6, "Refunded" if r[1][6] == "Paid" else "Paid")))
    check("validator rejects payment status != order status",
          err is not None, err)

    def discount_over_subtotal(tmp):
        # keep total and the matching payment consistent so the
        # discount rule itself is what fires
        rows = list(csv.reader(open(tmp / "orders_SAMPLE.csv")))
        subtotal = int(rows[1][6])
        rows[1][7] = str(subtotal + 100)
        rows[1][8] = "250"
        rows[1][9] = "150"
        with open(tmp / "orders_SAMPLE.csv", "w", newline="") as f:
            csv.writer(f).writerows(rows)
        pays = list(csv.reader(open(tmp / "payments_SAMPLE.csv")))
        for row in pays[1:]:
            if row[1] == rows[1][0]:
                row[5] = "150"
        with open(tmp / "payments_SAMPLE.csv", "w", newline="") as f:
            csv.writer(f).writerows(pays)
    err = mutated(discount_over_subtotal)
    check("validator rejects discount above subtotal",
          err is not None and "discount" in err, err)

    # --- generator determinism + build reproducibility --------------
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "raw"
        gen = subprocess.run(
            [PY, str(ROOT / "src" / "generate_data.py"),
             "--outdir", str(out)], capture_output=True, text=True)
        check("generator runs clean", gen.returncode == 0,
              gen.stderr.strip().splitlines()[-1:]
              and gen.stderr.strip().splitlines()[-1])
        if gen.returncode == 0:
            for f in sorted(RAW.iterdir()):
                check(f"generator deterministic {f.name}",
                      hashlib.sha256((out / f.name).read_bytes())
                      .hexdigest()
                      == hashlib.sha256(f.read_bytes()).hexdigest())

    def strip_timing(obj):
        if isinstance(obj, dict):
            # vm_instructions_approx is progress-handler
            # granularity (multiples of 100) and can land one
            # step either side between runs -- approximate by
            # design, so it is not a deterministic field
            return {k: strip_timing(v) for k, v in obj.items()
                    if k not in ("median_ms", "median_ms_speedup_x",
                                 "median_insert_ms",
                                 "insert_cost_vs_no_index_x",
                                 "vm_instructions_approx")}
        if isinstance(obj, list):
            return [strip_timing(v) for v in obj]
        return obj

    with tempfile.TemporaryDirectory() as td:
        proj = Path(td) / "proj"
        shutil.copytree(ROOT, proj, ignore=shutil.ignore_patterns(
            "outputs", "demo.db", "__pycache__"))
        (proj / "outputs").mkdir()
        built = subprocess.run(
            [PY, str(proj / "src" / "build.py")],
            capture_output=True, text=True)
        # a failed rebuild (e.g. reportlab not installed) must
        # be reported as a failed check, never crash checks.py
        # and hide every earlier result
        check("build runs clean in a fresh copy",
              built.returncode == 0,
              built.stderr.strip().splitlines()[-1:]
              and built.stderr.strip().splitlines()[-1])
        if built.returncode == 0:
            rebuilt = json.loads(
                (proj / "outputs" / "summary.json").read_text())
            check("build reproducible (deterministic fields)",
                  strip_timing(rebuilt) == strip_timing(summary))
            for stem in lessons:
                a = list(csv.DictReader(
                    open(OUT / f"lesson_{stem}.csv")))
                b = list(csv.DictReader(
                    open(proj / "outputs" / f"lesson_{stem}.csv")))
                for ra, rb in zip(a, b):
                    ra.pop("median_ms")
                    rb.pop("median_ms")
                    ra.pop("vm_instructions_approx")
                    rb.pop("vm_instructions_approx")
                check(f"lesson CSV reproducible {stem}", a == b)

    if FAILED:
        print(f"FAIL {len(FAILED)} of {PASSED + len(FAILED)} checks")
        for f in FAILED:
            print(" -", f)
        return 1
    print(f"all {PASSED} checks pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
