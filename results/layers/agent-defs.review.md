# Review: agent-defs layer on the shop warehouse

Proposed by: agent with definitions (qwen2.5-coder). 16 rules. Tick a rule to approve it, or rebuild without it using `--reject`.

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
| [ ] | R09 | order_items.unit_price_local: unit_price_cents is divided by 100 and left in its own currency | no working conversion was found | 5208 rows |
| [ ] | R10 | products.price_usd: price_cents is divided by 100 and treated as USD already | equals raw_order_items.unit_price_cents on 100% of USD rows | 8 rows |
| [ ] | R11 | products.cost_usd: cost_cents is divided by 100 and treated as USD already | ASSUMPTION: nothing in the data says which currency this is | 8 rows |
| [ ] | R12 | order_items.revenue_per_item is quantity x raw_products.price_cents | chosen from the products of a count and an amount that the tables allow | adds up to 530,339.00 |
| [ ] | R13 | Average Revenue Per Item is the average revenue_per_item on order_items, counting only status = completed | POLICY: the data cannot confirm this | 102.42; without the condition it would be 101.83 |
| [ ] | R14 | Total Revenue is the sum of revenue_per_item on order_items, counting only status = completed | POLICY: the data cannot confirm this | 456,682.00; without the condition it would be 530,339.00 |
| [ ] | R15 | Profit is the sum of revenue_per_item on order_items, counting only status = completed | POLICY: the data cannot confirm this | 456,682.00; without the condition it would be 530,339.00 |
| [ ] | R16 | Average Order Value is the average revenue_per_item on order_items, counting only status = completed | POLICY: the data cannot confirm this | 102.42; without the condition it would be 101.83 |

## Questions the data cannot settle

- Not solved after 3 repairs: NO_RATE: 1 rows of unit_price_usd found no exchange rate at loaded_at
- orders keeps 79 rows that point at rows left out of customers. Should they go too?
- tickets keeps 19 rows that point at rows left out of customers. Should they go too?
