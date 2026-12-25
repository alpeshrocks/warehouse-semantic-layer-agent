-- Compiled from the proposal. Do not edit.

CREATE SCHEMA staging;

CREATE SCHEMA analytics;

CREATE VIEW staging."raw_customers_all" AS SELECT t."customer_id", t."name", CASE t."country" WHEN 'US' THEN 'United States' WHEN 'USA' THEN 'United States' WHEN 'DE' THEN 'Germany' WHEN 'UK' THEN 'United Kingdom' WHEN 'JP' THEN 'Japan' ELSE t."country" END AS "country", t."segment", t."signed_up_on", t."is_test", coalesce(CAST(t."is_test" AS VARCHAR) = 'true', false) AS _drop, false AS _spread FROM main."raw_customers" t ;

CREATE VIEW staging."raw_fx_rates_all" AS SELECT t."currency", t."month", t."usd_per_unit", false AS _drop, false AS _spread FROM main."raw_fx_rates" t ;

CREATE VIEW staging."raw_products_all" AS SELECT t."product_id", t."name", t."category", t."price_cents", t."cost_cents", false AS _drop, false AS _spread FROM main."raw_products" t ;

CREATE VIEW staging."raw_orders_all" AS SELECT t."order_id", t."customer_id", t."ordered_at", t."status", t."currency", t."channel", t."loaded_at", coalesce(p0._spread, false) AS _drop, coalesce(p0._spread, false) AS _spread FROM (SELECT * FROM main."raw_orders" QUALIFY row_number() OVER (PARTITION BY "order_id" ORDER BY "loaded_at" DESC) = 1) t LEFT JOIN staging."raw_customers_all" p0 ON p0."customer_id" = t."customer_id";

CREATE VIEW staging."raw_tickets_all" AS SELECT t."ticket_id", t."customer_id", t."opened_at", t."closed_at", t."topic", coalesce(p0._spread, false) AS _drop, coalesce(p0._spread, false) AS _spread FROM main."raw_tickets" t LEFT JOIN staging."raw_customers_all" p0 ON p0."customer_id" = t."customer_id";

CREATE VIEW staging."raw_order_items_all" AS SELECT t."order_id", t."product_id", t."quantity", t."unit_price_cents", coalesce(p0._spread, false) OR coalesce(p1._spread, false) AS _drop, coalesce(p0._spread, false) OR coalesce(p1._spread, false) AS _spread FROM main."raw_order_items" t LEFT JOIN staging."raw_orders_all" p0 ON p0."order_id" = t."order_id" LEFT JOIN staging."raw_products_all" p1 ON p1."product_id" = t."product_id";

CREATE VIEW staging."raw_customers" AS SELECT t.* FROM staging."raw_customers_all" t  WHERE NOT t._drop;

CREATE VIEW staging."raw_fx_rates" AS SELECT t.* FROM staging."raw_fx_rates_all" t  WHERE NOT t._drop;

CREATE VIEW staging."raw_products" AS SELECT t.*, t."price_cents" / 100.0 AS "price_usd", t."cost_cents" / 100.0 AS "cost_usd" FROM staging."raw_products_all" t  WHERE NOT t._drop;

CREATE VIEW staging."raw_orders" AS SELECT t.* FROM staging."raw_orders_all" t  WHERE NOT t._drop;

CREATE VIEW staging."raw_tickets" AS SELECT t.*, date_diff('hour', t."opened_at", t."closed_at") AS "ticket_duration_hours" FROM staging."raw_tickets_all" t  WHERE NOT t._drop;

CREATE VIEW staging."raw_order_items" AS SELECT t.*, t."unit_price_cents" / 100.0 AS "unit_price_local" FROM staging."raw_order_items_all" t  WHERE NOT t._drop;

CREATE VIEW analytics."customers" AS SELECT t."customer_id" AS "customer_id", t."name" AS "name", t."country" AS "country", t."segment" AS "segment", t."signed_up_on" AS "signed_up_on" FROM staging."raw_customers" t ;

CREATE VIEW analytics."fx_rates" AS SELECT t."currency" AS "currency", t."month" AS "month", t."usd_per_unit" AS "usd_per_unit" FROM staging."raw_fx_rates" t ;

CREATE VIEW analytics."products" AS SELECT t."product_id" AS "product_id", t."name" AS "name", t."category" AS "category", t."price_usd" AS "price_usd", t."cost_usd" AS "cost_usd" FROM staging."raw_products" t ;

CREATE VIEW analytics."orders" AS SELECT t."order_id" AS "order_id", t."customer_id" AS "customer_id", t."ordered_at" AS "ordered_at", CAST(t."ordered_at" AS DATE) AS "ordered_date", t."status" AS "status", t."currency" AS "currency", t."channel" AS "channel", d_customer."name" AS "customer_name", d_customer."country" AS "country", d_customer."segment" AS "segment", d_customer."signed_up_on" AS "signed_up_on" FROM staging."raw_orders" t LEFT JOIN staging."raw_customers" d_customer ON d_customer."customer_id" = t."customer_id";

CREATE VIEW analytics."tickets" AS SELECT t."ticket_id" AS "ticket_id", t."customer_id" AS "customer_id", t."opened_at" AS "opened_at", CAST(t."opened_at" AS DATE) AS "opened_date", t."closed_at" AS "closed_at", CAST(t."closed_at" AS DATE) AS "closed_date", t."topic" AS "topic", t."ticket_duration_hours" AS "ticket_duration_hours", d_customer."name" AS "customer_name", d_customer."country" AS "country", d_customer."segment" AS "segment", d_customer."signed_up_on" AS "signed_up_on" FROM staging."raw_tickets" t LEFT JOIN staging."raw_customers" d_customer ON d_customer."customer_id" = t."customer_id";

CREATE VIEW analytics."order_items" AS SELECT t."order_id" AS "order_id", t."product_id" AS "product_id", t."quantity" AS "quantity", t."unit_price_local" AS "unit_price_local", t."quantity" * m_product."price_usd" AS "revenue_per_item", d_order."customer_id" AS "customer_id", d_order."ordered_at" AS "ordered_at", CAST(d_order."ordered_at" AS DATE) AS "ordered_date", d_order."status" AS "status", d_order."currency" AS "currency", d_order."channel" AS "channel", d_product."name" AS "product_name", d_product."category" AS "category" FROM staging."raw_order_items" t LEFT JOIN staging."raw_products" m_product ON m_product."product_id" = t."product_id" LEFT JOIN staging."raw_orders" d_order ON d_order."order_id" = t."order_id" LEFT JOIN staging."raw_products" d_product ON d_product."product_id" = t."product_id";

/*
Definitions:
- Average Revenue Per Item means sum(revenue_per_item) divided by the number of rows in analytics.order_items where status = 'completed'.
- Total Revenue means sum(revenue_per_item) in analytics.order_items where status = 'completed'.
- Profit means sum(revenue_per_item) in analytics.order_items where status = 'completed'.
- Average Order Value means sum(revenue_per_item) divided by the number of rows in analytics.order_items where status = 'completed'.
- revenue_per_item is quantity x price_usd of the product.
- Columns ending in _usd are in USD.
- analytics.customers has one row per customer_id.
- country is Germany, Japan, United Kingdom or United States.
- segment is business or consumer.
- analytics.fx_rates has one row per currency and month.
- currency is EUR, GBP or USD.
- analytics.order_items has one row per order_id and product_id.
- analytics.orders has one row per order_id.
- status is cancelled, completed or refunded.
- channel is mobile, partner or web.
- analytics.products has one row per product_id.
- name is Camp Stove, City Tote, Headlamp, Merino Tee, Rain Shell, Trail Backpack, Water Filter or Wool Socks.
- category is Bags, Clothing or Gear.
- analytics.tickets has one row per ticket_id.
- topic is billing, delivery, product or returns.
*/
