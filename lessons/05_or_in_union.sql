-- Lesson 5: OR -> IN / UNION, and what actually does the work.
-- Question: "orders needing attention: Refunded or Pending"
-- -- 2,201 of 36,000 orders.
--
-- BEFORE: an OR chain with no index on status SCANs all 36,000.
-- AFTER: the same question as status IN (...) plus an index on
-- status SEARCHes the 2,201 matches (SQLite runs one index seek
-- per IN value).
--
-- The two extra variants keep this lesson honest. (1) The OR
-- chain WITH the index gets the same SEARCH plan as IN -- SQLite
-- rewrites same-column ORs itself, so the rewrite alone is not
-- magic; the index plus a sargable shape is what matters, and IN
-- is simply the clearer way to write it. (2) UNION ALL of two
-- single-status branches is also equivalent and SEARCHes each
-- branch; reach for UNION when the branches filter DIFFERENT
-- columns (each branch can then use its own index, where a plain
-- OR across columns often cannot). UNION ALL is only safe here
-- because a row cannot be both Refunded and Pending -- if
-- branches can overlap, plain UNION must dedupe, which costs a
-- sort/merge step visible in its plan.
-- PROOF: all four variants identical 2,201 rows / hash;
-- examined 36,000 -> 2,201 once the index exists.

-- @query: before_or_no_index
SELECT order_id, customer_id, order_date, status, total_pkr
FROM orders
WHERE status = 'Refunded' OR status = 'Pending'
ORDER BY order_id;

-- @plan: before_or_no_index
EXPLAIN QUERY PLAN
SELECT order_id, customer_id, order_date, status, total_pkr
FROM orders
WHERE status = 'Refunded' OR status = 'Pending'
ORDER BY order_id;

-- @fix: status_index
CREATE INDEX idx_orders_status ON orders (status);

-- @query: after_in
SELECT order_id, customer_id, order_date, status, total_pkr
FROM orders
WHERE status IN ('Refunded', 'Pending')
ORDER BY order_id;

-- @plan: after_in
EXPLAIN QUERY PLAN
SELECT order_id, customer_id, order_date, status, total_pkr
FROM orders
WHERE status IN ('Refunded', 'Pending')
ORDER BY order_id;

-- @query: extra_or_with_index
SELECT order_id, customer_id, order_date, status, total_pkr
FROM orders
WHERE status = 'Refunded' OR status = 'Pending'
ORDER BY order_id;

-- @plan: extra_or_with_index
EXPLAIN QUERY PLAN
SELECT order_id, customer_id, order_date, status, total_pkr
FROM orders
WHERE status = 'Refunded' OR status = 'Pending'
ORDER BY order_id;

-- @query: extra_union_all
SELECT order_id, customer_id, order_date, status, total_pkr
FROM orders
WHERE status = 'Refunded'
UNION ALL
SELECT order_id, customer_id, order_date, status, total_pkr
FROM orders
WHERE status = 'Pending'
ORDER BY order_id;

-- @plan: extra_union_all
EXPLAIN QUERY PLAN
SELECT order_id, customer_id, order_date, status, total_pkr
FROM orders
WHERE status = 'Refunded'
UNION ALL
SELECT order_id, customer_id, order_date, status, total_pkr
FROM orders
WHERE status = 'Pending'
ORDER BY order_id;
