from pathlib import Path

import pytest

from semlayer.compare import Comparison, compare
from semlayer.heuristics import propose
from semlayer.layers import SavedLayer
from semlayer.proposal import Condition, Metric, Proposal, Synonym

from .conftest import Opened


def measure(proposal: Proposal, folder: Path) -> Comparison:
    saved = SavedLayer(warehouse="shop", model="none", proposal=proposal)
    (folder / "layer.json").write_text(saved.model_dump_json())
    return compare("test", folder / "layer.json", folder)


def test_a_layer_with_every_rule_scores_full_marks(shop: Opened, tmp_path: Path) -> None:
    proposal = propose(shop[1])
    proposal.rules_for("raw_customers").synonyms.append(
        Synonym(column="country", value="DE", means="Germany")
    )
    revenue, cost = "total_unit_price_usd", "total_cost_usd"
    done = Condition(column="status", value="completed")
    proposal.metrics = [
        Metric(name="Sales", table="raw_orders", add=revenue, where=done),
        Metric(name="Profit", table="raw_orders", add=revenue, subtract=cost, where=done),
        Metric(name="Typical order", table="raw_orders", add=revenue, per_row=True, where=done),
    ]
    result = measure(proposal, tmp_path)
    assert result.count("recovered") == len(result.rules) == 18
    assert [c.column for c in result.columns if c.agreement < 1] == ["is_closed"]


def test_missed_and_wrong_are_told_apart(shop: Opened, tmp_path: Path) -> None:
    proposal = propose(shop[1])
    proposal.rules_for("raw_orders").keep_latest = None
    proposal.rules_for("raw_customers").exclusions = []
    proposal.rules_for("raw_customers").synonyms = [
        Synonym(column="country", value="JP", means="Germany")
    ]
    proposal.money[0].currency, proposal.money[0].conversion = "already_base", None
    proposal.metrics = [Metric(name="Revenue", table="raw_orders", add="total_unit_price_usd")]
    verdicts = {r.rule: r.verdict for r in measure(proposal, tmp_path).rules}
    assert verdicts["Each order appears once"] == "missed"
    assert verdicts["Test customers are left out"] == "missed"
    assert verdicts["JP means Japan"] == "wrong"
    assert verdicts["UK means United Kingdom"] == "missed"
    assert verdicts["Revenue counts completed orders only"] == "wrong"
    assert verdicts["Average order value is per completed order"] == "missed"


@pytest.mark.parametrize("arm", ["profile", "agent", "agent-defs"])
def test_saved_layers_still_give_the_reported_comparison(arm: str, tmp_path: Path) -> None:
    import json

    root = Path(__file__).parents[1] / "results"
    saved = root / "layers" / f"{arm}.json"
    if not saved.exists():
        pytest.skip("this layer has not been built")
    reported = {c["arm"]: c for c in json.loads((root / "comparison.json").read_text())}
    assert compare(arm, saved, tmp_path).model_dump() == reported[arm]
