"""Save a built layer as data and load it again. The SQL is always compiled afresh."""

from collections.abc import Callable
from pathlib import Path

import duckdb
from pydantic import BaseModel

from semlayer import practice, warehouse
from semlayer.compiler import Compiler, install, write_notes
from semlayer.profile import Profile
from semlayer.profiler import profile
from semlayer.proposal import Proposal
from semlayer.validate import Problem

WAREHOUSES: dict[str, Callable[[Path], None]] = {
    "shop": warehouse.build,
    "practice": practice.build,
}


class SavedLayer(BaseModel):
    warehouse: str
    model: str
    proposal: Proposal
    model_calls: int = 0
    repair_rounds: int = 0
    first_problems: list[Problem] = []
    unresolved: list[Problem] = []


def raw_warehouse(name: str, path: Path) -> tuple[duckdb.DuckDBPyConnection, Profile]:
    """A new file with the raw tables and nothing else, and its profile."""
    WAREHOUSES[name](path)
    con = duckdb.connect(str(path))
    return con, profile(con)


def load_layer(saved: Path) -> SavedLayer:
    return SavedLayer.model_validate_json(saved.read_text())


def open_layer(saved: Path, database: Path) -> str:
    """Build the views of a saved layer into `database`. Returns the notes for the analyst."""
    layer = load_layer(saved)
    con, found = raw_warehouse(layer.warehouse, database)
    try:
        compiled = Compiler(found, layer.proposal).compile()
        install(con, compiled)
        return write_notes(con, found, layer.proposal, compiled)
    finally:
        con.close()
