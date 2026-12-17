-- Lesson 2: composite index column order (equality before range).
-- Question: "refunded orders in June 2025" -- 63 of 36,000 orders.
--
-- BEFORE: an index exists, but in the wrong order for this query:
-- (order_date, status). The range on the FIRST column is usable,
-- so the plan is a SEARCH -- but it must walk every June 2025
-- order (1,427 index entries) and filter status row by row,
-- because once a range starts, later columns are no longer in a
-- useful order for seeking. It also needs a temp B-tree for the
-- right part of the ORDER BY.
--
-- FIX: (status, order_date) -- equality column first, range
-- column second. Now the SEARCH seeks straight to the
-- (Refunded, June 2025) slice: 63 entries, and the entries are
-- already in (order_date, order_id) order inside that slice.
--
-- Rule: in a composite index, put equality (=, IN) columns first,
-- then at most one range column, then ORDER BY columns. The same
-- two columns in the other order are a different, weaker index.
-- PROOF: identical 63 rows / hash; examined 1,427 -> 63.

-- @setup: wrong_order_index
CREATE INDEX idx_orders_date_status
    ON orders (order_date, status);

-- @query: before
SELECT order_id, customer_id, order_date, total_pkr
FROM orders
WHERE status = 'Refunded'
  AND order_date >= '2025-06-01'
  AND order_date <  '2025-07-01'
ORDER BY order_date, order_id;

-- @plan: before
EXPLAIN QUERY PLAN
SELECT order_id, customer_id, order_date, total_pkr
FROM orders
WHERE status = 'Refunded'
  AND order_date >= '2025-06-01'
  AND order_date <  '2025-07-01'
ORDER BY order_date, order_id;

-- @fix: right_order_index
DROP INDEX idx_orders_date_status;
CREATE INDEX idx_orders_status_date
    ON orders (status, order_date);

-- @query: after
SELECT order_id, customer_id, order_date, total_pkr
FROM orders
WHERE status = 'Refunded'
  AND order_date >= '2025-06-01'
  AND order_date <  '2025-07-01'
ORDER BY order_date, order_id;

-- @plan: after
EXPLAIN QUERY PLAN
SELECT order_id, customer_id, order_date, total_pkr
FROM orders
WHERE status = 'Refunded'
  AND order_date >= '2025-06-01'
  AND order_date <  '2025-07-01'
ORDER BY order_date, order_id;
