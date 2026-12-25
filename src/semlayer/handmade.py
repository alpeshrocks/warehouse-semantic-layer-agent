"""The hand-made views and their notes, copied from data-analyst-agent.

This is the target the built layers are measured against. No module on the build
path may import it; `tests/test_leakage.py` checks that.
"""

from pathlib import Path

import duckdb

from semlayer.warehouse import build

VIEWS = """
CREATE SCHEMA analytics;
CREATE VIEW analytics.customers AS
SELECT customer_id, name,
       CASE WHEN country IN ('US', 'USA') THEN 'United States' WHEN country = 'DE' THEN 'Germany'
            WHEN country = 'UK' THEN 'United Kingdom' WHEN country = 'JP' THEN 'Japan'
            ELSE country END AS country,
       segment, signed_up_on
FROM raw_customers WHERE NOT is_test;
CREATE VIEW analytics.order_lines AS
WITH latest AS (
    SELECT * FROM raw_orders
    QUALIFY row_number() OVER (PARTITION BY order_id ORDER BY loaded_at DESC) = 1
)
SELECT o.order_id, o.customer_id, CAST(o.ordered_at AS DATE) AS order_date, o.status, o.channel,
       p.name AS product, p.category, i.quantity,
       i.quantity * i.unit_price_cents / 100.0 * f.usd_per_unit AS revenue_usd,
       i.quantity * p.cost_cents / 100.0 AS cost_usd
FROM latest o
JOIN analytics.customers c USING (customer_id)
JOIN raw_order_items i USING (order_id)
JOIN raw_products p USING (product_id)
JOIN raw_fx_rates f ON f.currency = o.currency AND f.month = date_trunc('month', o.ordered_at);
CREATE VIEW analytics.orders AS
SELECT order_id, any_value(customer_id) AS customer_id, any_value(order_date) AS order_date,
       any_value(status) AS status, any_value(channel) AS channel,
       sum(quantity) AS units, sum(revenue_usd) AS revenue_usd, sum(cost_usd) AS cost_usd
FROM analytics.order_lines GROUP BY order_id;
CREATE VIEW analytics.tickets AS
SELECT t.ticket_id, t.customer_id, CAST(t.opened_at AS DATE) AS opened_on, t.topic,
       date_diff('hour', t.opened_at, t.closed_at) AS hours_to_close,
       t.closed_at IS NOT NULL AS is_closed
FROM raw_tickets t JOIN analytics.customers USING (customer_id);
"""

NOTES = """Definitions:
- Revenue means sum(revenue_usd) where status = 'completed'. It is in US dollars.
- Profit means sum(revenue_usd - cost_usd) where status = 'completed'.
- Average order value is revenue divided by the number of completed orders.
- status is completed, cancelled or refunded. channel is web, mobile or partner.
- segment is consumer or business. category is Bags, Clothing or Gear.
- country is a full name such as United States.
- Use analytics.orders for order totals, analytics.order_lines only for products or categories."""


def build_handmade(path: Path) -> None:
    """The same raw data plus the hand-made `analytics` schema."""
    build(path)
    con = duckdb.connect(str(path))
    con.execute(VIEWS)
    con.close()
