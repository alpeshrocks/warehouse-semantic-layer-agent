"""The copied analyst and grader behave as they do in data-analyst-agent."""

import json
from pathlib import Path

import httpx
import pytest

from semlayer.analyst.agent import Analyst, catalogue
from semlayer.analyst.engine import Engine, Table
from semlayer.analyst.model import Ollama, Scripted
from semlayer.arms import ARMS, finished, prepare, run_arm
from semlayer.evaluate import OutageError, load, same_result, score
from semlayer.handmade import NOTES

ROOT = Path(__file__).parents[1]
QUESTIONS = ROOT / "evals" / "questions.json"


def analyst(engine: Engine, model: Scripted | Ollama) -> Analyst:
    return Analyst(engine, model, catalogue(engine, "analytics", NOTES))


async def test_every_reference_query_scores_as_correct(engine: Engine) -> None:
    for question in load(QUESTIONS):
        if question.sql is None:
            continue
        reply = {"plan": "", "answerable": True, "sql": question.sql}
        result = await score(question, analyst(engine, Scripted([reply])), engine.con, 0)
        assert result.correct, (question.id, result.attempts)


def test_result_comparison() -> None:
    want = Table(["m", "v"], [[1, 10.0], [2, 20.0]])
    assert same_result(want, Table(["v", "m"], [[20.001, 2], [10.0, 1]]))
    assert same_result(want, Table(["m", "v"], [["2026-01-01", 10.0], ["2026-02-01", 20.0]]))
    assert not same_result(want, Table(["m", "v"], [[1, 10.0], [2, 21.0]]))
    assert not same_result(want, Table(["m", "v"], [[1, 10.0]]))


async def test_a_refused_query_is_repaired_with_the_reason(engine: Engine) -> None:
    good = {"plan": "", "answerable": True, "sql": "SELECT count(*) FROM analytics.customers"}
    model = Scripted([{**good, "sql": "SELECT count(*) FROM customers"}, good])
    result = await analyst(engine, model).query("How many customers?")
    assert result.table is not None
    assert result.table.rows == [[390]]
    assert "table customers is not available" in model.seen[1][-1]["content"]


async def test_an_outage_stops_the_run_and_records_nothing(engine: Engine) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    model = Ollama("m", transport=httpx.MockTransport(refuse))
    with pytest.raises(OutageError):
        await score(load(QUESTIONS)[0], analyst(engine, model), engine.con, 0)


async def test_an_interrupted_arm_continues_where_it_stopped(tmp_path: Path) -> None:
    wrong = {"plan": "", "answerable": True, "sql": "SELECT 1"}
    arguments = {"questions": QUESTIONS, "out": tmp_path, "layers": tmp_path, "data": tmp_path}
    raw = tmp_path / "raw.jsonl"
    left = await run_arm(
        "raw", Scripted([wrong] * 50), **arguments, minutes=5, say=lambda line: None
    )
    assert left == 0
    rows = raw.read_text().splitlines()
    assert len(rows) == 42
    raw.write_text("\n".join(rows[:40]) + "\n")  # as if the run had been stopped
    model = Scripted([wrong] * 2)
    await run_arm("raw", model, **arguments, minutes=5, say=lambda line: None)
    assert len(model.seen) == 2
    assert [s.id for s in finished(raw)] == [q.id for q in load(QUESTIONS)]


def test_each_arm_sees_only_its_own_tables(tmp_path: Path) -> None:
    path, schema, notes = prepare("raw", tmp_path, tmp_path)
    sees = catalogue(Engine(path), schema, notes)
    assert notes == ""
    assert sees.allowed == {
        *("raw_customers", "raw_orders", "raw_order_items"),
        *("raw_products", "raw_fx_rates", "raw_tickets"),
    }


@pytest.mark.parametrize("path", sorted((ROOT / "results" / "arms").glob("*.jsonl")), ids=str)
def test_stored_rows_are_complete(path: Path) -> None:
    if path.name == "runs.jsonl":
        assert all(json.loads(line)["model"] for line in path.read_text().splitlines())
        return
    ids = [s.id for s in finished(path)]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("arm", list(ARMS))
def test_the_code_still_produces_the_prompt_that_was_measured(arm: str, tmp_path: Path) -> None:
    """If the compiler or the notes change, the stored answers no longer describe this code."""
    stored = ROOT / "results" / "arms" / f"{arm}.prompt.txt"
    if not stored.exists():
        pytest.skip("this arm has not been run")
    path, schema, notes = prepare(arm, ROOT / "results" / "layers", tmp_path)
    engine = Engine(path)
    now = Analyst(engine, Scripted([]), catalogue(engine, schema, notes)).system
    assert now + "\n" == stored.read_text()
