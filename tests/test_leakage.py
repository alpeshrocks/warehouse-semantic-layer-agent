"""The builder must never see the questions, their answers or the hand-made views.

Four separate checks: what its code can import, what its database holds, which files a
build opens, and what the recorded prompts of the measured runs contain.
"""

import ast
import json
import sys
from pathlib import Path
from typing import Any

import duckdb
import pytest

import semlayer
from semlayer.builder import Builder
from semlayer.definitions import WRITTEN
from semlayer.handmade import NOTES, VIEWS
from semlayer.leakage import leaks

from .conftest import Opened
from .test_builder import Filler

PACKAGE = Path(semlayer.__file__).parent
ROOT = PACKAGE.parents[1]
BUILD_PATH = ["builder", "heuristics", "layers", "definitions"]
SECRET_MODULES = {"handmade", "evaluate", "arms", "compare", "leakage", "cli"}
QUESTIONS = json.loads((ROOT / "evals" / "questions.json").read_text())
SECRETS = [
    *(q["question"] for q in QUESTIONS),
    *(q["sql"] for q in QUESTIONS if q["sql"]),
    VIEWS,
    NOTES,
]
CALLS = sorted((ROOT / "results" / "layers").glob("*.calls.jsonl"))


def imported(module: str) -> set[str]:
    """Every module of this package that `module` loads, directly or not."""
    seen: set[str] = set()
    todo = [module]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        path = PACKAGE / (name.replace(".", "/") + ".py")
        path = path if path.exists() else PACKAGE / name.replace(".", "/") / "__init__.py"
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.module == "semlayer":
                todo += [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("semlayer."):
                todo.append((node.module or "").removeprefix("semlayer."))
            elif isinstance(node, ast.Import):
                assert not any(a.name.startswith("semlayer") for a in node.names)
    return seen


def test_the_build_path_cannot_import_the_target_or_the_questions() -> None:
    for module in BUILD_PATH:
        assert not imported(module) & SECRET_MODULES, module
    assert "handmade" in imported("arms")  # the walk does find it where it is used


def test_the_build_path_does_not_mention_the_question_file() -> None:
    reached = set().union(*(imported(m) for m in BUILD_PATH))
    for name in reached:
        path = PACKAGE / (name.replace(".", "/") + ".py")
        if path.exists():
            assert "questions" not in path.read_text() or name == "builder", name
            assert "evals" not in path.read_text(), name


def test_the_builder_gets_a_file_with_raw_tables_only(shop: Opened, tmp_path: Path) -> None:
    from semlayer.layers import raw_warehouse

    con, _ = raw_warehouse("shop", tmp_path / "fresh.duckdb")
    found = con.execute("SELECT table_schema, table_name FROM information_schema.tables").fetchall()
    assert {schema for schema, _ in found} == {"main"}
    assert all(name.startswith("raw_") for _, name in found)
    con.close()


OPENED: list[str] = []
WATCHING = [False]


def _watch(event: str, args: tuple[Any, ...]) -> None:
    if WATCHING[0] and event == "open":
        OPENED.append(str(args[0]))


async def test_a_build_opens_no_file_with_test_material(shop: Opened) -> None:
    sys.addaudithook(_watch)
    con, found = shop
    WATCHING[0] = True
    try:
        (ROOT / "README.md").read_text()  # shows that the watch works
        await Builder(found, Filler(), definitions=WRITTEN).build(con)
    finally:
        WATCHING[0] = False
    assert any("README.md" in name for name in OPENED)
    assert not [n for n in OPENED if "questions" in n or "handmade" in n or "results" in n]


async def test_prompts_of_a_fresh_build_contain_no_test_material(shop: Opened) -> None:
    con, found = shop
    built = await Builder(found, Filler()).build(con)
    shown = [c.system + "\n" + "\n".join(t["content"] for t in c.turns) for c in built.calls]
    assert not leaks(shown, SECRETS)


@pytest.mark.parametrize("path", CALLS, ids=lambda p: p.stem)
def test_recorded_prompts_contain_no_test_material(path: Path) -> None:
    calls = [json.loads(line) for line in path.read_text().splitlines()]
    shown = [c["system"] + "\n" + "\n".join(t["content"] for t in c["turns"]) for c in calls]
    with_definitions = path.name.startswith("agent-defs")
    assert not leaks(shown, SECRETS, [WRITTEN] if with_definitions else [])
    if not with_definitions:
        assert not leaks(shown, [WRITTEN])


def test_the_search_does_notice_a_leak() -> None:
    assert leaks([f"Hint: {QUESTIONS[0]['question']}"], SECRETS)
    assert leaks([QUESTIONS[10]["sql"]], SECRETS)
    assert leaks([VIEWS], SECRETS, [WRITTEN])


def test_reading_the_target_through_the_database_is_impossible(shop: Opened) -> None:
    con, _ = shop
    names = {n for (n,) in con.execute("SELECT database_name FROM duckdb_databases()").fetchall()}
    assert names <= {"shop", "system", "temp"}
    with pytest.raises(duckdb.Error):
        con.execute("SELECT * FROM gold.analytics.orders")
