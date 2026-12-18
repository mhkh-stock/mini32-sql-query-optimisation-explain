# Mini #32 — my design and verification notes

I published this pack on 17 Dec 2026 and re-audited it end to
end on 18 Dec 2026: I fed it realistic variant inputs, I
recomputed every headline from the CSVs, and I hunted for
places where a before/after pair could return different rows,
where an index claim did not match the plan, and where my
counted work flattered a fix. This file records how the pack
works and exactly what that audit changed. All data is SAMPLE;
Swat Valley Stores is a store I invented for the pack.

## How I structured it

- `data/schema.sql` is the as-found state: five tables,
  primary keys only, no secondary indexes. Every index in the
  pack is created inside its lesson, so each before/after pair
  replays exactly from a fresh copy of `data/demo.db`.
- Each `lessons/NN_*.sql` file is the single source of truth
  for its SQL. Sections are marked `-- @setup`, `-- @query`,
  `-- @plan`, `-- @fix`. My build replays them in order on a
  fresh database copy and fails if a lesson's own `@plan`
  query disagrees with the live `EXPLAIN QUERY PLAN`, if the
  plan lacks a node I assert (`SEARCH`, `COVERING`) or carries
  one I forbid (`SCAN`, `TEMP B-TREE`), or if the lesson's
  query set and my measurement registry disagree.
- `src/build.py` validates, loads, replays, and writes the
  lesson CSVs, `summary.json`, three charts and the guide.
  Outputs are staged and only swapped in on full success, so
  a bad input leaves the previous database and outputs
  untouched.
- `src/checks.py` is my independent check: I recompute every
  expected result set and counted-work figure in plain Python
  from the CSVs (no SQL for the expected values), replay the
  lessons and compare plans, hashes, counts, bytes and index
  sizes against `summary.json`, verify the generator is
  deterministic and the build reproducible in its
  deterministic fields, and run the variant and validator
  cases below. Median timings are checked only for presence,
  never equality — they are machine-dependent.

## The definitions I count with

- **Rows examined:** table rows scanned plus secondary-index
  entries walked, summed over every access path in the plan,
  correlated searches included. Primary-key probes count
  under table fetches instead. This is a counted equivalent I
  define per variant in `src/build.py`, not a hardware
  counter — SQLite exposes no such counter.
- **Table row fetches:** table rows actually read. A table
  scan fetches every row. A covering index fetches none. A
  non-covering index fetches one row per match, not per entry
  walked, because SQLite defers the table lookup
  (`DeferredSeek` in the bytecode) until a non-index column
  is output.
- **Identical result:** same row count and same SHA-256 over
  the ordered rows, encoded as JSON type/value pairs so
  delimiters inside values, NULL versus empty string, and
  integer versus text can never collide.
- **Bytes returned:** pipe-joined UTF-8 plus a newline per
  row, a serialisation equivalent for Lesson 9's column-list
  comparison.

## What my 18 Dec 2026 audit found and fixed

Counted work (headlines recomputed; row sets never changed):

1. Lesson 6 `NOT EXISTS` examined was understated as 10,000.
   It also visits one payment-index entry per customer who
   has paid (8,823), so the honest count is 18,823 and the
   reduction is 42,226 → 18,823 (2.2x), not 4.2x. Its
   `LEFT JOIN` twin walks every non-NULL payment entry, so
   it examines 42,226 — I now state that instead of implying
   the two forms cost the same.
2. Lesson 7 after examined was understated as 76 (lines
   only). Counting both indexes it is 29 + 76 = 105, so the
   join reduction is 92,378 → 105 (879.8x), and keyset
   pagination (20,020 → 20, 1001.0x) is now the pack's
   biggest reduction. The half-fix count is 2,678,991
   including the orders-index entries.
3. Lesson 4's date-function variant claimed 36,000 table
   fetches. The plan walks 36,000 date-index entries, but
   `DeferredSeek` means only the 1,427 June matches are
   fetched. Fetches are 1,427 on both sides of that pair;
   the saving is entries walked.
4. Lesson 7 and Lesson 10 counted-work formulas had
   hard-coded row counts (29, 76, 20,020). I made them
   data-derived so a variant dataset cannot silently inherit
   stale counts.

Equivalence and index claims:

5. Lesson 4's `LOWER(city)` rewrite is equivalent only under
   canonical city case. I now enforce canonical cities in
   `src/validate.py` and the schema `CHECK`s, and my checks
   show the two forms disagreeing on a synthetic mixed-case
   table so the limit is proven, not just stated.
6. Lesson 4's LIKE prefix seek needs the `COLLATE NOCASE`
   index — with a plain BINARY index the same query scans,
   because SQLite `LIKE` is case-insensitive for ASCII by
   default. The lesson now says so, and my checks replay
   both plans. I also noted the surviving temp B-tree sort.
7. Lesson 8's sum was named `revenue_pkr` although it
   includes Cancelled and Refunded orders in their own
   groups. I renamed it `order_value_pkr` everywhere.
8. Keyset pagination with tied timestamps: I verified on a
   synthetic all-tied table that the row-value cursor page
   equals the OFFSET page, so the order_id tiebreak claim is
   regression-checked.

Hashing:

9. My original result hash joined values with `|`, which
   collides: `("a|b", "c")` and `("a", "b|c")` hashed
   identically, as did NULL versus `""` and `1` versus
   `"1"`. I replaced it with the unambiguous encoding above;
   every hash in `summary.json` changed, no row set did. My
   checks now assert the three collisions are gone.

Validator and generator (variant inputs I actually fed it):

10. A leading-zero duplicate id (`0001` next to `1`) passed
    validation and then crashed the SQLite load on the
    primary key. I normalise integers before dedupe, so an
    identical re-landed row is absorbed and a conflicting
    one fails cleanly with file and line.
11. Oversized integers (beyond SQLite's signed 64-bit, or
    money beyond a sane PKR cap) passed validation and
    crashed the load with an overflow. I bound them in
    validation.
12. Payment rows could contradict their order: a second
    payment for one order, a customer who is not the order's
    customer, a status that does not match the order, a
    payment for a Cancelled order, a payment dated before
    the order. I reject all of these in validation (I keep
    `UNIQUE` out of the schema itself, since SQLite would
    implement it as an autoindex and break the
    primary-keys-only as-found state). Duplicate SKUs, duplicate
    customer emails, discounts above the subtotal, and padded
    field values (previously stripped silently) are likewise
    rejected now, with regression cases in `src/checks.py`.
13. The generator let 10 payment dates spill to 1 Jan 2026,
    outside the stated Dec 2025 window. I clamp payment
    dates inside the window and regenerated; only those
    10 dates changed, no headline moved.
14. `data/README.md` said 800 customers never order. The
    true count is 1,057 (800 ids sit outside the active pool
    and 257 inside it are never picked). Corrected.

Docs, checks and build robustness:

15. My README write-cost range (1.9–2.4x) disagreed with the
    measured summary (1.76x on the original build). I removed
    the stale range; the guide table carries the build
    machine's figures, labelled machine-dependent, and my
    checks pin the deterministic headlines in the README to
    `summary.json` so a stale figure fails loudly.
16. `src/checks.py` still asserted the README said "not yet
    published" after I published, so the suite was red
    (447 of 448). It now asserts the published status. A
    failed rebuild inside checks (for example `reportlab`
    not installed) also crashed the suite and hid every
    earlier result; subprocess failures are now reported as
    failed checks with the last error line.
17. Speedup ratios were computed from medians already
    rounded to 3 decimals, distorting fast queries. I now
    compute ratios from the unrounded medians. I also
    switched timing from wall clock to CPU time
    (`time.process_time()`): on my shared build machine,
    wall-clock medians under load were inflated several-fold
    and turned the write-cost curve non-monotonic, while CPU
    time tracks the work the query itself does. Timings
    remain machine-dependent supporting evidence.
18. The guide PDF table was 188mm wide on a 180mm text
    width. I resized the columns to fit and set explicit
    margins. Chart titles now say "headline pair per lesson"
    because Lesson 4 and Lesson 6 chart one pair, not every
    variant.
19. Smaller hardening: foreign keys are enforced during the
    load (`PRAGMA foreign_keys = ON`), duplicate or empty
    lesson sections fail cleanly, index-size extraction
    handles `UNIQUE` / `IF NOT EXISTS`, SQLite errors surface
    as one-line FAILs, build staging directories are
    gitignored, and status totals are ordered deterministically.
    VM instruction counts are progress-handler approximations
    that can land one 100-step either side between runs
    (Lesson 5 showed 39,600 vs 39,700), so my reproducibility
    check excludes them alongside the timings.

## Honest limits I keep in view

- SAMPLE data with planted traps; sizes and skew are chosen
  so plans are visible, not measured from a real store.
- SQLite plans. The principles transfer to Postgres/MySQL;
  syntax and planner details differ.
- One database size, one skew profile. Planner choices flip
  at other scales — measure on data shaped like yours.
- Timings move with the machine and its load. I keep them as
  supporting evidence only, and no headline rests on them.
