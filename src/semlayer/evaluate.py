"""Score the agent by running its SQL and comparing results with a known-good query.

Copied from data-analyst-agent; the grading rules are unchanged. The reference queries run
on a separate database file that holds the hand-made views, never on the one under test.
"""

import json
import math
import random
import time
from collections import defaultdict
from collections.abc import Sequence
from itertools import permutations
from pathlib import Path
from typing import Any

import duckdb
from pydantic import BaseModel

from semlayer.analyst.agent import Analyst
from semlayer.analyst.engine import Table, plain

TOLERANCE = 0.001


class Question(BaseModel):
    id: str
    kind: str
    question: str
    sql: str | None
    also: list[str] = []  # other queries that answer the question equally well


class OutageError(Exception):
    """The model server failed. The run stops, because this is not a wrong answer."""


class Score(BaseModel):
    id: str
    kind: str
    trial: int
    correct: bool
    status: str
    first_try: bool
    attempts: list[dict[str, str]]
    seconds: float
    note: str = ""


def load(path: Path) -> list[Question]:
    return [Question.model_validate(q) for q in json.loads(path.read_text())]


def same_value(want: Any, got: Any, tolerance: float = TOLERANCE) -> bool:
    if isinstance(want, int | float) and isinstance(got, int | float):
        return math.isclose(want, got, rel_tol=tolerance, abs_tol=1e-9)
    if isinstance(want, int) and isinstance(got, str):
        return _calendar_part(got) == want
    if isinstance(want, str) and isinstance(got, str):
        return want.removesuffix("T00:00:00") == got.removesuffix("T00:00:00")
    return bool(want == got)


def _calendar_part(text: str) -> int | None:
    """Month number of a date such as 2026-03-01 or a label such as 2026-03."""
    parts = text.split("T")[0].split(" ")[0].split("-")
    return int(parts[1]) if len(parts) in (2, 3) and all(p.isdigit() for p in parts) else None


def same_result(want: Table, got: Table, tolerance: float = TOLERANCE) -> bool:
    """Equal rows in any order. Extra or reordered columns in the answer are fine."""
    if len(want.rows) != len(got.rows) or len(got.columns) > 8:
        return False
    width = len(want.columns)
    for picked in permutations(range(len(got.columns)), width):
        left = [[row[i] for i in picked] for row in got.rows]
        for row in want.rows:
            hit = next(
                (
                    r
                    for r in left
                    if all(same_value(a, b, tolerance) for a, b in zip(row, r, strict=True))
                ),
                None,
            )
            if hit is None:
                break
            left.remove(hit)
        else:
            return True
    return False


def _reference(gold: duckdb.DuckDBPyConnection, sql: str) -> Table:
    cursor = gold.execute(sql)
    names = [d[0] for d in cursor.description or []]
    return Table(names, [[plain(v) for v in row] for row in cursor.fetchall()])


async def score(
    question: Question,
    analyst: Analyst,
    gold: duckdb.DuckDBPyConnection,
    trial: int,
    tolerance: float = TOLERANCE,
) -> Score:
    started = time.perf_counter()
    result = await analyst.query(question.question)
    if result.outage:
        raise OutageError(result.text)
    seconds = round(time.perf_counter() - started, 2)
    note = ""
    if question.sql is None:
        correct = result.status == "declined"
        note = "" if correct else "did not say that the data is missing"
    elif result.table is None:
        correct = False
        note = "declined" if result.status == "declined" else "no working query"
    else:
        wants = (_reference(gold, sql) for sql in (question.sql, *question.also))
        correct = any(same_result(want, result.table, tolerance) for want in wants)
        note = "" if correct else "wrong result"
    return Score(
        id=question.id,
        kind=question.kind,
        trial=trial,
        correct=correct,
        status=result.status,
        first_try=len(result.attempts) <= 1 and not any(a.error for a in result.attempts),
        attempts=[{"sql": a.sql, "error": a.error} for a in result.attempts],
        seconds=seconds,
        note=note,
    )


def interval(groups: Sequence[Sequence[float]], resamples: int = 2000) -> list[float]:
    """95% bootstrap interval over questions; trials of one question are not independent."""
    rng = random.Random(0)  # noqa: S311 - statistics, not security
    means = sorted(
        sum(map(sum, pick)) / sum(map(len, pick))
        for pick in ([rng.choice(groups) for _ in groups] for _ in range(resamples))
    )
    return [round(means[int(q * resamples)], 4) for q in (0.025, 0.975)]


def summarise(scores: list[Score]) -> dict[str, Any]:
    groups: dict[str, list[float]] = defaultdict(list)
    kinds: dict[str, list[bool]] = defaultdict(list)
    notes: dict[str, int] = defaultdict(int)
    for s in scores:
        groups[s.id].append(float(s.correct))
        kinds[s.kind].append(s.correct)
        if s.note:
            notes[s.note] += 1
    ordered = sorted(s.seconds for s in scores)
    return {
        "questions": len(groups),
        "answers": len(scores),
        "correct": sum(s.correct for s in scores),
        "accuracy": round(sum(s.correct for s in scores) / len(scores), 4),
        "ci95": interval(list(groups.values())),
        "repaired": sum(s.correct and not s.first_try for s in scores),
        "median_seconds": ordered[len(ordered) // 2],
        "by_kind": {k: [sum(v), len(v)] for k, v in kinds.items()},
        "errors": dict(notes),
    }
