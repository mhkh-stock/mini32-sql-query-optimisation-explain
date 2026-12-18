-- Lesson 3: the covering index (index-only scan).
-- Question: "every order line for product 1 (the top seller),
-- with quantity and line total" -- 1,702 of 92,378 lines.
--
-- BEFORE: a plain index on (product_id) finds the 1,702 entries,
-- but quantity / line_total_pkr / order_id are not in the index,
-- so SQLite follows each entry back to the table row: 1,702
-- random table lookups. Plan says USING INDEX (not COVERING).
--
-- FIX: widen the index to (product_id, order_id,
-- order_item_id, quantity, line_total_pkr) -- order_item_id is
-- the ORDER BY tiebreak, so the sort disappears too. Every
-- column the query touches is now in the index, the plan says
-- USING COVERING INDEX, and the table is
-- never opened: lookups 1,702 -> 0. Rows examined do not change
-- (still 1,702 entries) -- the saving is the lookups, and this
-- lesson reports it that way instead of pretending otherwise.
--
-- Syntax note: SQLite has no INCLUDE clause; covering columns are
-- added as extra key columns as here. Postgres / SQL Server spell
-- the same idea CREATE INDEX ... ON order_items (product_id)
-- INCLUDE (order_id, order_item_id, quantity,
-- line_total_pkr). Trade-off: the
-- wider index is bigger and slower to maintain on writes (the
-- guide measures write cost; summary.json records index bytes).
-- PROOF: identical 1,702 rows / hash; lookups 1,702 -> 0.

-- @setup: plain_product_index
CREATE INDEX idx_items_product
    ON order_items (product_id);

-- @query: before
SELECT order_id, quantity, line_total_pkr
FROM order_items
WHERE product_id = 1
ORDER BY order_id, order_item_id;

-- @plan: before
EXPLAIN QUERY PLAN
SELECT order_id, quantity, line_total_pkr
FROM order_items
WHERE product_id = 1
ORDER BY order_id, order_item_id;

-- @fix: covering_product_index
DROP INDEX idx_items_product;
CREATE INDEX idx_items_product_covering
    ON order_items (product_id, order_id, order_item_id,
                    quantity, line_total_pkr);

-- @query: after
SELECT order_id, quantity, line_total_pkr
FROM order_items
WHERE product_id = 1
ORDER BY order_id, order_item_id;

-- @plan: after
EXPLAIN QUERY PLAN
SELECT order_id, quantity, line_total_pkr
FROM order_items
WHERE product_id = 1
ORDER BY order_id, order_item_id;
