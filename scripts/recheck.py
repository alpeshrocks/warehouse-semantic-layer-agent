"""Two checks on the stored answers. Neither runs a model; both came after seeing the results.

Strict: the grader accepts figures within 0.1 percent. Is any answer right only because of that?

Corrected: what if a reviewer had changed one answer of the agent, so that rows pointing at
dropped test customers go too? That changes rows in the views and not one character of what
the analyst was told, which is checked here. So its SQL can be run again and graded.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

from semlayer.analyst.agent import Analyst, Catalogue, catalogue
from semlayer.analyst.engine import Engine
from semlayer.analyst.model import Scripted
from semlayer.arms import ARMS, finished, prepare
from semlayer.compare import compare
from semlayer.evaluate import TOLERANCE, load, score
from semlayer.handmade import build_handmade
from semlayer.layers import load_layer

ROOT = Path(__file__).resolve().parents[1]
RESULTS, DATA = ROOT / "results", ROOT / ".data" / "recheck"
STRICT = 1e-6


async def regrade(
    arm: str, engine: Engine, sees: Catalogue, gold: Engine, tolerance: float
) -> list[str]:
    """Ids of the questions whose stored SQL gives the right result on `engine`."""
    questions = {q.id: q for q in load(ROOT / "evals" / "questions.json")}
    right = []
    for row in finished(RESULTS / "arms" / f"{arm}.jsonl"):
        correct = row.correct
        if row.status == "answered" and questions[row.id].sql:
            reply = {"plan": "", "answerable": True, "sql": row.attempts[-1]["sql"]}
            analyst = Analyst(engine, Scripted([reply]), sees)
            result = await score(questions[row.id], analyst, gold.con, 0, tolerance)
            correct = result.correct
        if correct:
            right.append(row.id)
    return right


async def main() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    build_handmade(DATA / "gold.duckdb")
    gold = Engine(DATA / "gold.duckdb")
    strict: dict[str, Any] = {}
    for arm in ARMS:
        path, schema, notes = prepare(arm, RESULTS / "layers", DATA)
        engine = Engine(path)
        sees = catalogue(engine, schema, notes)
        usual = await regrade(arm, engine, sees, gold, TOLERANCE)
        stored = [r.id for r in finished(RESULTS / "arms" / f"{arm}.jsonl") if r.correct]
        if usual != stored:
            raise SystemExit(f"{arm}: running the stored SQL again gives a different score")
        exact = await regrade(arm, engine, sees, gold, STRICT)
        near = sorted(set(usual) - set(exact))
        strict[arm] = {"usual": len(usual), "strict": len(exact), "only_near": near}
    corrected = [await correct_one(arm, gold) for arm in ("agent", "agent-defs")]
    found = {"strict_tolerance": STRICT, "strict": strict, "corrected": corrected}
    (RESULTS / "recheck.json").write_text(json.dumps(found, indent=1) + "\n")
    print(json.dumps(found, indent=1))


async def correct_one(arm: str, gold: Engine) -> dict[str, Any]:
    layer = load_layer(RESULTS / "layers" / f"{arm}.json")
    for table in layer.proposal.tables:
        for exclusion in table.exclusions:
            exclusion.linked_rows_too = True
    folder = DATA / "corrected"
    folder.mkdir(exist_ok=True)
    (folder / f"{arm}.json").write_text(layer.model_dump_json())
    path, schema, notes = prepare(arm, folder, folder)
    engine = Engine(path)
    sees = catalogue(engine, schema, notes)
    told = (RESULTS / "arms" / f"{arm}.prompt.txt").read_text()
    if Analyst(engine, Scripted([]), sees).system + "\n" != told:
        raise SystemExit(f"{arm}: the correction changes the prompt, so stored SQL cannot be used")
    rules = compare(arm, folder / f"{arm}.json", folder)
    return {
        "arm": arm,
        "usual": len(await regrade(arm, engine, sees, gold, TOLERANCE)),
        "strict": len(await regrade(arm, engine, sees, gold, STRICT)),
        "rules": rules.count("recovered"),
    }


if __name__ == "__main__":
    asyncio.run(main())
