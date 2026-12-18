-- Lesson 7: join order and the foreign-key index.
-- Question: "customer 2's full order lines with product names"
-- -- 29 orders, 76 lines, out of 92,378 lines.
--
-- BEFORE: no index on orders.customer_id and none on
-- order_items.order_id. The planner's least-bad choice is to
-- SCAN all 92,378 order lines and probe orders by primary key,
-- keeping only customer 2's. The join is driven from the big
-- table because there is no way to start from the small side.
--
-- HALF-FIX (the trap): index only orders(customer_id) and run
-- ANALYZE so the planner knows customer 2 is selective. Now it
-- starts from the 29 orders -- but with no index on
-- order_items.order_id it must SCAN all 92,378 lines once PER
-- ORDER to find that order's lines (29 full scans, ~2.68M rows
-- examined). A half-fix can be far slower than no fix; the plan
-- shows it: SEARCH o ... then SCAN i inside the loop. (Without
-- ANALYZE the planner does not even trust the customer index
-- here and keeps the single items scan -- planner statistics
-- are part of the system, not decoration.)
--
-- FIX: index the foreign key, order_items(order_id), as well.
-- Now the plan is SEARCH o (customer), SEARCH i (order_id) per
-- order, SEARCH p by primary key: work proportional to the
-- answer, not the table sizes. Rule: every foreign-key
-- column that you join or filter by gets an index; then check
-- the plan drives from the selective side.
-- PROOF: identical 76 rows / hash in all three variants;
-- examined (index entries + scanned rows, both indexes counted)
-- 92,378 -> 29 + 29 x 92,378 = 2,678,991 (half-fix) -> 29 + 76
-- = 105. Table fetches after: 181 (29 orders + 76 lines + 76
-- product probes).

-- @query: before
SELECT o.order_id, o.order_date, p.product_name,
       i.quantity, i.line_total_pkr
FROM orders o
JOIN order_items i ON i.order_id = o.order_id
JOIN products p ON p.product_id = i.product_id
WHERE o.customer_id = 2
ORDER BY o.order_id, i.order_item_id;

-- @plan: before
EXPLAIN QUERY PLAN
SELECT o.order_id, o.order_date, p.product_name,
       i.quantity, i.line_total_pkr
FROM orders o
JOIN order_items i ON i.order_id = o.order_id
JOIN products p ON p.product_id = i.product_id
WHERE o.customer_id = 2
ORDER BY o.order_id, i.order_item_id;

-- @fix: orders_customer_index_only
CREATE INDEX idx_orders_customer ON orders (customer_id);
ANALYZE;

-- @query: half_fix
SELECT o.order_id, o.order_date, p.product_name,
       i.quantity, i.line_total_pkr
FROM orders o
JOIN order_items i ON i.order_id = o.order_id
JOIN products p ON p.product_id = i.product_id
WHERE o.customer_id = 2
ORDER BY o.order_id, i.order_item_id;

-- @plan: half_fix
EXPLAIN QUERY PLAN
SELECT o.order_id, o.order_date, p.product_name,
       i.quantity, i.line_total_pkr
FROM orders o
JOIN order_items i ON i.order_id = o.order_id
JOIN products p ON p.product_id = i.product_id
WHERE o.customer_id = 2
ORDER BY o.order_id, i.order_item_id;

-- @fix: items_order_fk_index
CREATE INDEX idx_items_order ON order_items (order_id);

-- @query: after
SELECT o.order_id, o.order_date, p.product_name,
       i.quantity, i.line_total_pkr
FROM orders o
JOIN order_items i ON i.order_id = o.order_id
JOIN products p ON p.product_id = i.product_id
WHERE o.customer_id = 2
ORDER BY o.order_id, i.order_item_id;

-- @plan: after
EXPLAIN QUERY PLAN
SELECT o.order_id, o.order_date, p.product_name,
       i.quantity, i.line_total_pkr
FROM orders o
JOIN order_items i ON i.order_id = o.order_id
JOIN products p ON p.product_id = i.product_id
WHERE o.customer_id = 2
ORDER BY o.order_id, i.order_item_id;
