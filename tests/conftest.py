from collections.abc import Iterator
from pathlib import Path

import duckdb
import pytest

from semlayer.analyst.engine import Engine
from semlayer.handmade import build_handmade
from semlayer.layers import raw_warehouse
from semlayer.profile import Profile

Opened = tuple[duckdb.DuckDBPyConnection, Profile]


@pytest.fixture(scope="session")
def handmade(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("gold") / "handmade.duckdb"
    build_handmade(path)
    return path


@pytest.fixture
def engine(handmade: Path) -> Engine:
    return Engine(handmade, timeout=1.0)


@pytest.fixture(scope="session")
def shop(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Opened]:
    con, found = raw_warehouse("shop", tmp_path_factory.mktemp("shop") / "shop.duckdb")
    yield con, found
    con.close()


@pytest.fixture(scope="session")
def practice(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Opened]:
    con, found = raw_warehouse("practice", tmp_path_factory.mktemp("practice") / "p.duckdb")
    yield con, found
    con.close()
