-- Lesson 6: NOT IN vs NOT EXISTS -- the NULL trap (correctness
-- first, speed second). Question: "customers who have never
-- paid" -- the true answer on this SAMPLE data is 1,177.
--
-- THE TRAP (buggy_not_in): payments.customer_id is NULL on 398
-- legacy guest-checkout rows. x NOT IN (list containing NULL)
-- is never true: for every customer the comparison against the
-- NULL yields UNKNOWN, so the query returns ZERO rows -- silently,
-- no error. This variant is kept in the pack as the demonstration;
-- it is NOT part of the identical-result proof, because it is
-- simply wrong. Any NOT IN over a nullable column is a bug
-- waiting for its first NULL.
--
-- FIX 1 (fixed_not_in): filter the NULLs out of the subquery.
-- Correct, but SQLite still materialises the whole payment
-- customer list (LIST SUBQUERY: 32,226 non-NULL entries) and
-- probes it for each of the 10,000 customers.
--
-- FIX 2 (after_not_exists): NOT EXISTS asks "is there a payment
-- for THIS customer?" and, with an index on
-- payments(customer_id), answers with one SEARCH per customer,
-- stopping at the first match. No NULL semantics to trip over:
-- a NULL customer_id simply never equals the customer being
-- tested. LEFT JOIN ... IS NULL (extra variant) returns the
-- same rows with the same SEARCH plan shape, but it is NOT the
-- same work: a join cannot stop at the first match, so it
-- walks every one of the 32,226 non-NULL payment entries,
-- where NOT EXISTS visits one entry per customer who has paid
-- (8,823). Examined: fixed NOT IN 42,226 -> NOT EXISTS 18,823
-- (10,000 customers + 8,823 entries); LEFT JOIN 42,226 again,
-- its saving over NOT IN being table fetches (10,000, the
-- payments side is a covering index), not entries examined.
-- NOT EXISTS is both the clearest and the cheapest here.
-- PROOF: fixed_not_in = after_not_exists = extra_left_join
-- (1,177 rows, same hash); buggy_not_in = 0 rows, shown as wrong.

-- @query: buggy_not_in
SELECT customer_id, customer_name, city
FROM customers
WHERE customer_id NOT IN (SELECT customer_id FROM payments)
ORDER BY customer_id;

-- @plan: buggy_not_in
EXPLAIN QUERY PLAN
SELECT customer_id, customer_name, city
FROM customers
WHERE customer_id NOT IN (SELECT customer_id FROM payments)
ORDER BY customer_id;

-- @query: fixed_not_in
SELECT customer_id, customer_name, city
FROM customers
WHERE customer_id NOT IN (
    SELECT customer_id FROM payments WHERE customer_id IS NOT NULL)
ORDER BY customer_id;

-- @plan: fixed_not_in
EXPLAIN QUERY PLAN
SELECT customer_id, customer_name, city
FROM customers
WHERE customer_id NOT IN (
    SELECT customer_id FROM payments WHERE customer_id IS NOT NULL)
ORDER BY customer_id;

-- @fix: payments_customer_index
CREATE INDEX idx_payments_customer ON payments (customer_id);

-- @query: after_not_exists
SELECT c.customer_id, c.customer_name, c.city
FROM customers c
WHERE NOT EXISTS (
    SELECT 1 FROM payments p WHERE p.customer_id = c.customer_id)
ORDER BY c.customer_id;

-- @plan: after_not_exists
EXPLAIN QUERY PLAN
SELECT c.customer_id, c.customer_name, c.city
FROM customers c
WHERE NOT EXISTS (
    SELECT 1 FROM payments p WHERE p.customer_id = c.customer_id)
ORDER BY c.customer_id;

-- @query: extra_left_join
SELECT c.customer_id, c.customer_name, c.city
FROM customers c
LEFT JOIN payments p ON p.customer_id = c.customer_id
WHERE p.payment_id IS NULL
ORDER BY c.customer_id;

-- @plan: extra_left_join
EXPLAIN QUERY PLAN
SELECT c.customer_id, c.customer_name, c.city
FROM customers c
LEFT JOIN payments p ON p.customer_id = c.customer_id
WHERE p.payment_id IS NULL
ORDER BY c.customer_id;
