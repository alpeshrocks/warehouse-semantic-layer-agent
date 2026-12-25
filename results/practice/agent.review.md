# Review: agent layer on the practice warehouse

Proposed by: agent (qwen2.5-coder). 15 rules. Tick a rule to approve it, or rebuild without it using `--reject`.

| Approve | Rule | What it does | Evidence | Effect |
| --- | --- | --- | --- | --- |
| [ ] | R01 | accounts: leave out rows where internal = true | the flag internal is set | 4 of 80 rows dropped |
| [ ] | R02 | accounts: region SE means South East | its letters appear in order in South East | 11 rows renamed |
| [ ] | R03 | accounts: region MID means Midlands | its letters appear in order in Midlands | 10 rows renamed |
| [ ] | R04 | accounts: region NW means North West | its letters appear in order in North West | 10 rows renamed |
| [ ] | R05 | accounts: region north west means North West | same letters, different case or punctuation | 6 rows renamed |
| [ ] | R06 | invoices: keep the row with the latest synced_at for each invoice_id | 40 ids were loaded more than once and differ in synced_at, state; only older rows have state draft | 40 of 440 rows dropped |
| [ ] | R07 | visits.visit_duration_hours is the hours from arrived_at to left_at | 0 rows are negative | 144 rows have a value |
| [ ] | R08 | invoice_lines.rate_eur: rate_cents is divided by 100 and converted to EUR at the month of raw_invoices.issued_at | raw_invoices.currency holds more than one currency | 593 rows |
| [ ] | R09 | services.pay_eur: pay_cents is divided by 100 and treated as EUR already | ASSUMPTION: nothing in the data says which currency this is | 4 rows |
| [ ] | R10 | invoice_lines.invoice_line_total_eur is hours x raw_invoice_lines.rate_cents | chosen from the products of a count and an amount that the tables allow | adds up to 190,233.37 |
| [ ] | R11 | invoice_lines.service_cost_eur is hours x raw_services.pay_cents | chosen from the products of a count and an amount that the tables allow | adds up to 90,496.00 |
| [ ] | R12 | Average Paid Invoice Line Total EUR is the average invoice_line_total_eur on invoice_lines, counting only state = paid | POLICY: the data cannot confirm this | 321.82; without the condition it would be 320.80 |
| [ ] | R13 | Total Service Cost in EUR is the sum of service_cost_eur on invoice_lines, counting only currency = EUR | POLICY: the data cannot confirm this | 35,450.00; without the condition it would be 90,496.00 |
| [ ] | R14 | Average Plumbing Invoice Line Total EUR is the average invoice_line_total_eur on invoice_lines, counting only team = plumbing | POLICY: the data cannot confirm this | 345.29; without the condition it would be 320.80 |
| [ ] | R15 | Total Service Cost for Surveys is the sum of service_cost_eur on invoice_lines, counting only title = Survey | POLICY: the data cannot confirm this | 19,348.00; without the condition it would be 90,496.00 |

## Questions the data cannot settle

- invoices keeps 27 rows that point at rows left out of accounts. Should they go too?
- visits keeps 7 rows that point at rows left out of accounts. Should they go too?
