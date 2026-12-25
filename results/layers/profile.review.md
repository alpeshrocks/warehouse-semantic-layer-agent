# Review: profile layer on the shop warehouse

Proposed by: fixed rules, no model. 14 rules. Tick a rule to approve it, or rebuild without it using `--reject`.

| Approve | Rule | What it does | Evidence | Effect |
| --- | --- | --- | --- | --- |
| [ ] | R01 | customers: leave out rows where is_test = true, and everything that points at them | the flag is_test is set | 10 of 400 rows dropped, with 134 order_items, 79 orders, 19 tickets |
| [ ] | R02 | customers: country US means United States | its letters appear in order in United States | 75 rows renamed |
| [ ] | R03 | customers: country USA means United States | its letters appear in order in United States | 64 rows renamed |
| [ ] | R04 | customers: country UK means United Kingdom | its letters appear in order in United Kingdom | 33 rows renamed |
| [ ] | R05 | customers: country JP means Japan | its letters appear in order in Japan | 17 rows renamed |
| [ ] | R06 | orders: keep the row with the latest loaded_at for each order_id | 207 ids were loaded more than once and differ in loaded_at, status; only older rows have status pending | 207 of 3207 rows dropped |
| [ ] | R07 | tickets.hours_opened_to_closed is the hours from opened_at to closed_at | 0 rows are negative | 615 rows have a value |
| [ ] | R08 | order_items.unit_price_usd: unit_price_cents is divided by 100 and converted to USD at the month of raw_orders.ordered_at | raw_orders.currency holds more than one currency | 5074 rows |
| [ ] | R09 | products.price_usd: price_cents is divided by 100 and treated as USD already | equals raw_order_items.unit_price_cents on 100% of USD rows | 8 rows |
| [ ] | R10 | products.cost_usd: cost_cents is divided by 100 and treated as USD already | ASSUMPTION: nothing in the data says which currency this is | 8 rows |
| [ ] | R11 | order_items.total_unit_price_usd is quantity x raw_order_items.unit_price_cents | chosen from the products of a count and an amount that the tables allow | adds up to 515,449.23 |
| [ ] | R12 | order_items.total_price_usd is quantity x raw_products.price_cents | chosen from the products of a count and an amount that the tables allow | adds up to 515,884.00 |
| [ ] | R13 | order_items.total_cost_usd is quantity x raw_products.cost_cents | chosen from the products of a count and an amount that the tables allow | adds up to 223,904.00 |
| [ ] | R14 | orders carries the totals of its order_items | each order_items row points at one row of orders | totals on both views agree |

## Questions the data cannot settle

- raw_customers.country still has DE (43 rows): looks like a code in a column of full names, and no spelling rule explains it.
- No measure such as revenue is defined. Which rows count as earned money?
