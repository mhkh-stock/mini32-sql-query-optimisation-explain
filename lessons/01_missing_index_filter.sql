-- Lesson 1: the missing index on a filter column.
-- Question: "show customer 1's order history, oldest first"
-- (customer 1 is the busiest SAMPLE customer: 38 of 36,000 orders).
--
-- BEFORE: orders has no index on customer_id (the as-found schema
-- has primary keys only), so SQLite must SCAN all 36,000 orders to
-- find the 38, then sort them (USE TEMP B-TREE FOR ORDER BY).
-- Read the plan top to bottom: SCAN = read every row; the temp
-- B-tree = an extra sort pass over the matches.
--
-- FIX: one composite index (customer_id, order_date). The equality
-- column first, then the ORDER BY column, so the index both finds
-- the rows (SEARCH ... customer_id=?) and returns them already in
-- date order -- the temp B-tree disappears too.
--
-- PROOF (build.py / checks.py): before and after return the same
-- 38 rows with the same SHA-256 over the ordered result; rows
-- examined fall from 36,000 (full scan) to 38 (index entries).
-- Foreign-key columns are the classic missing index: SQLite does
-- NOT create them for you, and neither does Postgres.

-- @query: before
SELECT order_id, order_date, status, total_pkr
FROM orders
WHERE customer_id = 1
ORDER BY order_date, order_id;

-- @plan: before
EXPLAIN QUERY PLAN
SELECT order_id, order_date, status, total_pkr
FROM orders
WHERE customer_id = 1
ORDER BY order_date, order_id;

-- @fix: index_customer_date
CREATE INDEX idx_orders_customer_date
    ON orders (customer_id, order_date);

-- @query: after
SELECT order_id, order_date, status, total_pkr
FROM orders
WHERE customer_id = 1
ORDER BY order_date, order_id;

-- @plan: after
EXPLAIN QUERY PLAN
SELECT order_id, order_date, status, total_pkr
FROM orders
WHERE customer_id = 1
ORDER BY order_date, order_id;
