-- Compiled from the proposal. Do not edit.

CREATE SCHEMA staging;

CREATE SCHEMA analytics;

CREATE VIEW staging."raw_accounts_all" AS SELECT t."account_id", t."company", CASE t."region" WHEN 'SE' THEN 'South East' WHEN 'MID' THEN 'Midlands' WHEN 'NW' THEN 'North West' WHEN 'north west' THEN 'North West' ELSE t."region" END AS "region", t."plan", t."internal", coalesce(CAST(t."internal" AS VARCHAR) = 'true', false) AS _drop, false AS _spread FROM main."raw_accounts" t ;

CREATE VIEW staging."raw_services_all" AS SELECT t."service_id", t."title", t."team", t."pay_cents", false AS _drop, false AS _spread FROM main."raw_services" t ;

CREATE VIEW staging."raw_invoices_all" AS SELECT t."invoice_id", t."account_id", t."issued_at", t."state", t."currency", t."synced_at", coalesce(p0._spread, false) AS _drop, coalesce(p0._spread, false) AS _spread FROM (SELECT * FROM main."raw_invoices" QUALIFY row_number() OVER (PARTITION BY "invoice_id" ORDER BY "synced_at" DESC) = 1) t LEFT JOIN staging."raw_accounts_all" p0 ON p0."account_id" = t."account_id";

CREATE VIEW staging."raw_visits_all" AS SELECT t."visit_id", t."account_id", t."arrived_at", t."left_at", t."reason", coalesce(p0._spread, false) AS _drop, coalesce(p0._spread, false) AS _spread FROM main."raw_visits" t LEFT JOIN staging."raw_accounts_all" p0 ON p0."account_id" = t."account_id";

CREATE VIEW staging."raw_invoice_lines_all" AS SELECT t."invoice_id", t."service_id", t."hours", t."rate_cents", coalesce(p0._spread, false) OR coalesce(p1._spread, false) AS _drop, coalesce(p0._spread, false) OR coalesce(p1._spread, false) AS _spread FROM main."raw_invoice_lines" t LEFT JOIN staging."raw_invoices_all" p0 ON p0."invoice_id" = t."invoice_id" LEFT JOIN staging."raw_services_all" p1 ON p1."service_id" = t."service_id";

CREATE VIEW staging."raw_accounts" AS SELECT t.* FROM staging."raw_accounts_all" t  WHERE NOT t._drop;

CREATE VIEW staging."raw_services" AS SELECT t.*, t."pay_cents" / 100.0 AS "pay_eur" FROM staging."raw_services_all" t  WHERE NOT t._drop;

CREATE VIEW staging."raw_invoices" AS SELECT t.* FROM staging."raw_invoices_all" t  WHERE NOT t._drop;

CREATE VIEW staging."raw_visits" AS SELECT t.*, date_diff('hour', t."arrived_at", t."left_at") AS "visit_duration_hours" FROM staging."raw_visits_all" t  WHERE NOT t._drop;

CREATE VIEW staging."raw_invoice_lines" AS SELECT t.*, t."rate_cents" / 100.0 * r0."eur_per_unit" AS "rate_eur" FROM staging."raw_invoice_lines_all" t LEFT JOIN staging."raw_invoices_all" c0 ON c0."invoice_id" = t."invoice_id" LEFT JOIN main."raw_exchange" r0 ON r0."currency" = c0."currency" AND r0."month" = date_trunc('month', c0."issued_at") WHERE NOT t._drop;

CREATE VIEW analytics."accounts" AS SELECT t."account_id" AS "account_id", t."company" AS "company", t."region" AS "region", t."plan" AS "plan" FROM staging."raw_accounts" t ;

CREATE VIEW analytics."services" AS SELECT t."service_id" AS "service_id", t."title" AS "title", t."team" AS "team", t."pay_eur" AS "pay_eur" FROM staging."raw_services" t ;

CREATE VIEW analytics."invoices" AS SELECT t."invoice_id" AS "invoice_id", t."account_id" AS "account_id", t."issued_at" AS "issued_at", CAST(t."issued_at" AS DATE) AS "issued_date", t."state" AS "state", t."currency" AS "currency", d_account."company" AS "company", d_account."region" AS "region", d_account."plan" AS "plan" FROM staging."raw_invoices" t LEFT JOIN staging."raw_accounts" d_account ON d_account."account_id" = t."account_id";

CREATE VIEW analytics."visits" AS SELECT t."visit_id" AS "visit_id", t."account_id" AS "account_id", t."arrived_at" AS "arrived_at", CAST(t."arrived_at" AS DATE) AS "arrived_date", t."left_at" AS "left_at", CAST(t."left_at" AS DATE) AS "left_date", t."reason" AS "reason", t."visit_duration_hours" AS "visit_duration_hours", d_account."company" AS "company", d_account."region" AS "region", d_account."plan" AS "plan" FROM staging."raw_visits" t LEFT JOIN staging."raw_accounts" d_account ON d_account."account_id" = t."account_id";

CREATE VIEW analytics."invoice_lines" AS SELECT t."invoice_id" AS "invoice_id", t."service_id" AS "service_id", t."hours" AS "hours", t."rate_eur" AS "rate_eur", t."hours" * t."rate_eur" AS "invoice_line_total_eur", t."hours" * m_service."pay_eur" AS "service_cost_eur", d_invoice."account_id" AS "account_id", d_invoice."issued_at" AS "issued_at", CAST(d_invoice."issued_at" AS DATE) AS "issued_date", d_invoice."state" AS "state", d_invoice."currency" AS "currency", d_service."title" AS "title", d_service."team" AS "team" FROM staging."raw_invoice_lines" t LEFT JOIN staging."raw_services" m_service ON m_service."service_id" = t."service_id" LEFT JOIN staging."raw_invoices" d_invoice ON d_invoice."invoice_id" = t."invoice_id" LEFT JOIN staging."raw_services" d_service ON d_service."service_id" = t."service_id";

/*
Definitions:
- Average Paid Invoice Line Total EUR means sum(invoice_line_total_eur) divided by the number of rows in analytics.invoice_lines where state = 'paid'.
- Total Service Cost in EUR means sum(service_cost_eur) in analytics.invoice_lines where currency = 'EUR'.
- Average Plumbing Invoice Line Total EUR means sum(invoice_line_total_eur) divided by the number of rows in analytics.invoice_lines where team = 'plumbing'.
- Total Service Cost for Surveys means sum(service_cost_eur) in analytics.invoice_lines where title = 'Survey'.
- invoice_line_total_eur is hours x rate_eur of the invoice_line.
- service_cost_eur is hours x pay_eur of the service.
- Columns ending in _eur are in EUR.
- analytics.accounts has one row per account_id.
- region is Midlands, North West or South East.
- plan is basic or care.
- analytics.invoice_lines has one row per invoice_id and service_id.
- analytics.invoices has one row per invoice_id.
- state is disputed, paid or void.
- currency is CHF, EUR or SEK.
- analytics.services has one row per service_id.
- title is Boiler check, Leak repair, Rewiring or Survey.
- team is electrical, heating, office or plumbing.
- analytics.visits has one row per visit_id.
- reason is complaint, repair or survey.
*/
