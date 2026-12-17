# Mini #32 — SQL Query Optimisation & EXPLAIN Pack

**Status:** published 17 Dec 2026.

**SAMPLE / DEMO data only.** Swat Valley Stores is a fictional
store invented for this pack (a fresh name, not reused from
earlier minis). Never claimed as real client work.

**Why this pack:** earlier minis taught querying, modelling,
cohorts and tests — but not why a correct query is slow, or how
to prove a faster one is still correct. This pack takes a
36,000-order / 92,378-order-line retail database shipped with
**primary keys only, no secondary indexes**, and fixes ten slow
queries one at a time: read the plan with `EXPLAIN QUERY PLAN`,
apply one change, then prove the result set is identical and the
work really fell.

## Business question

"Which of our slow queries are slow because of missing or
mis-shaped indexes, which are slow because of how they are
written — and how do we prove each fix changed the cost, not
the answer?"

## The evidence standard (every lesson)

1. **Identical result:** SHA-256 over the ordered result rows,
   before vs after. Two stated exceptions: Lesson 6's buggy
   `NOT IN` variant (returns 0 rows — that is the trap, shown
   as wrong) and Lesson 9 (hash over the four shared columns,
   because the column lists differ by design).
2. **Work reduced, deterministically:** rows examined and table
   row fetches as counted equivalents defined per lesson (a
   `SCAN` examines every row; a `SEARCH` examines the index
   entries it walks; a non-covering index fetches one table row
   per match; a covering index fetches none), plus asserted
   plan nodes (`SCAN` vs `SEARCH`, `COVERING`, `TEMP B-TREE`).
3. **Wall-clock last:** median-of-5 timings are supporting
   evidence only and **machine-dependent** wherever they
   appear. No headline claim rests on them.

## Headline numbers (verified, SAMPLE data)

| Measure | Value |
|---|---|
| Database | 10,000 customers · 600 products · 36,000 orders · 92,378 order lines · 32,624 payments (Jan 2023 – Dec 2025) |
| Orders by status | 30,977 Completed (PKR 1,116,200,209) · 2,822 Cancelled · 1,460 Refunded · 741 Pending |
| Biggest work reduction | Lesson 7 join: 92,378 rows examined → 76 (1,215.5x), identical 76 rows |
| Missing filter index (L1) | 36,000 examined → 38 for the busiest customer's history |
| Composite order (L2) | wrong order walks 1,427 June entries → right order 63 |
| Covering index (L3) | same 1,702 rows examined; table fetches 1,702 → 0 |
| Sargable predicates (L4) | 36,000 → 1,427 (date range); 600 → 18 (LIKE prefix); 10,000 → 2,179 (no `LOWER()`) |
| OR → IN (L5) | 36,000 → 2,201; OR with the same index plans identically — the index does the work |
| NOT IN trap (L6) | 398 NULL `payments.customer_id` rows make buggy `NOT IN` return **0**; true answer 1,177 never-paid customers |
| Half-fix trap (L7) | indexing `orders` only: 29 full scans of 92,378 lines (~2.68M examined) — slower than no fix |
| GROUP BY (L8) | same 36,000 examined (whole-table aggregate); temp B-tree removed, fetches 36,000 → 0 |
| SELECT * (L9) | same 1,235 rows; fetches 1,235 → 0; bytes returned 210,197 → 44,952 (4.7x) |
| Pagination (L10) | page 1001: OFFSET examines 20,020 entries → keyset 20, identical page |
| Write cost of indexes | inserting 5,000 orders: 0 indexes = 1.0x, 5 indexes ≈ 1.9–2.4x median time (machine-dependent) and 5.07 MB of index (dbstat, deterministic) |

## The planted traps (reported, never removed)

- **NULLs in `payments.customer_id`** (398 legacy guest rows):
  `NOT IN` silently returns zero rows. Lesson 6 demonstrates it,
  then fixes it two ways and proves both equal.
- **A half-fix that hurts:** indexing one side of a join without
  the foreign key turns one scan into 29 scans (Lesson 7).
- **LIKE contains vs prefix** return the same rows here only
  because SAMPLE product names start with the type word and never
  repeat it — a checked property of this data, stated in Lesson
  4, not a general rewrite rule.
- **Skew:** customer 1 has 38 orders, product 1 has 1,702 lines;
  selective predicates really are selective, which is when
  indexes pay. A status index helps for rare statuses
  (Refunded/Pending); for Completed at 86% of orders a scan can
  be the right plan.

## What is inside

| Path | What |
|---|---|
| `data/schema.sql` | Five tables, primary keys only — the as-found state; no secondary indexes on purpose |
| `data/raw/*_SAMPLE.csv` | SAMPLE customers / products / orders / order_items / payments |
| `data/README.md` | Data dictionary + planted traps |
| `lessons/01..10_*.sql` | The 10 lessons: before query + plan query, fix DDL, after query + plan query, with reading notes |
| `src/generate_data.py` | Deterministic SAMPLE generator (seed 321) |
| `src/validate.py` | Input validation: governed vocabularies, totals reconcile to lines, no orphans/conflicting duplicates |
| `src/build.py` | Validate → load → replay lessons on fresh copies → lesson CSVs, summary, charts, guide (staged; bad input leaves previous outputs untouched) |
| `src/checks.py` | Independent verification: Python recomputation from the CSVs, plan replay, edge cases |
| `outputs/lesson_*.csv` | Per-variant rows, hash, examined, fetches, bytes, median ms, plan |
| `outputs/summary.json` | Every headline number, machine-readable |
| `outputs/chart_rows_examined.png` | Rows examined before/after (log scale) |
| `outputs/chart_median_ms.png` | Median ms before/after (machine-dependent support) |
| `outputs/chart_write_cost.png` | Insert cost + index size vs index count |
| `outputs/query_optimisation_guide.md` / `.pdf` | How to read EXPLAIN, index rules, when indexes hurt |

## How to run

```bash
pip install -r requirements.txt
python3 src/generate_data.py   # deterministic SAMPLE CSVs (seed 321)
python3 src/build.py           # lessons, charts, guide, summary
python3 src/checks.py          # independent verification, all pass
```

`data/demo.db` is rebuilt locally and gitignored (not uploaded);
it is the as-found database with no lesson indexes, so any lesson
file can be replayed against a copy of it. Inputs are validated
before anything is written: an unknown status, an orphan row, a
total that does not reconcile to its order lines, or a
conflicting duplicate stops the build with a one-line FAIL naming
the file and line, leaving the previous database and outputs
untouched. Identical re-landed rows are absorbed and counted,
never double-counted. The one allowed blank is
`payments.customer_id` — the planted legacy guest rows.

## Definitions

- **Rows examined (counted equivalent):** index entries walked
  plus table rows scanned, as defined per variant in
  `src/build.py` and recomputed from the CSVs in
  `src/checks.py`. Not a hardware counter.
- **Table row fetches:** rows read from the table itself. A
  covering index fetches none; a non-covering `SEARCH` fetches
  one per match; a table `SCAN` fetches every row.
- **Identical result:** same row count and same SHA-256 over the
  ordered rows (`|` -joined values, one row per line).
- **Median ms:** median of 5 timed samples on the build machine,
  machine-dependent; compare shapes, not absolute values.

## Honest limits

- All data is SAMPLE with planted traps; sizes and skew are
  chosen so plans are visible, not measured from a real store.
- Plans are SQLite plans. The principles — seek vs scan,
  covering indexes, sargable predicates, keyset pagination,
  `NOT EXISTS` over nullable `NOT IN` — transfer to
  Postgres/MySQL; syntax and planner details differ (SQLite has
  no `INCLUDE` clause; Postgres/SQL Server do).
- One database size, one skew profile. At 10x or 0.1x the data,
  some planner choices flip; measure on data shaped like yours,
  and re-check plans after growth (`ANALYZE` included — Lesson
  7 shows statistics changing the plan).
- Indexes are not free: write cost and storage are measured in
  the guide, and Lessons 3/8/9 honestly report unchanged rows
  examined where the saving is fetches/bytes instead.
