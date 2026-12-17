-- Lesson 9: SELECT only the columns you need.
-- Question: "completed orders in June 2025 for the ops list:
-- id, customer, date, total" -- 1,235 orders.
--
-- BEFORE: SELECT * with a plain (status, order_date) index. The
-- SEARCH finds the 1,235 entries, then SQLite fetches each full
-- table row -- all 12 columns, including shipping_address and
-- customer_note text the ops list never shows. Cost shows up as
-- 1,235 table lookups and about 4.7x the bytes returned.
--
-- FIX: name the four columns, and widen the index to cover them:
-- (status, order_date, order_id, customer_id, total_pkr). Plan:
-- SEARCH ... USING COVERING INDEX, zero table lookups, and only
-- the needed bytes cross to the application. order_id sits third
-- so entries stay in (order_date, order_id) order inside the
-- status slice and no sort is needed.
--
-- PROOF, stated precisely: the two result sets have different
-- columns by design, so the identical-result proof hashes the
-- four shared columns (order_id, customer_id, order_date,
-- total_pkr) in order -- same 1,235 rows, same hash. Bytes
-- returned and lookups are reported from the actual rows.
-- SELECT * also breaks silently when columns are added or
-- reordered; naming columns is correctness insurance, not style.

-- @setup: plain_status_date_index
CREATE INDEX idx_orders_status_date ON orders (status, order_date);

-- @query: before_select_star
SELECT *
FROM orders
WHERE status = 'Completed'
  AND order_date >= '2025-06-01'
  AND order_date <  '2025-07-01'
ORDER BY order_date, order_id;

-- @plan: before_select_star
EXPLAIN QUERY PLAN
SELECT *
FROM orders
WHERE status = 'Completed'
  AND order_date >= '2025-06-01'
  AND order_date <  '2025-07-01'
ORDER BY order_date, order_id;

-- @fix: covering_ops_index
DROP INDEX idx_orders_status_date;
CREATE INDEX idx_orders_ops_covering
    ON orders (status, order_date, order_id, customer_id, total_pkr);

-- @query: after_narrow_columns
SELECT order_id, customer_id, order_date, total_pkr
FROM orders
WHERE status = 'Completed'
  AND order_date >= '2025-06-01'
  AND order_date <  '2025-07-01'
ORDER BY order_date, order_id;

-- @plan: after_narrow_columns
EXPLAIN QUERY PLAN
SELECT order_id, customer_id, order_date, total_pkr
FROM orders
WHERE status = 'Completed'
  AND order_date >= '2025-06-01'
  AND order_date <  '2025-07-01'
ORDER BY order_date, order_id;
