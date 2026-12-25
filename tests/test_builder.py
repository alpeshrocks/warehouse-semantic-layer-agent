"""The agent loop with a scripted form filler in place of the model."""

from collections.abc import Callable
from typing import Any

import httpx
import pytest

from semlayer.analyst.model import BackendDownError, ModelError, Ollama
from semlayer.builder import Builder
from semlayer.validate import number

from .conftest import Opened

Form = dict[str, Any]


class Filler:
    """Answers each form from a table of replies. `spoil` changes a reply before it is sent."""

    name = "filler"

    def __init__(self, spoil: Callable[[str, int, Form], Form] | None = None) -> None:
        self.spoil, self.asked = spoil or (lambda _s, _n, r: r), dict[str, int]()

    async def complete(
        self, system: str, turns: list[dict[str, str]], schema: dict[str, Any]
    ) -> Form:
        fields = schema["properties"]
        section, reply = self._answer(fields, turns[0]["content"])
        n = self.asked[section] = self.asked.get(section, 0) + 1
        return self.spoil(section, n, reply)

    def _answer(self, fields: Form, prompt: str) -> tuple[str, Form]:
        if "metrics" in fields:
            metric = {"formula": "total revenue_usd", "only_where": "status = completed"}
            return "metrics", {"metrics": [{**metric, "name": "Revenue"}]}
        if "amounts" in fields:
            formula = "raw_order_items.quantity x raw_order_items.unit_price_usd"
            return "amounts", {
                "amounts": [{"formula": formula, "name": "revenue_usd"}],
                "add_up_on": ["raw_orders"],
            }
        if "raw_order_items.unit_price_cents" in fields:
            return "money", {
                "raw_order_items.unit_price_cents": "convert at the rate of raw_orders.ordered_at"
            }
        table = prompt.split("Table ")[1].split(",")[0]
        reply: Form = {name: "leave as it is" for name in fields if " = " in name}
        if table == "raw_customers":
            reply |= {"drop_rows_where": ["is_test = true"], "drop_linked_rows": True}
            reply["country = DE"] = "country = Germany"
        if table == "raw_orders":
            reply["keep_latest_by"] = "loaded_at"
        if "durations" in fields:
            reply["durations"] = [{"between": "opened_at to closed_at", "name": "hours_open"}]
        assert set(reply) == set(fields)
        return table, reply


async def test_builds_a_layer_that_passes_the_checks(shop: Opened) -> None:
    con, found = shop
    built = await Builder(found, Filler()).build(con)
    assert (built.rounds, built.first_problems, built.unresolved) == (0, [], [])
    sql = "SELECT sum(revenue_usd) FROM analytics.orders WHERE status = 'completed'"
    assert number(con, sql) == pytest.approx(444605.04, abs=0.01)
    assert [str(m.where) for m in built.proposal.metrics] == ["status = completed"]


async def test_a_failed_check_goes_back_to_the_step_that_caused_it(shop: Opened) -> None:
    def spoil(section: str, n: int, reply: Form) -> Form:
        if section == "raw_orders" and n == 1:
            return {**reply, "keep_latest_by": "keep all rows"}
        return reply

    con, found = shop
    model = Filler(spoil)
    built = await Builder(found, model).build(con)
    assert "KEY_NOT_UNIQUE" in [p.code for p in built.first_problems]
    assert (built.rounds, built.unresolved) == (1, [])
    assert model.asked["raw_orders"] == 2
    assert model.asked["raw_customers"] == 1
    second = [c for c in built.calls if c.section == "table:raw_orders"][1]
    assert "the same order_id was loaded more than once" in second.turns[-1]["content"].lower()


async def test_repair_is_bounded_and_what_is_left_is_reported(shop: Opened) -> None:
    def spoil(section: str, n: int, reply: Form) -> Form:
        if section == "raw_customers":  # one code mapped to another code that is itself mapped
            return {**reply, "country = DE": "country = USA", "country = USA": "country = Germany"}
        return reply

    con, found = shop
    model = Filler(spoil)
    built = await Builder(found, model, rounds=2).build(con)
    assert built.rounds == 2
    assert model.asked["raw_customers"] == 3
    assert {p.code for p in built.unresolved} == {"UNKNOWN_SPELLING"}
    codes = [s.value for s in built.proposal.rules_for("raw_customers").synonyms]
    assert codes == ["USA"]  # the bad rule is not used
    assert number(con, "SELECT count(*) FROM analytics.orders") == 2921


async def test_a_second_model_answers_after_a_failure(shop: Opened) -> None:
    def spoil(section: str, n: int, reply: Form) -> Form:
        return {**reply, "keep_latest_by": "keep all rows"} if section == "raw_orders" else reply

    con, found = shop
    first, second = Filler(spoil), Filler()
    built = await Builder(found, first, repairer=second).build(con)
    assert built.unresolved == []
    assert second.asked["raw_orders"] == 1
    assert first.asked["raw_orders"] == 1


async def test_a_measure_on_lines_can_still_count_by_the_state_of_the_parent(shop: Opened) -> None:
    def spoil(section: str, n: int, reply: Form) -> Form:
        return {**reply, "add_up_on": []} if section == "amounts" else reply

    con, found = shop
    built = await Builder(found, Filler(spoil)).build(con)
    assert built.unresolved == []
    assert [(m.table, str(m.where)) for m in built.proposal.metrics] == [
        ("raw_order_items", "status = completed")
    ]
    asked = next(c for c in built.calls if c.section == "metrics").turns[0]["content"]
    assert "status is one of completed, cancelled, refunded" in asked  # pending is gone


async def test_only_findings_are_asked_about(shop: Opened) -> None:
    con, found = shop
    model = Filler()
    built = await Builder(found, model).build(con)
    # Products and exchange rates have nothing to decide, so no question is spent on them.
    assert set(model.asked) == {
        *("raw_customers", "raw_orders", "raw_tickets"),
        *("money", "amounts", "metrics"),
    }
    assert {t.table for t in built.proposal.tables} == {t.name for t in found.tables}


async def test_amounts_that_cannot_be_converted_are_never_called_dollars(shop: Opened) -> None:
    def spoil(section: str, n: int, reply: Form) -> Form:
        if section == "money":
            return {"raw_order_items.unit_price_cents": "do not convert"}
        return reply

    con, found = shop
    built = await Builder(found, Filler(spoil), rounds=1).build(con)
    assert [p.code for p in built.unresolved] == ["MIXED_CURRENCIES"]
    assert built.proposal.amounts == []
    assert built.proposal.metrics == []
    columns = [c for (c, *_) in con.execute("DESCRIBE analytics.order_items").fetchall()]
    assert "unit_price_local" in columns
    assert "unit_price_usd" not in columns


async def test_an_unusable_reply_is_a_problem_and_not_a_crash(shop: Opened) -> None:
    class Broken(Filler):
        async def complete(
            self, system: str, turns: list[dict[str, str]], schema: dict[str, Any]
        ) -> Form:
            if "metrics" in schema["properties"]:
                raise ModelError("the reply was cut off before the JSON ended")
            return await super().complete(system, turns, schema)

    con, found = shop
    built = await Builder(found, Broken(), rounds=1).build(con)
    assert [p.code for p in built.unresolved] == ["BAD_REPLY"]
    assert built.proposal.metrics == []


async def test_an_outage_stops_the_build(shop: Opened) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    con, found = shop
    model = Ollama("m", transport=httpx.MockTransport(refuse))
    with pytest.raises(BackendDownError):
        await Builder(found, model).build(con)


async def test_definitions_reach_the_model_only_when_given(shop: Opened) -> None:
    con, found = shop
    without = await Builder(found, Filler()).build(con)
    given = await Builder(found, Filler(), definitions="Refunds never count.").build(con)
    assert all("Refunds never count." in c.system for c in given.calls)
    assert all("There are no written definitions" in c.system for c in without.calls)
