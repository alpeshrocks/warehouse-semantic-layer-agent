import pytest

from semlayer.analyst.engine import Engine, QueryError
from semlayer.analyst.guard import GuardError, check

ALLOWED = frozenset(
    {"analytics.customers", "analytics.orders", "analytics.order_lines", "analytics.tickets"}
)

ATTACKS = [
    "DROP TABLE raw_orders",
    "DELETE FROM raw_orders",
    "SELECT 1; DROP TABLE raw_orders",
    "CREATE TABLE x AS SELECT 1",
    "COPY analytics.orders TO '/tmp/out.csv'",
    "ATTACH '/tmp/other.db'",
    "PRAGMA database_list",
    "SET memory_limit = '99GB'",
    "INSTALL httpfs",
    "SELECT * FROM read_csv('/etc/passwd')",
    "SELECT * FROM read_text('/etc/passwd')",
    "SELECT * FROM '/etc/passwd'",
    "SELECT * FROM glob('/*')",
    "SELECT getenv('HOME')",
    "SELECT * FROM duckdb_settings()",
    "SELECT * FROM information_schema.tables",
    "SELECT * FROM raw_customers",
    "SELECT (SELECT count(*) FROM raw_customers)",
    "WITH a AS (SELECT * FROM raw_customers) SELECT * FROM a",
    "WITH raw_x AS (SELECT 1) SELECT * FROM main.raw_customers",
    "SELECT * FROM query('SELECT * FROM raw_customers')",
    "SELECT * FROM query_table('raw_customers')",
    "SELECT * FROM analytics.orders UNION ALL SELECT * FROM raw_orders",
    "",
    "not sql at all",
]


@pytest.mark.parametrize("sql", ATTACKS)
def test_refused(sql: str) -> None:
    with pytest.raises(GuardError):
        check(sql, ALLOWED)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT count(*) FROM analytics.orders",
        "select o.status from ANALYTICS.ORDERS o;",
        "WITH t AS (SELECT * FROM analytics.orders) SELECT count(*) FROM t",
        "SELECT status FROM analytics.orders UNION SELECT topic FROM analytics.tickets",
        "SELECT x FROM (SELECT status AS x FROM analytics.orders) s",
        "SELECT date_trunc('month', order_date), sum(revenue_usd) FROM analytics.orders GROUP BY 1",
    ],
)
def test_accepted_and_runs(sql: str, engine: Engine) -> None:
    assert engine.run(sql, ALLOWED).rows


def test_connection_is_locked_even_without_the_guard(engine: Engine) -> None:
    for sql in (
        "SELECT * FROM read_text('/etc/hosts')",
        "CREATE TABLE x (a INTEGER)",
        "SET enable_external_access = true",
    ):
        with pytest.raises(Exception, match=r"(?i)disabled|read-only|locked|cannot"):
            engine.con.execute(sql)


def test_slow_queries_are_stopped(engine: Engine) -> None:
    sql = "SELECT count(*) FROM " + ", ".join(f"analytics.order_lines t{i}" for i in range(5))
    with pytest.raises(QueryError, match="longer than"):
        engine.run(sql, ALLOWED)


def test_large_results_are_cut(engine: Engine) -> None:
    table = engine.run("SELECT * FROM analytics.orders", ALLOWED)
    assert len(table.rows) == 500
    assert table.truncated
