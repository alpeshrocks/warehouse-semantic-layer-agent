"""Run one arm of the experiment. Rows are appended as they finish, so a run can be resumed."""

import json
import os
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from semlayer.analyst.agent import Analyst, catalogue
from semlayer.analyst.engine import Engine
from semlayer.analyst.model import Model
from semlayer.evaluate import Score, load, score
from semlayer.handmade import NOTES, build_handmade
from semlayer.layers import open_layer
from semlayer.warehouse import build

ARMS = {
    "raw": "Raw tables",
    "profile": "Built from the profile, no model",
    "agent": "Built by the agent, no definitions",
    "agent-defs": "Built by the agent, with definitions",
    "handmade": "Hand-made views",
}


def prepare(arm: str, layers: Path, data: Path) -> tuple[Path, str, str]:
    """Database file, schema and notes for an arm. Each arm gets its own file."""
    path = data / f"arm-{arm}.duckdb"
    if arm == "raw":
        build(path)
        return path, "main", ""
    if arm == "handmade":
        build_handmade(path)
        return path, "analytics", NOTES
    return path, "analytics", open_layer(layers / f"{arm}.json", path)


def finished(raw: Path) -> list[Score]:
    if not raw.exists():
        return []
    return [Score.model_validate_json(line) for line in raw.read_text().splitlines()]


async def run_arm(
    arm: str,
    model: Model,
    *,
    questions: Path,
    out: Path,
    layers: Path,
    data: Path,
    minutes: float,
    say: Callable[[str], None],
) -> int:
    """Answer the open questions until the time is up. Returns how many are left."""
    path, schema, notes = prepare(arm, layers, data)
    gold_path = data / f"gold-for-{arm}.duckdb"
    build_handmade(gold_path)
    engine, gold = Engine(path), Engine(gold_path)
    analyst = Analyst(engine, model, catalogue(engine, schema, notes))
    raw = out / f"{arm}.jsonl"
    (out / f"{arm}.prompt.txt").write_text(analyst.system + "\n")
    done = {s.id for s in finished(raw)}
    left = [q for q in load(questions) if q.id not in done]
    deadline = time.monotonic() + minutes * 60
    started = datetime.now().isoformat(timespec="seconds")
    load_before, answered = os.getloadavg()[0], 0
    for question in left:
        if time.monotonic() > deadline:
            break
        result = await score(question, analyst, gold.con, 0)
        with raw.open("a") as handle:
            handle.write(result.model_dump_json() + "\n")
        answered += 1
        say(f"{arm} {question.id} {'pass' if result.correct else 'FAIL ' + result.note}")
    run = {
        "arm": arm,
        "model": model.name,
        "started": started,
        "finished": datetime.now().isoformat(timespec="seconds"),
        "answered": answered,
        "left": len(left) - answered,
        "load_before": round(load_before, 1),
        "load_after": round(os.getloadavg()[0], 1),
        "machine": "Apple M3, 16 GB, shared with other jobs",
    }
    with (out / "runs.jsonl").open("a") as handle:
        handle.write(json.dumps(run) + "\n")
    return len(left) - answered
