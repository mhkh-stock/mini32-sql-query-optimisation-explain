-- Lesson 10: pagination -- OFFSET vs keyset (cursor) paging.
-- Question: "page 1001 of the order list, newest first, 20 per
-- page" -- i.e. rows 20,001..20,020 of 36,000.
--
-- BEFORE: LIMIT 20 OFFSET 20000 with an index on
-- (order_date DESC, order_id DESC). The plan is a SCAN of the
-- index: SQLite walks and DISCARDS 20,000 entries to reach the
-- page. Page 1 is instant, page 1001 reads 20,020 entries, and
-- it gets linearly worse the deeper the user pages. OFFSET also
-- skips/repeats rows when new orders arrive between pages.
--
-- FIX: keyset pagination. Remember the last row of the previous
-- page -- here (order_date, order_id) = ('2024-10-10 11:29:30',
-- 16710), the 20,000th row, verified in checks.py -- and ask for
-- the next 20 strictly after it. The row-value comparison
-- (order_date, order_id) < (?, ?) SEARCHes straight to the
-- cursor: 20 entries read, however deep the page. The order_id
-- tiebreak is essential: timestamps repeat, and a cursor on
-- order_date alone would skip or repeat same-second orders.
--
-- PROOF: identical 20 rows / hash; entries examined 20,020 -> 20.
-- Keyset cannot jump to "page 1001" directly -- it pages forward
-- from a cursor. That is the right trade for feeds and infinite
-- scroll; keep OFFSET only for small, bounded page counts.

-- @setup: newest_first_index
CREATE INDEX idx_orders_newest
    ON orders (order_date DESC, order_id DESC);

-- @query: before_offset
SELECT order_id, order_date, customer_id, status, total_pkr
FROM orders
ORDER BY order_date DESC, order_id DESC
LIMIT 20 OFFSET 20000;

-- @plan: before_offset
EXPLAIN QUERY PLAN
SELECT order_id, order_date, customer_id, status, total_pkr
FROM orders
ORDER BY order_date DESC, order_id DESC
LIMIT 20 OFFSET 20000;

-- @query: after_keyset
SELECT order_id, order_date, customer_id, status, total_pkr
FROM orders
WHERE (order_date, order_id) < ('2024-10-10 11:29:30', 16710)
ORDER BY order_date DESC, order_id DESC
LIMIT 20;

-- @plan: after_keyset
EXPLAIN QUERY PLAN
SELECT order_id, order_date, customer_id, status, total_pkr
FROM orders
WHERE (order_date, order_id) < ('2024-10-10 11:29:30', 16710)
ORDER BY order_date DESC, order_id DESC
LIMIT 20;
