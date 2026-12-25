"""Question in, result table out: draft SQL, guard it, run it, repair it.

Copied from data-analyst-agent. The prompt, the repair loop and the limits are unchanged.
What the agent may see comes in as a `Catalogue`, so every arm uses the same code. The
written summary and the chart are left out because they are never scored.
"""

import json
from dataclasses import dataclass, field
from typing import Any, Literal

from semlayer.analyst.engine import Engine, QueryError, Table
from semlayer.analyst.model import BackendDownError, Model, ModelError
from semlayer.warehouse import describe

DRAFT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "plan": {"type": "string", "maxLength": 300},
        "answerable": {"type": "boolean"},
        "sql": {"type": "string"},
    },
    "required": ["plan", "answerable", "sql"],
    "additionalProperties": False,
}
DRAFT = """You are a careful data analyst. Write one DuckDB SELECT query that answers the question.

Tables:
{tables}

{notes}

The data covers 2025-01-01 to 2026-12-31. Use only these tables and columns.
Return only the columns the question asks for. Do not round.
If the tables do not hold the information, set answerable to false and leave sql empty."""

Status = Literal["answered", "declined", "failed"]


@dataclass
class Attempt:
    sql: str
    error: str = ""


@dataclass
class Result:
    status: Status
    text: str
    plan: str = ""
    table: Table | None = None
    attempts: list[Attempt] = field(default_factory=list)
    outage: bool = False


@dataclass(frozen=True)
class Catalogue:
    """Everything the agent is told about the data, and everything it may query."""

    tables: str
    notes: str
    allowed: frozenset[str]


def catalogue(engine: Engine, schema: str, notes: str = "") -> Catalogue:
    names = engine.con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = ?", [schema]
    ).fetchall()
    prefix = "" if schema == "main" else f"{schema}."
    allowed = frozenset(f"{prefix}{name}".lower() for (name,) in names)
    return Catalogue(describe(engine.con, schema), notes, allowed)


class Analyst:
    def __init__(self, engine: Engine, model: Model, sees: Catalogue, *, repairs: int = 2) -> None:
        self.engine, self.model, self.sees, self.repairs = engine, model, sees, repairs
        self.system = DRAFT.format(tables=sees.tables, notes=sees.notes)

    async def query(self, question: str) -> Result:
        """Everything up to a result table, without the written answer."""
        turns = [{"role": "user", "content": question}]
        attempts: list[Attempt] = []
        for _ in range(self.repairs + 1):
            try:
                draft = await self.model.complete(self.system, turns, DRAFT_SCHEMA)
            except ModelError as error:
                down = isinstance(error, BackendDownError)
                return Result("failed", str(error), attempts=attempts, outage=down)
            plan, sql = str(draft.get("plan", "")), str(draft.get("sql", ""))
            if not draft.get("answerable"):
                return Result(
                    "declined", f"The data cannot answer this. {plan}", plan, None, attempts
                )
            try:
                table = self.engine.run(sql, self.sees.allowed)
            except QueryError as error:
                attempts.append(Attempt(sql, str(error)))
                turns += [
                    {"role": "assistant", "content": json.dumps(draft)},
                    {"role": "user", "content": f"That query failed: {error}. Fix it."},
                ]
                continue
            attempts.append(Attempt(sql))
            return Result("answered", "", plan, table, attempts)
        return Result("failed", "I could not write a working query for this.", attempts=attempts)
