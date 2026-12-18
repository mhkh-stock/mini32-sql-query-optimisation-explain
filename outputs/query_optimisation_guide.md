# Mini #32 guide -- SQL query optimisation & EXPLAIN

SAMPLE data only (fictional Swat Valley Stores, seed 321). 36,000 orders, 92,378 order lines, 10,000 customers, 600 products, 32,624 payments, Jan 2023 - Dec 2025, SQLite. The shipped schema has primary keys only; every index in this pack is created inside its lesson.

## How to read EXPLAIN QUERY PLAN

- `SCAN t` -- read every row of t. Fine for small tables and whole-table aggregates; a red flag under a selective filter.
- `SEARCH t USING INDEX i (col=?)` -- seek into index i and walk only matching entries. The parenthesised part shows which columns actually constrained the seek; a column missing there was filtered row by row.
- `USING COVERING INDEX` -- every column the query needs is in the index; the table itself is never opened.
- `USE TEMP B-TREE FOR ORDER BY / GROUP BY` -- an extra sort pass. An index delivering rows in the needed order removes it.
- `LIST SUBQUERY` / `CORRELATED SCALAR SUBQUERY` -- a subquery materialised once, or re-run per outer row.
- `MULTI-INDEX OR` -- SQLite already split an OR into per-branch seeks; rewriting it may change nothing.

Read the plan for the node types and the seek columns first; only then look at timings. Timings move with the machine, cache and load -- plan shape and rows examined are the durable evidence, which is why every lesson in this pack proves (1) identical result hash, (2) rows examined / table fetches as counted equivalents, and only (3) median CPU time as support.

## The 10 lessons (headline pair per lesson)

| # | Lesson | Rows | Examined before -> after | Table fetches before -> after | Median CPU ms before -> after* |
|---|---|---|---|---|---|
| 01 | Missing index on a filter column (`lessons/01_missing_index_filter.sql`) | 38 | 36,000 -> 38 | 36,000 -> 38 | 4.834 -> 0.06 |
| 02 | Composite index column order (equality before range) (`lessons/02_composite_index_column_order.sql`) | 63 | 1,427 -> 63 | 63 -> 63 | 0.353 -> 0.1 |
| 03 | Covering index (index-only scan) (`lessons/03_covering_index.sql`) | 1,702 | 1,702 -> 1,702 | 1,702 -> 0 | 3.462 -> 2.144 |
| 04 | Sargable predicates (function, LIKE, case) (`lessons/04_sargable_predicates.sql`) | 1,427 | 36,000 -> 1,427 | 1,427 -> 1,427 | 17.915 -> 3.353 |
| 05 | OR -> IN / UNION (and what does the work) (`lessons/05_or_in_union.sql`) | 2,201 | 36,000 -> 2,201 | 36,000 -> 2,201 | 9.546 -> 5.312 |
| 06 | NOT IN vs NOT EXISTS (the NULL trap) (`lessons/06_not_in_vs_not_exists_nulls.sql`) | 1,177 | 42,226 -> 18,823 | 42,226 -> 10,000 | 20.737 -> 4.8 |
| 07 | Join order and the foreign-key index (`lessons/07_join_fk_index.sql`) | 76 | 92,378 -> 105 | 184,832 -> 181 | 11.901 -> 0.146 |
| 08 | GROUP BY with a sorted covering index (`lessons/08_group_by_sorted_index.sql`) | 16 | 36,000 -> 36,000 | 36,000 -> 0 | 35.745 -> 6.041 |
| 09 | SELECT only the columns you need (`lessons/09_select_only_needed_columns.sql`) | 1,235 | 1,235 -> 1,235 | 1,235 -> 0 | 6.147 -> 1.681 |
| 10 | Pagination: OFFSET vs keyset (`lessons/10_pagination_offset_vs_keyset.sql`) | 20 | 20,020 -> 20 | 20 -> 20 | 1.15 -> 0.058 |

\* Median CPU time of 5 runs on the build machine; machine-dependent, supporting evidence only.

Lesson 6's buggy NOT IN variant returns 0 rows (the NULL trap) and is excluded from the identical-result proof on purpose; its headline pair is the corrected NOT IN against NOT EXISTS. The LEFT JOIN twin of NOT EXISTS examines 42,226 entries -- it walks every matching payment entry instead of stopping at the first -- so NOT EXISTS is the cheaper correct form here, not just the clearer one. Lesson 9's proof hashes the four shared columns because the column lists differ by design. Lessons 3, 8 and 9 examine the same number of rows before and after; their saving is table fetches (and, in 9, bytes returned), reported as such.

## Index design rules (what the lessons add up to)

1. Index foreign keys and selective filter columns (Lessons 1, 7). SQLite and Postgres do not do this for you.
2. Composite order: equality columns first, then one range column, then ORDER BY columns (Lesson 2).
3. Cover the columns a hot query reads, if the index size is worth it (Lessons 3, 8, 9). SQLite: extra key columns; Postgres/SQL Server: INCLUDE (...).
4. Keep predicates sargable: no function on the column, half-open date ranges, LIKE prefix not contains (Lesson 4).
5. IN / UNION shape matters less than having the index; check whether the planner already rewrote your OR (Lesson 5).
6. NOT EXISTS over NOT IN whenever the subquery column can be NULL (Lesson 6).
7. Let an index deliver GROUP BY / ORDER BY order instead of sorting (Lessons 1, 8).
8. Name your columns; SELECT * fetches bytes nobody reads and breaks when the schema changes (Lesson 9).
9. Paginate by keyset cursor, not deep OFFSET (Lesson 10).
10. Re-check the plan after data growth: the planner chooses by estimated cost, and ANALYZE (sqlite_stat1) sharpens those estimates on skewed data.

## When indexes hurt

Inserting 5,000 orders into a copy of this database, median of 5 (timing machine-dependent; index bytes from dbstat on the 36,000-order database before the batch, deterministic):

| Secondary indexes on orders | Index size | Median insert ms | vs no index |
|---|---|---|---|
| 0 | 0.00 MB | 66.3 | 1.0x |
| 1 | 1.10 MB | 73.5 | 1.11x |
| 3 | 3.28 MB | 82.5 | 1.24x |
| 5 | 5.07 MB | 93.1 | 1.4x |

Every index is a second copy of its columns that every INSERT/UPDATE/DELETE must maintain, plus storage and cache pressure. Index for the queries you actually run; drop indexes nothing uses; be suspicious of indexing low-selectivity columns alone (a status index helps here only because Refunded/Pending are rare -- for Completed at 86% of rows the planner may rightly prefer a scan).

## Honest limits

- SAMPLE data with planted traps; sizes and skew are chosen so plans are visible, not measured from a real store.
- Plans are SQLite plans. The principles (seek vs scan, covering, sargable, keyset) transfer to Postgres/MySQL; syntax and planner details differ (INCLUDE, EXPLAIN ANALYZE output, index types).
- Rows examined / table fetches are counted equivalents defined per lesson (see src/build.py registry), not a hardware counter: examined = table rows scanned plus secondary-index entries walked over every access path (correlated searches included); fetches = table rows actually read (DeferredSeek means a non-covering index fetches one row per match, not per entry walked). VM instruction counts are approximate (progress-handler granularity). Bytes returned is pipe-joined UTF-8 plus a newline per row, a serialisation equivalent.
- Median CPU ms values are from one build machine and will differ elsewhere; no headline claim rests on them.
- One database size, one skew profile. At 10x or 0.1x the data, some planner choices flip -- which is itself the lesson: measure on data shaped like yours.
