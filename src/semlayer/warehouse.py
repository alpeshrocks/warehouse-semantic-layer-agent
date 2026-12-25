"""A synthetic online shop's warehouse, with the kind of mess real ones have.

Raw tables contain duplicate loads, test accounts, cancelled orders, several
currencies and inconsistent country names. Copied from data-analyst-agent with the
same seed, so the data is identical. The hand-made views live in `handmade.py`: the
file this module writes holds raw tables only, and that is all the builder may open.
"""

import random
from datetime import datetime, timedelta
from pathlib import Path

import duckdb

START = datetime(2025, 1, 1)
DAYS = 730
COUNTRIES = {
    "United States": ["United States", "US", "USA"],
    "Germany": ["Germany", "DE"],
    "United Kingdom": ["United Kingdom", "UK"],
    "Japan": ["Japan", "JP"],
}
CURRENCY = {"United States": "USD", "Germany": "EUR", "United Kingdom": "GBP", "Japan": "USD"}
RATES = {"USD": 1.0, "EUR": 1.08, "GBP": 1.27}
PRODUCTS = [
    (1, "Trail Backpack", "Bags", 8900, 4100),
    (2, "City Tote", "Bags", 4900, 1900),
    (3, "Rain Shell", "Clothing", 12900, 6100),
    (4, "Merino Tee", "Clothing", 5900, 2300),
    (5, "Wool Socks", "Clothing", 1900, 600),
    (6, "Camp Stove", "Gear", 7900, 3900),
    (7, "Headlamp", "Gear", 3900, 1500),
    (8, "Water Filter", "Gear", 4500, 1700),
]

RAW = """
CREATE TABLE raw_customers (customer_id INTEGER, name VARCHAR, country VARCHAR,
    segment VARCHAR, signed_up_on DATE, is_test BOOLEAN);
CREATE TABLE raw_orders (order_id INTEGER, customer_id INTEGER, ordered_at TIMESTAMP,
    status VARCHAR, currency VARCHAR, channel VARCHAR, loaded_at TIMESTAMP);
CREATE TABLE raw_order_items (order_id INTEGER, product_id INTEGER, quantity INTEGER,
    unit_price_cents INTEGER);
CREATE TABLE raw_products (product_id INTEGER, name VARCHAR, category VARCHAR,
    price_cents INTEGER, cost_cents INTEGER);
CREATE TABLE raw_fx_rates (currency VARCHAR, month DATE, usd_per_unit DOUBLE);
CREATE TABLE raw_tickets (ticket_id INTEGER, customer_id INTEGER, opened_at TIMESTAMP,
    closed_at TIMESTAMP, topic VARCHAR);
"""


def build(path: Path) -> None:
    """Create the warehouse file. The same seed always gives the same data."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    rng = random.Random(7)  # noqa: S311 - synthetic data, not security
    con = duckdb.connect(str(path))
    con.execute(RAW)
    customers, home = [], {}
    for cid in range(1, 401):
        country = rng.choices(list(COUNTRIES), weights=[50, 22, 18, 10])[0]
        home[cid] = country
        signed_up = START + timedelta(days=rng.randrange(-200, DAYS - 60))
        segment = rng.choices(["consumer", "business"], weights=[75, 25])[0]
        spelled = rng.choice(COUNTRIES[country])
        customers.append((cid, f"Customer {cid:03d}", spelled, segment, signed_up, cid % 40 == 0))
    con.executemany("INSERT INTO raw_customers VALUES (?,?,?,?,?,?)", customers)
    con.executemany("INSERT INTO raw_products VALUES (?,?,?,?,?)", PRODUCTS)
    orders, items = [], []
    for oid in range(1, 3001):
        cid = rng.randrange(1, 401)
        when = START + timedelta(days=int(DAYS * rng.random() ** 0.8), minutes=rng.randrange(1440))
        status = rng.choices(["completed", "cancelled", "refunded"], weights=[86, 8, 6])[0]
        channel = rng.choices(["web", "mobile", "partner"], weights=[50, 38, 12])[0]
        currency = CURRENCY[home[cid]]
        loaded = when + timedelta(hours=2)
        if rng.random() < 0.07:
            # An early load, recorded before the final status was known.
            orders.append((oid, cid, when, "pending", currency, channel, loaded))
            loaded += timedelta(days=1)
        orders.append((oid, cid, when, status, currency, channel, loaded))
        for product in rng.sample(PRODUCTS, rng.choice([1, 1, 2, 3])):
            price = round(product[3] / RATES[currency])
            items.append((oid, product[0], rng.choice([1, 1, 1, 2, 3]), price))
    con.executemany("INSERT INTO raw_orders VALUES (?,?,?,?,?,?,?)", orders)
    con.executemany("INSERT INTO raw_order_items VALUES (?,?,?,?)", items)
    rates = []
    for month in range(24):
        first = datetime(2025 + month // 12, month % 12 + 1, 1)
        for currency, rate in RATES.items():
            drift = 1.0 if currency == "USD" else 1 + rng.uniform(-0.04, 0.04)
            rates.append((currency, first, round(rate * drift, 4)))
    con.executemany("INSERT INTO raw_fx_rates VALUES (?,?,?)", rates)
    tickets = []
    for tid in range(1, 701):
        opened = START + timedelta(minutes=rng.randrange(DAYS * 1440))
        closed = opened + timedelta(hours=rng.randrange(1, 120)) if rng.random() < 0.9 else None
        topic = rng.choices(["delivery", "returns", "billing", "product"], weights=[4, 3, 2, 2])[0]
        tickets.append((tid, rng.randrange(1, 401), opened, closed, topic))
    con.executemany("INSERT INTO raw_tickets VALUES (?,?,?,?,?)", tickets)
    con.close()


COLUMNS = """SELECT table_name, column_name, data_type FROM information_schema.columns
WHERE table_schema = ? ORDER BY table_name, ordinal_position"""


def describe(con: duckdb.DuckDBPyConnection, schema: str) -> str:
    tables: dict[str, list[str]] = {}
    for table, column, kind in con.execute(COLUMNS, [schema]).fetchall():
        tables.setdefault(table, []).append(f"{column} {kind}")
    prefix = "" if schema == "main" else f"{schema}."
    return "\n".join(f"{prefix}{name}({', '.join(cols)})" for name, cols in tables.items())
