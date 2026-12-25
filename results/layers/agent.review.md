# Review: agent layer on the shop warehouse

Proposed by: agent (qwen2.5-coder). 17 rules. Tick a rule to approve it, or rebuild without it using `--reject`.

| Approve | Rule | What it does | Evidence | Effect |
| --- | --- | --- | --- | --- |
| [ ] | R01 | customers: leave out rows where is_test = true | the flag is_test is set | 10 of 400 rows dropped |
| [ ] | R02 | customers: country US means United States | its letters appear in order in United States | 75 rows renamed |
| [ ] | R03 | customers: country USA means United States | its letters appear in order in United States | 64 rows renamed |
| [ ] | R04 | customers: country DE means Germany | looks like a code in a column of full names, and no spelling rule explains it | 43 rows renamed |
| [ ] | R05 | customers: country UK means United Kingdom | its letters appear in order in United Kingdom | 33 rows renamed |
| [ ] | R06 | customers: country JP means Japan | its letters appear in order in Japan | 17 rows renamed |
| [ ] | R07 | orders: keep the row with the latest loaded_at for each order_id | 207 ids were loaded more than once and differ in loaded_at, status; only older rows have status pending | 207 of 3207 rows dropped |
| [ ] | R08 | tickets.ticket_duration_hours is the hours from opened_at to closed_at | 0 rows are negative | 631 rows have a value |
| [ ] | R09 | order_items.unit_price_usd: unit_price_cents is divided by 100 and converted to USD at the month of raw_orders.ordered_at | raw_orders.currency holds more than one currency | 5208 rows |
| [ ] | R10 | products.price_usd: price_cents is divided by 100 and treated as USD already | equals raw_order_items.unit_price_cents on 100% of USD rows | 8 rows |
| [ ] | R11 | products.cost_usd: cost_cents is divided by 100 and treated as USD already | ASSUMPTION: nothing in the data says which currency this is | 8 rows |
| [ ] | R12 | order_items.revenue_per_item_usd is quantity x raw_products.price_cents | chosen from the products of a count and an amount that the tables allow | adds up to 530,339.00 |
| [ ] | R13 | order_items.cost_per_item_usd is quantity x raw_products.cost_cents | chosen from the products of a count and an amount that the tables allow | adds up to 230,234.00 |
| [ ] | R14 | Total Revenue is the sum of revenue_per_item_usd on order_items, counting only status = completed | POLICY: the data cannot confirm this | 456,682.00; without the condition it would be 530,339.00 |
| [ ] | R15 | Average Cost Per Item is the average cost_per_item_usd on order_items, counting only status = completed | POLICY: the data cannot confirm this | 44.50; without the condition it would be 44.21 |
| [ ] | R16 | Gross Profit is the sum of revenue_per_item_usd minus cost_per_item_usd on order_items, counting only status = completed | POLICY: the data cannot confirm this | 258,260.00; without the condition it would be 300,105.00 |
| [ ] | R17 | Refunded Revenue is the sum of revenue_per_item_usd on order_items, counting only status = refunded | POLICY: the data cannot confirm this | 34,325.00; without the condition it would be 530,339.00 |

## Questions the data cannot settle

- orders keeps 79 rows that point at rows left out of customers. Should they go too?
- tickets keeps 19 rows that point at rows left out of customers. Should they go too?
- raw_order_items.unit_price_cents is converted, but no total uses it. Is another price standing in for it?
