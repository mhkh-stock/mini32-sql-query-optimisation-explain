-- Lesson 4: sargable predicates -- write the filter so an index
-- CAN be used. Three pairs; in each pair the index already exists
-- and only the predicate shape changes. A predicate is sargable
-- when the column stands alone on one side of the comparison;
-- wrapping the column in a function makes the index unusable
-- (the index is sorted by the raw value, not by f(value)).
--
-- Pair A, dates: strftime('%Y-%m', order_date) = '2025-06' forces
-- a SCAN of 36,000 orders even though idx_orders_order_date
-- exists. The half-open range >= '2025-06-01' AND < '2025-07-01'
-- is the same month and SEARCHes 1,427 entries. (The before
-- plan reads SCAN ... USING INDEX: the planner walks the whole
-- date index to avoid a sort -- still all 36,000 entries.) Half-open ranges
-- also stay correct when the column gains a time part -- BETWEEN
-- '2025-06-01' AND '2025-06-30' would drop June 30 daytime rows.
--
-- Pair B, LIKE: '%Kettle%' (contains) cannot seek -- the index is
-- sorted by the start of the name, and a leading % gives it no
-- start. 'Kettle%' (prefix) SEARCHes. HONEST LIMIT: contains and
-- prefix are different questions in general. They return the same
-- 18 products HERE only because SAMPLE product names start with
-- the type word and never repeat it (checked in checks.py); on
-- real data, rewriting contains to prefix changes the answer.
-- For true contains-search use a full-text index (FTS5 in
-- SQLite), not LIKE.
--
-- Pair C, case: LOWER(city) = 'lahore' SCANs 10,000 customers;
-- city = 'Lahore' SEARCHes the 2,179 matches. If case really is
-- unreliable in your data, index the expression or use a
-- COLLATE NOCASE index -- do not wrap the column per query.
-- PROOF: each pair identical rows / hash; examined 36,000->1,427,
-- 600->18, 10,000->2,179.

-- @setup: lesson_indexes
CREATE INDEX idx_orders_order_date ON orders (order_date);
CREATE INDEX idx_products_name ON products (product_name COLLATE NOCASE);
CREATE INDEX idx_customers_city ON customers (city);

-- @query: before_date_function
SELECT order_id, customer_id, order_date, total_pkr
FROM orders
WHERE strftime('%Y-%m', order_date) = '2025-06'
ORDER BY order_date, order_id;

-- @plan: before_date_function
EXPLAIN QUERY PLAN
SELECT order_id, customer_id, order_date, total_pkr
FROM orders
WHERE strftime('%Y-%m', order_date) = '2025-06'
ORDER BY order_date, order_id;

-- @query: after_date_range
SELECT order_id, customer_id, order_date, total_pkr
FROM orders
WHERE order_date >= '2025-06-01'
  AND order_date <  '2025-07-01'
ORDER BY order_date, order_id;

-- @plan: after_date_range
EXPLAIN QUERY PLAN
SELECT order_id, customer_id, order_date, total_pkr
FROM orders
WHERE order_date >= '2025-06-01'
  AND order_date <  '2025-07-01'
ORDER BY order_date, order_id;

-- @query: before_like_contains
SELECT product_id, product_name, category, unit_price_pkr
FROM products
WHERE product_name LIKE '%Kettle%'
ORDER BY product_id;

-- @plan: before_like_contains
EXPLAIN QUERY PLAN
SELECT product_id, product_name, category, unit_price_pkr
FROM products
WHERE product_name LIKE '%Kettle%'
ORDER BY product_id;

-- @query: after_like_prefix
SELECT product_id, product_name, category, unit_price_pkr
FROM products
WHERE product_name LIKE 'Kettle%'
ORDER BY product_id;

-- @plan: after_like_prefix
EXPLAIN QUERY PLAN
SELECT product_id, product_name, category, unit_price_pkr
FROM products
WHERE product_name LIKE 'Kettle%'
ORDER BY product_id;

-- @query: before_lower_city
SELECT customer_id, customer_name, city
FROM customers
WHERE LOWER(city) = 'lahore'
ORDER BY customer_id;

-- @plan: before_lower_city
EXPLAIN QUERY PLAN
SELECT customer_id, customer_name, city
FROM customers
WHERE LOWER(city) = 'lahore'
ORDER BY customer_id;

-- @query: after_city_equality
SELECT customer_id, customer_name, city
FROM customers
WHERE city = 'Lahore'
ORDER BY customer_id;

-- @plan: after_city_equality
EXPLAIN QUERY PLAN
SELECT customer_id, customer_name, city
FROM customers
WHERE city = 'Lahore'
ORDER BY customer_id;
