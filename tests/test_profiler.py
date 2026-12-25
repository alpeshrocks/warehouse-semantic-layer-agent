import duckdb
import pytest

from semlayer.profiler import explain_variant, profile

from .conftest import Opened


def test_finds_repeated_loads_and_not_ordinary_repeats(shop: Opened) -> None:
    _, found = shop
    orders = found.table("raw_orders").duplicates
    assert orders is not None
    assert (orders.key, orders.latest_by, orders.extra_rows) == ("order_id", "loaded_at", 207)
    assert orders.also_differs == ["status"]
    assert orders.vanishing_values == {"status": ["pending"]}
    # An order has several lines on purpose; that is not a double load.
    assert found.table("raw_order_items").duplicates is None
    assert found.table("raw_order_items").key == ["order_id", "product_id"]


def test_links_point_from_child_to_parent(shop: Opened) -> None:
    assert {str(link) for link in shop[1].links} == {
        "raw_orders.customer_id -> raw_customers.customer_id",
        "raw_tickets.customer_id -> raw_customers.customer_id",
        "raw_order_items.order_id -> raw_orders.order_id",
        "raw_order_items.product_id -> raw_products.product_id",
    }


def test_admits_that_a_code_needs_outside_knowledge(shop: Opened) -> None:
    by_value = {v.value: v for v in shop[1].variants}
    assert by_value["UK"].means == "United Kingdom"
    assert by_value["DE"].means == ""
    assert "no spelling rule explains it" in by_value["DE"].why


@pytest.mark.parametrize(
    ("value", "others", "means"),
    [
        ("USA", ["United States"], "United States"),
        ("north west", ["North West"], "North West"),
        ("North West", ["north west"], ""),
        ("NW", ["North West", "north west"], "North West"),
        ("DE", ["Germany", "United States"], ""),  # d then e also occur in United States
        ("SA", ["South Africa", "Saudi Arabia"], ""),  # two readings, so no guess
        ("Germany", ["Germanyy"], ""),
    ],
)
def test_variant_rule(value: str, others: list[str], means: str) -> None:
    assert explain_variant(value, dict.fromkeys([value, *others], 1))[0] == means


def test_currencies_rates_and_money(shop: Opened) -> None:
    _, found = shop
    assert found.rates is not None
    assert (found.rates.base, found.rates.grain) == ("USD", "month")
    assert [c.column for c in found.currencies] == ["currency"]
    money = {m.column: m for m in found.money}
    assert money["unit_price_cents"].currency_from == "raw_orders"
    assert money["price_cents"].note.startswith("equals raw_order_items.unit_price_cents on 100%")
    assert money["cost_cents"].note == ""  # nothing in the data says what currency cost is in


def test_the_same_code_reads_an_unrelated_warehouse(practice: Opened) -> None:
    _, found = practice
    invoices = found.table("raw_invoices").duplicates
    assert invoices is not None
    assert invoices.latest_by == "synced_at"
    assert found.rates is not None
    assert found.rates.base == "EUR"
    assert [t.column for t in found.test_rows] == ["internal"]


def test_a_clean_warehouse_gives_no_findings() -> None:
    con = duckdb.connect()
    con.execute("CREATE TABLE raw_rooms (room_id INTEGER, floor VARCHAR)")
    con.execute("INSERT INTO raw_rooms VALUES (1, 'ground'), (2, 'first')")
    found = profile(con)
    assert found.table("raw_rooms").key == ["room_id"]
    assert [found.variants, found.currencies, found.test_rows, found.links] == [[], [], [], []]
    assert found.table("raw_rooms").duplicates is None
