"""Run a guarded query on a locked-down connection with a time limit."""

import threading
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from semlayer.analyst.guard import MAX_ROWS, GuardError, check

LOCKED: dict[str, str | bool | int | float | list[str]] = {
    "enable_external_access": "false",
    "memory_limit": "1GB",
    "threads": "2",
    "lock_configuration": "true",
}


@dataclass(frozen=True)
class Table:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool = False


class QueryError(Exception):
    """The database rejected the query; the message is safe to show the model."""


class Engine:
    def __init__(self, path: Path, *, timeout: float = 10.0) -> None:
        self.con = duckdb.connect(str(path), read_only=True, config=LOCKED)
        self.timeout = timeout
        self._lock = threading.Lock()

    def run(self, sql: str, allowed: frozenset[str]) -> Table:
        try:
            safe = check(sql, allowed)
        except GuardError as error:
            raise QueryError(str(error)) from error
        with self._lock:
            timer = threading.Timer(self.timeout, self.con.interrupt)
            timer.start()
            try:
                cursor = self.con.execute(safe)
                columns = [d[0] for d in cursor.description or []]
                rows = cursor.fetchall()
            except duckdb.InterruptException as error:
                raise QueryError(
                    f"the query took longer than {self.timeout:.0f} seconds"
                ) from error
            except duckdb.Error as error:
                raise QueryError(str(error).split("\n\nLINE")[0][:400]) from error
            finally:
                timer.cancel()
        return Table(
            columns, [[plain(v) for v in r] for r in rows[:MAX_ROWS]], len(rows) > MAX_ROWS
        )


def plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    return value
