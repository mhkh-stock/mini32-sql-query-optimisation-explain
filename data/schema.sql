-- Mini #32 schema -- Swat Valley Stores SAMPLE data (fictional store).
--
-- THE AS-FOUND STATE, ON PURPOSE: primary keys only, NO secondary
-- indexes. Every lesson starts from this state (or from an index
-- the lesson itself creates as its "before"), reads the plan with
-- EXPLAIN QUERY PLAN, applies one fix, and proves the result set
-- is unchanged. Foreign-key columns (orders.customer_id,
-- order_items.order_id / product_id, payments.order_id /
-- customer_id) are unindexed here -- that is the most common real
-- cause of the slow queries in this pack.
--
-- payments.customer_id is deliberately NULLABLE: ~1.2% of SAMPLE
-- payment rows are legacy guest-checkout rows with no customer.
-- Lesson 6 is built on what that does to NOT IN.
--
-- Inputs are validated by src/validate.py before loading (governed
-- statuses/channels/methods/cities, positive integer PKR amounts,
-- totals reconciling to order lines, unique SKUs/emails, one
-- payment per order matching the order's customer/status/total,
-- no orphans or conflicting duplicates); the constraints below
-- are a second line of defence. City case is canonical on
-- purpose: Lesson 4's LOWER(city) rewrite is only equivalent
-- under that rule, so I enforce it instead of assuming it.
--
-- demo.db is rebuilt by src/build.py and is NOT uploaded to GitHub.

CREATE TABLE customers (
    customer_id   INTEGER PRIMARY KEY,
    customer_name TEXT NOT NULL,
    city          TEXT NOT NULL CHECK (city IN (
        'Lahore', 'Karachi', 'Islamabad', 'Peshawar', 'Multan',
        'Faisalabad', 'Rawalpindi', 'Quetta', 'Sialkot',
        'Hyderabad')),
    segment       TEXT NOT NULL CHECK (segment IN ('Retail', 'Wholesale')),
    email         TEXT NOT NULL,  -- unique, enforced by validate.py
    signup_date   TEXT NOT NULL
);

CREATE TABLE products (
    product_id     INTEGER PRIMARY KEY,
    sku            TEXT NOT NULL,  -- unique, enforced by validate.py
    product_name   TEXT NOT NULL,
    category       TEXT NOT NULL,
    brand          TEXT NOT NULL,
    unit_price_pkr INTEGER NOT NULL CHECK (unit_price_pkr > 0),
    description    TEXT NOT NULL
);

CREATE TABLE orders (
    order_id         INTEGER PRIMARY KEY,
    customer_id      INTEGER NOT NULL REFERENCES customers(customer_id),
    order_date       TEXT NOT NULL,   -- 'YYYY-MM-DD HH:MM:SS'
    status           TEXT NOT NULL
        CHECK (status IN ('Completed', 'Cancelled', 'Refunded', 'Pending')),
    channel          TEXT NOT NULL
        CHECK (channel IN ('Online', 'App', 'Store', 'Phone')),
    warehouse_city   TEXT NOT NULL CHECK (warehouse_city IN (
        'Lahore', 'Karachi', 'Islamabad', 'Peshawar', 'Multan',
        'Faisalabad', 'Rawalpindi', 'Quetta', 'Sialkot',
        'Hyderabad')),
    subtotal_pkr     INTEGER NOT NULL CHECK (subtotal_pkr > 0),
    discount_pkr     INTEGER NOT NULL CHECK (discount_pkr >= 0),
    shipping_pkr     INTEGER NOT NULL CHECK (shipping_pkr >= 0),
    total_pkr        INTEGER NOT NULL CHECK (total_pkr > 0),
    shipping_address TEXT NOT NULL,
    customer_note    TEXT NOT NULL,
    CHECK (discount_pkr <= subtotal_pkr)
);

CREATE TABLE order_items (
    order_item_id  INTEGER PRIMARY KEY,
    order_id       INTEGER NOT NULL REFERENCES orders(order_id),
    product_id     INTEGER NOT NULL REFERENCES products(product_id),
    quantity       INTEGER NOT NULL CHECK (quantity > 0),
    unit_price_pkr INTEGER NOT NULL CHECK (unit_price_pkr > 0),
    line_total_pkr INTEGER NOT NULL CHECK (line_total_pkr > 0)
);

CREATE TABLE payments (
    payment_id   INTEGER PRIMARY KEY,
    order_id     INTEGER NOT NULL REFERENCES orders(order_id),
    customer_id  INTEGER REFERENCES customers(customer_id),  -- NULL: legacy guest rows
    payment_date TEXT NOT NULL,
    method       TEXT NOT NULL
        CHECK (method IN ('Card', 'Cash', 'Bank', 'Wallet')),
    amount_pkr   INTEGER NOT NULL CHECK (amount_pkr > 0),
    status       TEXT NOT NULL CHECK (status IN ('Paid', 'Refunded'))
);

-- No CREATE INDEX statements belong in this file. Indexes are the
-- lessons' fixes; each one is created inside its lesson file so
-- the before/after pair can be replayed exactly.
