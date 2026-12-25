"""A second messy warehouse, from an unrelated business, used to develop the builder.

Prompts and repair messages were tuned here, so the shop warehouse stayed unseen by them.
It is a field-service firm that reports in euros. It has the same families of mess under
different names, and some the shop does not have.
"""

import random
from datetime import datetime, timedelta
from pathlib import Path

import duckdb

DEFINITIONS = """Definitions and known problems in the data:
- raw_invoices is synced more than once. The row with the latest synced_at is the right one.
- Leave out accounts where internal is true, with their invoices and visits.
- Region codes: NW is North West, SE is South East, MID is Midlands. Use the full names.
- rate_cents is in the invoice's currency. Convert it to euros with raw_exchange for the month \
the invoice was issued. pay_cents is already in euros.
- Billings count paid invoices only. Margin is billings minus pay on paid invoices.
- Average invoice is billings divided by the number of paid invoices."""

TABLES = """
CREATE TABLE raw_accounts (account_id INTEGER, company VARCHAR, region VARCHAR, plan VARCHAR,
    internal BOOLEAN);
CREATE TABLE raw_invoices (invoice_id INTEGER, account_id INTEGER, issued_at TIMESTAMP,
    state VARCHAR, currency VARCHAR, synced_at TIMESTAMP);
CREATE TABLE raw_invoice_lines (invoice_id INTEGER, service_id INTEGER, hours INTEGER,
    rate_cents INTEGER);
CREATE TABLE raw_services (service_id INTEGER, title VARCHAR, team VARCHAR, pay_cents INTEGER);
CREATE TABLE raw_exchange (currency VARCHAR, month DATE, eur_per_unit DOUBLE);
CREATE TABLE raw_visits (visit_id INTEGER, account_id INTEGER, arrived_at TIMESTAMP,
    left_at TIMESTAMP, reason VARCHAR);
"""
REGIONS = {
    "North West": ["North West", "NW", "north west"],
    "South East": ["South East", "SE"],
    "Midlands": ["Midlands", "MID"],
}
RATES = {"EUR": 1.0, "CHF": 1.05, "SEK": 0.09}
SERVICES = [(1, "Boiler check", "heating", 3000), (2, "Rewiring", "electrical", 4200)]
SERVICES += [(3, "Leak repair", "plumbing", 3600), (4, "Survey", "office", 2800)]


def build(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    rng = random.Random(11)  # noqa: S311 - synthetic data, not security
    start = datetime(2026, 1, 1)
    con = duckdb.connect(str(path))
    con.execute(TABLES)
    accounts, money = [], {}
    for aid in range(1, 81):
        region = rng.choice(list(REGIONS))
        money[aid] = rng.choice(list(RATES))
        spelled = rng.choice(REGIONS[region])
        plan = rng.choice(["basic", "care"])
        accounts.append((aid, f"Firm {aid:02d}", spelled, plan, aid % 20 == 0))
    con.executemany("INSERT INTO raw_accounts VALUES (?,?,?,?,?)", accounts)
    con.executemany("INSERT INTO raw_services VALUES (?,?,?,?)", SERVICES)
    invoices, lines, visits = [], [], []
    for iid in range(1, 401):
        aid, when = rng.randrange(1, 81), start + timedelta(minutes=rng.randrange(360 * 1440))
        state = rng.choices(["paid", "void", "disputed"], weights=[80, 12, 8])[0]
        synced = when + timedelta(hours=1)
        if rng.random() < 0.1:
            invoices.append((iid, aid, when, "draft", money[aid], synced))
            synced += timedelta(days=2)
        invoices.append((iid, aid, when, state, money[aid], synced))
        for service in rng.sample(SERVICES, rng.choice([1, 2])):
            rate = round(service[3] * 2.1 / RATES[money[aid]])
            lines.append((iid, service[0], rng.randrange(1, 9), rate))
    con.executemany("INSERT INTO raw_invoices VALUES (?,?,?,?,?,?)", invoices)
    con.executemany("INSERT INTO raw_invoice_lines VALUES (?,?,?,?)", lines)
    rates = [
        (cur, datetime(2026, m, 1), 1.0 if cur == "EUR" else round(r * rng.uniform(0.97, 1.03), 4))
        for m in range(1, 13)
        for cur, r in RATES.items()
    ]
    con.executemany("INSERT INTO raw_exchange VALUES (?,?,?)", rates)
    for vid in range(1, 151):
        arrived = start + timedelta(minutes=rng.randrange(360 * 1440))
        left = arrived + timedelta(hours=rng.randrange(1, 9)) if rng.random() < 0.95 else None
        reason = rng.choice(["repair", "survey", "complaint"])
        visits.append((vid, rng.randrange(1, 81), arrived, left, reason))
    con.executemany("INSERT INTO raw_visits VALUES (?,?,?,?,?)", visits)
    con.close()
