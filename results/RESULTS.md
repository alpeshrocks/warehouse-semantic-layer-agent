# Results

Written by `make report` from the rows in `results/arms`, `results/layers` and `results/comparison.json`.

## Questions answered

| What the analyst was given | Correct | 95% interval | Gap closed | Rules recovered |
| --- | --- | --- | --- | --- |
| Raw tables | 4 of 42 | 2% to 19% |  |  |
| Built from the profile, no model | 21 of 42 | 36% to 64% | 63% (40% to 90%) | 14 of 18 |
| Built by the agent, no definitions | 11 of 42 | 14% to 40% | 26% (7% to 46%) | 10 of 18 |
| Built by the agent, with definitions | 9 of 42 | 10% to 36% | 19% (0% to 39%) | 9 of 18 |
| Hand-made views | 31 of 42 | 60% to 86% |  | all 18, by definition |

## By kind of question

| What the analyst was given | total | breakdown | trend | ranking | multi step | unanswerable |
| --- | --- | --- | --- | --- | --- | --- |
| Raw tables | 0/10 | 0/9 | 0/4 | 3/5 | 0/8 | 1/6 |
| Built from the profile, no model | 6/10 | 3/9 | 2/4 | 4/5 | 4/8 | 2/6 |
| Built by the agent, no definitions | 3/10 | 1/9 | 1/4 | 5/5 | 0/8 | 1/6 |
| Built by the agent, with definitions | 2/10 | 1/9 | 1/4 | 3/5 | 0/8 | 2/6 |
| Hand-made views | 8/10 | 8/9 | 4/4 | 5/5 | 4/8 | 2/6 |

## Arm against arm, question by question

| First | Second | Only first right | Only second right | Exact sign test p |
| --- | --- | --- | --- | --- |
| Raw tables | Built from the profile, no model | 0 | 17 | <0.001 |
| Built from the profile, no model | Built by the agent, no definitions | 14 | 4 | 0.031 |
| Built from the profile, no model | Built by the agent, with definitions | 15 | 3 | 0.008 |
| Built by the agent, no definitions | Built by the agent, with definitions | 3 | 1 | 0.625 |
| Built by the agent, with definitions | Hand-made views | 1 | 23 | <0.001 |
| Built from the profile, no model | Hand-made views | 4 | 14 | 0.031 |

No correction is made for looking at six pairs.

## Two checks on the stored answers

Both were thought of after seeing the results. Neither runs a model.

| What the analyst was given | Correct within 0.1% | Correct within 0.0001% |
| --- | --- | --- |
| Raw tables | 4 | 4 |
| Built from the profile, no model | 21 | 20 |
| Built by the agent, no definitions | 11 | 10 |
| Built by the agent, with definitions | 9 | 9 |
| Hand-made views | 31 | 31 |

| If linked test rows had been dropped too | Correct within 0.1% | Correct within 0.0001% | Rules recovered |
| --- | --- | --- | --- |
| Built by the agent, no definitions | 24 | 20 | 13 of 18 |
| Built by the agent, with definitions | 22 | 18 | 12 of 18 |

## Rules in the built layers, checked against the hand-made views

| Rule in the hand-made views | How it can be known | Built from the profile, no model | Built by the agent, no definitions | Built by the agent, with definitions |
| --- | --- | --- | --- | --- |
| Each order appears once | measured | yes | yes | yes |
| The latest load of an order wins | measured | yes | yes | yes |
| Test customers are left out | convention | yes | yes | yes |
| Test customers are left out of orders | convention | yes | missed | missed |
| Test customers are left out of tickets | convention | yes | missed | missed |
| DE means Germany | outside knowledge | missed | yes | yes |
| JP means Japan | outside knowledge | yes | yes | yes |
| UK means United Kingdom | outside knowledge | yes | yes | yes |
| US means United States | outside knowledge | yes | yes | yes |
| USA means United States | outside knowledge | yes | yes | yes |
| Line revenue in dollars, at the order month's rate | convention | yes | WRONG | WRONG |
| Line cost is in dollars already | policy | yes | yes | missed |
| Order totals of revenue | convention | yes | missed | missed |
| Order totals of cost | policy | yes | missed | missed |
| Hours to close a ticket | measured | yes | yes | yes |
| Revenue counts completed orders only | policy | missed | WRONG | WRONG |
| Profit is revenue minus cost on completed orders | policy | missed | WRONG | missed |
| Average order value is per completed order | policy | missed | missed | WRONG |
| **Recovered** |  | **14 of 18** | **10 of 18** | **9 of 18** |

### What each layer does instead

**Built from the profile, no model**

- DE means Germany: missed. shown as DE.
- Revenue counts completed orders only: missed. not defined; hand-made value 444,605.04.
- Profit is revenue minus cost on completed orders: missed. not defined; hand-made value 251,313.04.
- Average order value is per completed order: missed. not defined; hand-made value 176.99.

**Built by the agent, no definitions**

- Test customers are left out of orders: missed. 79 of 79 test rows still there.
- Test customers are left out of tickets: missed. 19 of 19 test rows still there.
- Line revenue in dollars, at the order month's rate: wrong. revenue_per_item_usd agrees on 61.7% of rows.
- Order totals of revenue: missed. no column comes close.
- Order totals of cost: missed. no column comes close.
- Revenue counts completed orders only: wrong. Total Revenue = 456,682.00, Average Cost Per Item = 44.50, Refunded Revenue = 34,325.00; hand-made value 444,605.04.
- Profit is revenue minus cost on completed orders: wrong. Gross Profit = 258,260.00; hand-made value 251,313.04.
- Average order value is per completed order: missed. not defined; hand-made value 176.99.

**Built by the agent, with definitions**

- Test customers are left out of orders: missed. 79 of 79 test rows still there.
- Test customers are left out of tickets: missed. 19 of 19 test rows still there.
- Line revenue in dollars, at the order month's rate: wrong. revenue_per_item agrees on 61.7% of rows.
- Line cost is in dollars already: missed. no column comes close.
- Order totals of revenue: missed. no column comes close.
- Order totals of cost: missed. no column comes close.
- Revenue counts completed orders only: wrong. Average Revenue Per Item = 102.42, Total Revenue = 456,682.00, Profit = 456,682.00, Average Order Value = 102.42; hand-made value 444,605.04.
- Profit is revenue minus cost on completed orders: missed. not defined; hand-made value 251,313.04.
- Average order value is per completed order: wrong. Average Revenue Per Item = 102.42, Average Order Value = 102.42; hand-made value 176.99.

## Columns of the hand-made views

| Hand-made column | Built from the profile, no model | Built by the agent, no definitions | Built by the agent, with definitions |
| --- | --- | --- | --- |
| customers.name | name (100.0%) | name (100.0%) | name (100.0%) |
| customers.country | country (89.2%) | country (100.0%) | country (100.0%) |
| customers.segment | segment (100.0%) | segment (100.0%) | segment (100.0%) |
| customers.signed_up_on | signed_up_on (100.0%) | signed_up_on (100.0%) | signed_up_on (100.0%) |
| orders.customer_id | customer_id (100.0%) | customer_id (100.0%) | customer_id (100.0%) |
| orders.order_date | ordered_date (100.0%) | ordered_date (100.0%) | ordered_date (100.0%) |
| orders.status | status (100.0%) | status (100.0%) | status (100.0%) |
| orders.channel | channel (100.0%) | channel (100.0%) | channel (100.0%) |
| orders.units | total_quantity (100.0%) | customer_id (0.2%) | customer_id (0.2%) |
| orders.revenue_usd | total_unit_price_usd (100.0%) | customer_id (0.1%) | customer_id (0.1%) |
| orders.cost_usd | total_cost_usd (100.0%) | customer_id (0.3%) | customer_id (0.3%) |
| order_lines.customer_id | customer_id (100.0%) | customer_id (100.0%) | customer_id (100.0%) |
| order_lines.order_date | ordered_date (100.0%) | ordered_date (100.0%) | ordered_date (100.0%) |
| order_lines.status | status (100.0%) | status (100.0%) | status (100.0%) |
| order_lines.channel | channel (100.0%) | channel (100.0%) | channel (100.0%) |
| order_lines.product | product_name (100.0%) | product_name (100.0%) | product_name (100.0%) |
| order_lines.category | category (100.0%) | category (100.0%) | category (100.0%) |
| order_lines.quantity | quantity (100.0%) | quantity (100.0%) | quantity (100.0%) |
| order_lines.revenue_usd | total_unit_price_usd (100.0%) | revenue_per_item_usd (61.7%) | revenue_per_item (61.7%) |
| order_lines.cost_usd | total_cost_usd (100.0%) | cost_per_item_usd (100.0%) | customer_id (0.3%) |
| tickets.customer_id | customer_id (100.0%) | customer_id (100.0%) | customer_id (100.0%) |
| tickets.opened_on | opened_date (100.0%) | opened_date (100.0%) | opened_date (100.0%) |
| tickets.topic | topic (100.0%) | topic (100.0%) | topic (100.0%) |
| tickets.hours_to_close | hours_opened_to_closed (100.0%) | ticket_duration_hours (100.0%) | ticket_duration_hours (100.0%) |
| tickets.is_closed | none (0.0%) | none (0.0%) | none (0.0%) |
| **Exact match on every row** | 23 of 25 | 20 of 25 | 19 of 25 |

## How the layers were built

| Layer | Model calls | Repair rounds | Problems at first | Left at the end |
| --- | --- | --- | --- | --- |
| Built from the profile, no model | 0 | 0 | none | none |
| Built by the agent, no definitions | 6 | 0 | none | none |
| Built by the agent, with definitions | 12 | 3 | NO_RATE | NO_RATE |

## Every miss

- Raw tables, Q01: wrong result
- Raw tables, Q02: wrong result
- Raw tables, Q03: wrong result
- Raw tables, Q04: wrong result
- Raw tables, Q05: wrong result
- Raw tables, Q06: wrong result
- Raw tables, Q07: wrong result
- Raw tables, Q08: wrong result
- Raw tables, Q09: wrong result
- Raw tables, Q10: wrong result
- Raw tables, Q11: wrong result
- Raw tables, Q12: wrong result
- Raw tables, Q13: wrong result
- Raw tables, Q14: wrong result
- Raw tables, Q15: wrong result
- Raw tables, Q16: wrong result
- Raw tables, Q17: wrong result
- Raw tables, Q18: wrong result
- Raw tables, Q19: wrong result
- Raw tables, Q20: wrong result
- Raw tables, Q21: wrong result
- Raw tables, Q22: wrong result
- Raw tables, Q23: wrong result
- Raw tables, Q25: wrong result
- Raw tables, Q26: wrong result
- Raw tables, Q29: wrong result
- Raw tables, Q30: wrong result
- Raw tables, Q31: wrong result
- Raw tables, Q32: no working query
- Raw tables, Q33: wrong result
- Raw tables, Q34: wrong result
- Raw tables, Q35: wrong result
- Raw tables, Q36: wrong result
- Raw tables, Q38: did not say that the data is missing
- Raw tables, Q39: did not say that the data is missing
- Raw tables, Q40: did not say that the data is missing
- Raw tables, Q41: did not say that the data is missing
- Raw tables, Q42: did not say that the data is missing
- Built from the profile, no model, Q01: wrong result
- Built from the profile, no model, Q04: wrong result
- Built from the profile, no model, Q05: wrong result
- Built from the profile, no model, Q09: wrong result
- Built from the profile, no model, Q11: wrong result
- Built from the profile, no model, Q12: wrong result
- Built from the profile, no model, Q13: wrong result
- Built from the profile, no model, Q14: wrong result
- Built from the profile, no model, Q18: wrong result
- Built from the profile, no model, Q19: wrong result
- Built from the profile, no model, Q20: wrong result
- Built from the profile, no model, Q22: wrong result
- Built from the profile, no model, Q26: wrong result
- Built from the profile, no model, Q30: no working query
- Built from the profile, no model, Q31: wrong result
- Built from the profile, no model, Q32: no working query
- Built from the profile, no model, Q36: wrong result
- Built from the profile, no model, Q38: did not say that the data is missing
- Built from the profile, no model, Q39: did not say that the data is missing
- Built from the profile, no model, Q40: did not say that the data is missing
- Built from the profile, no model, Q41: did not say that the data is missing
- Built by the agent, no definitions, Q01: wrong result
- Built by the agent, no definitions, Q02: wrong result
- Built by the agent, no definitions, Q04: wrong result
- Built by the agent, no definitions, Q05: wrong result
- Built by the agent, no definitions, Q06: wrong result
- Built by the agent, no definitions, Q07: wrong result
- Built by the agent, no definitions, Q08: wrong result
- Built by the agent, no definitions, Q11: no working query
- Built by the agent, no definitions, Q12: wrong result
- Built by the agent, no definitions, Q14: wrong result
- Built by the agent, no definitions, Q15: wrong result
- Built by the agent, no definitions, Q16: wrong result
- Built by the agent, no definitions, Q17: wrong result
- Built by the agent, no definitions, Q18: wrong result
- Built by the agent, no definitions, Q19: wrong result
- Built by the agent, no definitions, Q20: wrong result
- Built by the agent, no definitions, Q21: wrong result
- Built by the agent, no definitions, Q22: wrong result
- Built by the agent, no definitions, Q29: wrong result
- Built by the agent, no definitions, Q30: wrong result
- Built by the agent, no definitions, Q31: wrong result
- Built by the agent, no definitions, Q32: no working query
- Built by the agent, no definitions, Q33: wrong result
- Built by the agent, no definitions, Q34: wrong result
- Built by the agent, no definitions, Q35: wrong result
- Built by the agent, no definitions, Q36: wrong result
- Built by the agent, no definitions, Q37: did not say that the data is missing
- Built by the agent, no definitions, Q38: did not say that the data is missing
- Built by the agent, no definitions, Q40: did not say that the data is missing
- Built by the agent, no definitions, Q41: did not say that the data is missing
- Built by the agent, no definitions, Q42: did not say that the data is missing
- Built by the agent, with definitions, Q01: wrong result
- Built by the agent, with definitions, Q02: wrong result
- Built by the agent, with definitions, Q04: wrong result
- Built by the agent, with definitions, Q05: wrong result
- Built by the agent, with definitions, Q06: wrong result
- Built by the agent, with definitions, Q07: wrong result
- Built by the agent, with definitions, Q08: wrong result
- Built by the agent, with definitions, Q09: wrong result
- Built by the agent, with definitions, Q11: wrong result
- Built by the agent, with definitions, Q12: wrong result
- Built by the agent, with definitions, Q14: wrong result
- Built by the agent, with definitions, Q15: wrong result
- Built by the agent, with definitions, Q16: wrong result
- Built by the agent, with definitions, Q17: no working query
- Built by the agent, with definitions, Q18: wrong result
- Built by the agent, with definitions, Q19: wrong result
- Built by the agent, with definitions, Q20: wrong result
- Built by the agent, with definitions, Q21: wrong result
- Built by the agent, with definitions, Q22: wrong result
- Built by the agent, with definitions, Q27: no working query
- Built by the agent, with definitions, Q28: no working query
- Built by the agent, with definitions, Q29: wrong result
- Built by the agent, with definitions, Q30: wrong result
- Built by the agent, with definitions, Q31: wrong result
- Built by the agent, with definitions, Q32: no working query
- Built by the agent, with definitions, Q33: wrong result
- Built by the agent, with definitions, Q34: wrong result
- Built by the agent, with definitions, Q35: wrong result
- Built by the agent, with definitions, Q36: wrong result
- Built by the agent, with definitions, Q38: did not say that the data is missing
- Built by the agent, with definitions, Q40: did not say that the data is missing
- Built by the agent, with definitions, Q41: did not say that the data is missing
- Built by the agent, with definitions, Q42: did not say that the data is missing
- Hand-made views, Q08: no working query
- Hand-made views, Q09: wrong result
- Hand-made views, Q19: no working query
- Hand-made views, Q31: wrong result
- Hand-made views, Q32: no working query
- Hand-made views, Q34: wrong result
- Hand-made views, Q36: no working query
- Hand-made views, Q37: did not say that the data is missing
- Hand-made views, Q38: did not say that the data is missing
- Hand-made views, Q41: did not say that the data is missing
- Hand-made views, Q42: did not say that the data is missing
