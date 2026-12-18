# Mini #32 — SQL Query Optimisation & EXPLAIN Pack

**Status:** published 17 Dec 2026. I re-audited the whole pack
on 18 Dec 2026 — variant inputs, equivalence proofs, counted
work — and corrected the numbers and gaps I found; the
corrections are logged in `DOCUMENTATION.md`.

**SAMPLE / DEMO data only.** I invented Swat Valley Stores for
this pack (a fresh name, not reused from my earlier minis).
I never claim this as real client work.

**Why I built this pack:** my earlier minis taught querying,
modelling, cohorts and tests — but not why a correct query is
slow, or how to prove a faster one is still correct. I take a
36,000-order / 92,378-order-line retail database shipped with
**primary keys only, no secondary indexes**, and fix ten slow
queries one at a time: I read the plan with
`EXPLAIN QUERY PLAN`, apply one change, then prove the result
set is identical and the work really fell.

## Business question

"Which of our slow queries are slow because of missing or
mis-shaped indexes, which are slow because of how they are
written — and how do we prove each fix changed the cost, not
the answer?"

## The evidence standard I hold every lesson to

1. **Identical result:** SHA-256 over an unambiguous encoding
   of the ordered result rows, before vs after. Two stated
   exceptions: Lesson 6's buggy `NOT IN` variant (returns
   0 rows — that is the trap, shown as wrong) and Lesson 9
   (hash over the four shared columns, because the column
   lists differ by design).
2. **Work reduced, deterministically:** rows examined and table
   row fetches as counted equivalents I define per lesson
   below, plus asserted plan nodes (`SCAN` vs `SEARCH`,
   `COVERING`, `TEMP B-TREE`).
3. **Timing last:** median-of-5 CPU-time timings are supporting
   evidence only and **machine-dependent** wherever they
   appear. No headline claim of mine rests on them.

## Headline numbers (verified, SAMPLE data)

| Measure | Value |
|---|---|
| Database | 10,000 customers · 600 products · 36,000 orders · 92,378 order lines · 32,624 payments (Jan 2023 – Dec 2025) |
| Orders by status | 30,977 Completed (PKR 1,116,200,209) · 2,822 Cancelled · 1,460 Refunded · 741 Pending |
| Biggest work reduction | Lesson 10 keyset pagination: 20,020 rows examined → 20 (1001.0x), identical 20-row page |
| Missing filter index (L1) | 36,000 examined → 38 for the busiest customer's history |
| Composite order (L2) | wrong order walks 1,427 June entries → right order 63 |
| Covering index (L3) | same 1,702 rows examined; table fetches 1,702 → 0 |
| Sargable predicates (L4) | 36,000 → 1,427 examined (date range; table fetches 1,427 either way — SQLite defers the lookup); 600 → 18 (LIKE prefix, needs the `COLLATE NOCASE` index); 10,000 → 2,179 (no `LOWER()`, valid because I enforce canonical city case) |
| OR → IN (L5) | 36,000 → 2,201; OR with the same index plans identically — the index does the work |
| NOT IN trap (L6) | 398 NULL `payments.customer_id` rows make buggy `NOT IN` return **0**; true answer 1,177 never-paid customers; corrected `NOT IN` → `NOT EXISTS` examines 42,226 → 18,823 (the `LEFT JOIN` twin examines 42,226 — it walks every matching payment entry) |
| Join + FK index (L7) | 92,378 examined → 105 (879.8x), identical 76 rows; table fetches 184,832 → 181 |
| Half-fix trap (L7) | indexing `orders` only: 29 full scans of 92,378 lines (2,678,991 examined) — slower than no fix |
| GROUP BY (L8) | same 36,000 examined (whole-table aggregate); temp B-tree removed, fetches 36,000 → 0; the sum is order value by status, not recognised revenue |
| SELECT * (L9) | same 1,235 rows; fetches 1,235 → 0; bytes returned 210,197 → 44,952 (4.7x) |
| Pagination (L10) | page 1001: OFFSET examines 20,020 entries → keyset 20, identical page, tiebreak included |
| Write cost of indexes | inserting 5,000 orders with 5 secondary indexes costs measurably more median time than with none (machine-dependent; the guide table carries my build machine's figures) and 5.07 MB of index on the 36,000-order database before the batch (dbstat, deterministic) |

## The planted traps (I report them, never remove them)

- **NULLs in `payments.customer_id`** (398 legacy guest rows):
  `NOT IN` silently returns zero rows. Lesson 6 demonstrates
  it, then fixes it and proves the correct forms equal — and
  shows `NOT EXISTS` is cheaper than the `LEFT JOIN` form, not
  just clearer.
- **A half-fix that hurts:** indexing one side of a join
  without the foreign key turns one scan into 29 scans
  (Lesson 7).
- **LIKE contains vs prefix** return the same rows here only
  because SAMPLE product names start with the type word and
  never repeat it — a checked property of this data, stated in
  Lesson 4, not a general rewrite rule. The prefix seek also
  needs the `COLLATE NOCASE` index; a plain index scans.
- **Case canonicalisation:** Lesson 4's `LOWER(city)` rewrite
  is equivalent only because I enforce canonical city spelling
  in validation and the schema. On mixed-case data it would
  drop rows, and my checks demonstrate that.
- **Skew:** customer 1 has 38 orders, product 1 has 1,702
  lines; selective predicates really are selective, which is
  when indexes pay. A status index helps for rare statuses
  (Refunded/Pending); for Completed at 86% of orders a scan can
  be the right plan.

## What is inside

| Path | What |
|---|---|
| `data/schema.sql` | Five tables, primary keys only — the as-found state; no secondary indexes on purpose |
| `data/raw/*_SAMPLE.csv` | SAMPLE customers / products / orders / order_items / payments |
| `data/README.md` | Data dictionary + planted traps |
| `lessons/01..10_*.sql` | The 10 lessons: before query + plan query, fix DDL, after query + plan query, with my reading notes |
| `src/generate_data.py` | Deterministic SAMPLE generator (seed 321) |
| `src/validate.py` | Input validation: governed vocabularies incl. canonical cities, totals reconcile to lines, payment shape, no orphans/conflicting duplicates |
| `src/build.py` | Validate → load → replay lessons on fresh copies → lesson CSVs, summary, charts, guide (staged; bad input leaves previous outputs untouched) |
| `src/checks.py` | Independent verification: Python recomputation from the CSVs, plan replay, synthetic variant checks, validator edge cases |
| `outputs/lesson_*.csv` | Per-variant rows, hash, examined, fetches, bytes, median CPU ms, plan |
| `outputs/summary.json` | Every headline number, machine-readable |
| `outputs/chart_rows_examined.png` | Rows examined, headline pair per lesson (log scale) |
| `outputs/chart_median_ms.png` | Median CPU ms, headline pair (machine-dependent support) |
| `outputs/chart_write_cost.png` | Insert cost + index size vs index count |
| `outputs/query_optimisation_guide.md` / `.pdf` | How I read EXPLAIN, index rules, when indexes hurt |
| `DOCUMENTATION.md` | My design notes, definitions, and the 18 Dec correction log |

## How to run

```bash
pip install -r requirements.txt
python3 src/generate_data.py   # deterministic SAMPLE CSVs (seed 321)
python3 src/build.py           # lessons, charts, guide, summary
python3 src/checks.py          # independent verification, all pass
```

`data/demo.db` is rebuilt locally and gitignored (not
uploaded); it is the as-found database with no lesson indexes,
so any lesson file can be replayed against a copy of it. I
validate inputs before anything is written: an unknown status
or non-canonical city, an orphan row, a total that does not
reconcile to its order lines, a payment that contradicts its
order, or a conflicting duplicate stops the build with a
one-line FAIL naming the file and line, leaving the previous
database and outputs untouched. Identical re-landed rows are
absorbed and counted, never double-counted — including
leading-zero spellings of the same id. The one allowed blank
is `payments.customer_id` — the planted legacy guest rows.

## Definitions I use

- **Rows examined (counted equivalent):** table rows scanned
  plus secondary-index entries walked, summed over every
  access path in the plan, correlated searches included, as
  defined per variant in `src/build.py` and recomputed from
  the CSVs in `src/checks.py`. Primary-key probes are counted
  under table fetches, not here. Not a hardware counter.
- **Table row fetches:** table rows actually read. A table
  `SCAN` fetches every row; a covering index fetches none; a
  non-covering index fetches one row per match, not per entry
  walked, because SQLite defers the table lookup until a
  non-index column is needed.
- **Identical result:** same row count and same SHA-256 over
  the ordered rows, encoded unambiguously (JSON type/value
  pairs) so a `|` inside a value, a NULL versus an empty
  string, or `1` versus `"1"` can never collide.
- **Bytes returned:** pipe-joined UTF-8 plus one newline per
  row — a serialisation equivalent for comparing column
  lists, not a wire measurement.
- **Median ms:** median CPU time (`time.process_time()`) of
  5 timed samples on the build machine — I use CPU time
  rather than wall clock so shared-machine load distorts it
  less; still machine-dependent, compare shapes, not
  absolute values.

## Honest limits

- All data is SAMPLE with planted traps; sizes and skew are
  chosen so plans are visible, not measured from a real store.
- Plans are SQLite plans. The principles — seek vs scan,
  covering indexes, sargable predicates, keyset pagination,
  `NOT EXISTS` over nullable `NOT IN` — transfer to
  Postgres/MySQL; syntax and planner details differ (SQLite
  has no `INCLUDE` clause; Postgres/SQL Server do).
- One database size, one skew profile. At 10x or 0.1x the
  data, some planner choices flip; measure on data shaped
  like yours, and re-check plans after growth (`ANALYZE`
  included — Lesson 7 shows statistics changing the plan).
- Indexes are not free: write cost and storage are measured in
  the guide, and Lessons 3/8/9 honestly report unchanged rows
  examined where the saving is fetches/bytes instead.
- My counted equivalents are definitions, stated above and in
  the code, not counters SQLite exposes. Where a definition
  could flatter a fix, I count the extra work (Lesson 6's
  correlated searches, Lesson 7's second index) rather than
  leave it out.
