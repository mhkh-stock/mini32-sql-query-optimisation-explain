-- Lesson 8: GROUP BY with an index that delivers sorted groups.
-- Question: "orders and order value by status and channel" --
-- all 36,000 orders into 16 groups. I call the sum
-- order_value_pkr, not revenue: it includes Cancelled and
-- Refunded orders inside their own status groups, so reading
-- any single group as recognised revenue would be wrong.
--
-- BEFORE: SCAN orders + USE TEMP B-TREE FOR GROUP BY. SQLite
-- reads rows in rowid order, so it must sort all 36,000 rows by
-- (status, channel) before it can aggregate group by group.
--
-- FIX: a covering index on (status, channel, total_pkr). The
-- plan becomes SCAN orders USING COVERING INDEX: entries arrive
-- already in (status, channel) order, groups are aggregated in
-- one streaming pass, the temp B-tree is gone, and the wide
-- orders table (address + note text) is never opened.
--
-- HONEST LIMIT: rows examined do NOT fall -- aggregating every
-- order means reading every order, index or not (36,000 either
-- way). What the index saves is the sort and the table lookups.
-- An index cannot make a whole-table aggregate selective; if
-- this dashboard runs constantly, the real fix is a summary
-- table refreshed on a schedule, not another index.
-- PROOF: identical 16 rows / hash; temp B-tree present -> absent;
-- table lookups 36,000 -> 0.

-- @query: before
SELECT status, channel, COUNT(*) AS orders, SUM(total_pkr) AS order_value_pkr
FROM orders
GROUP BY status, channel
ORDER BY status, channel;

-- @plan: before
EXPLAIN QUERY PLAN
SELECT status, channel, COUNT(*) AS orders, SUM(total_pkr) AS order_value_pkr
FROM orders
GROUP BY status, channel
ORDER BY status, channel;

-- @fix: status_channel_covering_index
CREATE INDEX idx_orders_status_channel_total
    ON orders (status, channel, total_pkr);

-- @query: after
SELECT status, channel, COUNT(*) AS orders, SUM(total_pkr) AS order_value_pkr
FROM orders
GROUP BY status, channel
ORDER BY status, channel;

-- @plan: after
EXPLAIN QUERY PLAN
SELECT status, channel, COUNT(*) AS orders, SUM(total_pkr) AS order_value_pkr
FROM orders
GROUP BY status, channel
ORDER BY status, channel;
