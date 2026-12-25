"""The compiler, the checks and the review page, on both warehouses."""

from collections.abc import Callable

import pytest
from pydantic import ValidationError

from semlayer.compiler import Compiler, Layer, install
from semlayer.heuristics import propose
from semlayer.layers import SavedLayer
from semlayer.proposal import Condition, Duration, Exclusion, Metric, Proposal, Synonym
from semlayer.review import loose_ends, open_questions, reject, render, rules
from semlayer.validate import build_checked, check_money, check_rollups, check_rows, number

from .conftest import Opened


@pytest.mark.parametrize("name", ["shop", "practice"])
def test_fixed_rules_pass_every_check(name: str, request: pytest.FixtureRequest) -> None:
    con, found = request.getfixturevalue(name)
    layer, problems = build_checked(con, found, propose(found))
    assert layer is not None
    assert problems == []


def test_the_same_proposal_gives_the_same_sql(shop: Opened) -> None:
    _, found = shop
    first, second = (Compiler(found, propose(found)).compile() for _ in range(2))
    assert first.statements == second.statements


Change = Callable[[Proposal], None]


def no_dedupe(p: Proposal) -> None:
    p.rules_for("raw_orders").keep_latest = None


def not_converted(p: Proposal) -> None:
    p.money[0].currency, p.money[0].conversion = "already_base", None


def not_cents(p: Proposal) -> None:
    p.money[0].in_cents = False


def unlinked_conversion(p: Proposal) -> None:
    p.money[1].currency, p.money[1].conversion = "convert", p.money[0].conversion


def odd_spelling(p: Proposal) -> None:
    p.rules_for("raw_customers").synonyms[0].means = "Freedonia"


def drops_real_business(p: Proposal) -> None:
    where = Condition(column="status", value="completed")
    p.rules_for("raw_orders").exclusions = [Exclusion(where=where, linked_rows_too=True)]


def metric_on_missing_column(p: Proposal) -> None:
    p.metrics = [Metric(name="Revenue", table="raw_orders", add="turnover")]


def metric_without_rows(p: Proposal) -> None:
    where = Condition(column="status", value="lost")
    p.metrics = [Metric(name="R", table="raw_orders", add="total_cost_usd", where=where)]


def name_twice(p: Proposal) -> None:
    p.amounts[1].name = p.amounts[0].name


def name_clash(p: Proposal) -> None:
    p.rules_for("raw_tickets").durations = [
        Duration(name="topic", start="opened_at", end="closed_at")
    ]


@pytest.mark.parametrize(
    ("change", "code", "section"),
    [
        (no_dedupe, "KEY_NOT_UNIQUE", "table:raw_orders"),
        (not_converted, "MIXED_CURRENCIES", "money"),
        (not_cents, "WRONG_UNIT", "money"),
        (unlinked_conversion, "NO_LINK", "money"),
        (odd_spelling, "UNKNOWN_SPELLING", "table:raw_customers"),
        (drops_real_business, "DROPS_MOST_ROWS", "table:raw_orders"),
        (metric_on_missing_column, "UNKNOWN_COLUMN", "metrics"),
        (metric_without_rows, "METRIC_EMPTY", "metrics"),
        (name_twice, "NAME_TAKEN", "amounts"),
        (name_clash, "NAME_TAKEN", "table:raw_tickets"),
    ],
)
def test_each_mistake_is_reported_with_the_part_to_fix(
    shop: Opened, change: Change, code: str, section: str
) -> None:
    con, found = shop
    proposal = propose(found)
    change(proposal)
    _, problems = build_checked(con, found, proposal)
    assert (code, section) in [(p.code, p.section) for p in problems]


def test_a_fault_is_reported_where_it_starts(shop: Opened) -> None:
    con, found = shop
    proposal = propose(found)
    no_dedupe(proposal)
    _, problems = build_checked(con, found, proposal)
    assert {p.section for p in problems} == {"table:raw_orders"}  # not the lines below it


def test_the_checks_do_not_trust_the_compiler(shop: Opened) -> None:
    """Break the installed views behind the compiler's back, as a compiler bug would."""
    con, found = shop
    proposal = propose(found)
    layer, _ = build_checked(con, found, proposal)
    assert layer is not None
    spoiled = [s.replace("/ 100.0 * r0", "/ 90.0 * r0") for s in layer.statements]
    install(con, Layer(spoiled, layer.views, layer.grain))
    assert [p.code for p in check_money(con, found, proposal, layer)] == ["TOTAL_OUT_OF_RANGE"]
    spoiled = [s.replace("WHERE NOT t._drop", "") for s in layer.statements]
    install(con, Layer(spoiled, layer.views, layer.grain))
    assert "ROW_COUNT" in [p.code for p in check_rows(con, found, proposal, layer)]
    spoiled = [
        s.replace('sum(t."quantity" * m_product."cost_usd")', "sum(1)") for s in layer.statements
    ]
    install(con, Layer(spoiled, layer.views, layer.grain))
    assert "TOTALS_DISAGREE" in [p.code for p in check_rollups(con, found, proposal, layer)]


def test_linked_rows_go_only_when_asked(shop: Opened) -> None:
    con, found = shop
    proposal = propose(found)
    kept = proposal.model_copy(deep=True)
    kept.rules_for("raw_customers").exclusions[0].linked_rows_too = False
    orders = []
    for p in (proposal, kept):
        _, problems = build_checked(con, found, p)
        assert problems == []
        orders.append(number(con, "SELECT count(*) FROM analytics.orders"))
    assert orders == [2921, 3000]


def test_text_from_a_model_cannot_become_sql(shop: Opened) -> None:
    con, found = shop
    proposal = propose(found)
    evil = "x' THEN 'y' END; DROP TABLE raw_orders; --"
    proposal.rules_for("raw_customers").synonyms = [
        Synonym(column="country", value="DE", means=evil)
    ]
    install(con, Compiler(found, proposal).compile())
    shown = con.execute("SELECT DISTINCT country FROM analytics.customers").fetchall()
    assert (evil,) in shown
    assert number(con, "SELECT count(*) FROM raw_orders") == 3207
    for name in ("a b", 'a"; DROP', "1st", ""):
        with pytest.raises(ValidationError):
            Duration(name=name, start="opened_at", end="closed_at")


def test_a_rejected_rule_is_gone_after_rebuilding(shop: Opened) -> None:
    con, found = shop
    proposal = propose(found)
    build_checked(con, found, proposal)
    listed = rules(con, found, proposal)
    drop = next(r for r in listed if "is_test" in r.text)
    assert "10 of 400 rows dropped, with 134 order_items, 79 orders, 19 tickets" in drop.effect
    money = next(r for r in listed if "converted to USD" in r.text)
    changed = reject(listed, proposal, [drop.id, money.id])
    assert proposal.rules_for("raw_customers").exclusions  # the original is untouched
    _, problems = build_checked(con, found, changed)
    assert problems == []
    assert number(con, "SELECT count(*) FROM analytics.customers") == 400
    assert "total_unit_price_usd" not in [a.name for a in changed.amounts]


def test_review_page_shows_what_the_data_cannot_settle(shop: Opened) -> None:
    con, found = shop
    proposal = propose(found)
    build_checked(con, found, proposal)
    saved = SavedLayer(warehouse="shop", model="none", proposal=proposal)
    asked = " ".join(open_questions(found, saved))
    assert "still has DE (43 rows)" in asked
    assert "Which rows count as earned money?" in asked
    page = render(con, found, saved, "test")
    assert page.count("| [ ] |") == len(rules(con, found, proposal))
    assert "ASSUMPTION: nothing in the data says which currency this is" in page


def test_review_points_out_rules_that_do_not_fit_together(shop: Opened) -> None:
    """Both of these passed every check in the measured agent builds."""
    con, found = shop
    proposal = propose(found)
    build_checked(con, found, proposal)
    assert loose_ends(con, found, proposal) == []
    proposal.rules_for("raw_customers").exclusions[0].linked_rows_too = False
    proposal.amounts = [a for a in proposal.amounts if a.money_table == "raw_products"]
    _, problems = build_checked(con, found, proposal)
    assert problems == []
    asked = " ".join(loose_ends(con, found, proposal))
    assert "orders keeps 79 rows that point at rows left out of customers" in asked
    assert "tickets keeps 19 rows" in asked
    assert "unit_price_cents is converted, but no total uses it" in asked
