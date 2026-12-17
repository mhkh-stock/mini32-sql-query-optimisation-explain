# Data — Mini #32 SAMPLE data

**SAMPLE / DEMO data only.** Swat Valley Stores is a fictional
store invented for this pack (a fresh name, not reused from
earlier minis). Every row is synthetic and deterministically
seeded (`src/generate_data.py`, seed 321). Never claimed as real
client work.

Window: Jan 2023 – Dec 2025, with order volume growing from
~300/month to ~1,400/month. The shipped schema has **primary
keys only and no secondary indexes** — the as-found state every
lesson starts from. Indexes exist only inside lesson files.

| File | Rows | What |
|---|---|---|
| `raw/customers_SAMPLE.csv` | 10,000 | Customers: city, segment (Retail/Wholesale), email, signup date. 800 never order |
| `raw/products_SAMPLE.csv` | 600 | Products: SKU, name (type word first), category, brand, unit price PKR, description |
| `raw/orders_SAMPLE.csv` | 36,000 | Orders: timestamp, status (30,977 Completed / 2,822 Cancelled / 1,460 Refunded / 741 Pending), channel, warehouse city, subtotal/discount/shipping/total PKR, shipping address + customer note (the wide columns Lesson 9 prices) |
| `raw/order_items_SAMPLE.csv` | 92,378 | Order lines: order, product, quantity, unit price, line total |
| `raw/payments_SAMPLE.csv` | 32,624 | Payments: order, customer (398 NULL — see traps), date, method, amount = order total, Paid/Refunded |
| `schema.sql` | — | Five tables, constraints, deliberately no secondary indexes |
| `demo.db` | — | Built SQLite DB (as-found state); gitignored, rebuilt by `src/build.py`, not uploaded |

Money is whole PKR. `orders.total_pkr = subtotal - discount +
shipping`, `subtotal` equals the sum of its lines, and
`line_total = quantity * unit_price` — all enforced by
`src/validate.py` before loading, together with governed
statuses/channels/methods, strict ISO dates/timestamps, no
orphan foreign keys, no conflicting duplicates, and signup on or
before each customer's first order. The single allowed blank is
`payments.customer_id`.

Planted traps (each one a teaching point, never hidden):

- **NULL payment customers:** 398 payments (1.2%) have no
  `customer_id` (legacy guest checkout). This is what makes
  `NOT IN` return zero rows in Lesson 6; 1,177 customers have
  truly never paid.
- **Skew:** low customer/product ids are far busier (customer 1:
  38 orders; product 1: 1,702 lines), so selective predicates
  are selective and index seeks have something to prove.
- **Wide orders:** address + note text on every order makes
  `SELECT *` measurably expensive in bytes (Lesson 9).
- **Type-first product names:** `product_name` starts with the
  type word ("Kettle …") and never repeats it, so Lesson 4 can
  prove LIKE prefix = LIKE contains *on this data* while stating
  that they differ in general.
- **Rare vs common statuses:** Refunded (4%) and Pending (2%)
  reward a status index; Completed (86%) often does not — the
  pack indexes for the rare slice and says why.
