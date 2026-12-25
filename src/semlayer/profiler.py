"""Look at a warehouse and write down what is odd about it. No model is involved.

Every finding is a count over the data plus, where unavoidable, a naming convention
(`*_id`, `*_cents`, a boolean called `is_test`). Nothing here knows about a particular
business: the tests run it on two unrelated warehouses.
"""

import re
from itertools import combinations

import duckdb

from semlayer.profile import (
    Column,
    DuplicateLoads,
    Link,
    MixedCurrency,
    Money,
    Profile,
    RateTable,
    Table,
    TestRows,
    TimePair,
    Variant,
)

FEW = 25  # a column with at most this many values gets them all listed
MONEY = re.compile(r"(cents|price|cost|amount|fee|rate_cents|total)")
TEST_FLAG = re.compile(r"(^|_)(test|internal|demo|dummy|sandbox|fake|staging)($|_)")
TEST_TEXT = r"(?i)(^|[^a-z])(test|demo|dummy|qa|sandbox)([^a-z]|$)"

Con = duckdb.DuckDBPyConnection


def q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _one(con: Con, sql: str) -> tuple[object, ...]:
    row = con.execute(sql).fetchone()
    assert row is not None
    return tuple(row)


def _count(con: Con, sql: str) -> int:
    return int(str(_one(con, sql)[0]))


def profile(con: Con) -> Profile:
    names = con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main' ORDER BY 1"
    ).fetchall()
    tables = [_table(con, str(name)) for (name,) in names]
    links = _links(con, tables)
    rates = _rates(con, tables)
    currencies = _currencies(tables, rates)
    return Profile(
        tables=tables,
        links=links,
        variants=[v for t in tables for v in _variants(t)],
        rates=rates,
        currencies=currencies,
        money=_money(con, tables, links, rates, currencies),
        test_rows=[f for t in tables for f in _test_rows(con, t)],
        time_pairs=[p for t in tables for p in _time_pairs(con, t)],
    )


def _table(con: Con, name: str) -> Table:
    described = con.execute(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = 'main' AND table_name = ? ORDER BY ordinal_position",
        [name],
    ).fetchall()
    rows = _count(con, f"SELECT count(*) FROM {q(name)}")
    columns = [_column(con, name, str(c), str(t)) for c, t in described]
    duplicates = _duplicates(con, name, columns, rows)
    key = [duplicates.key] if duplicates else _key(con, name, columns, rows)
    return Table(name=name, rows=rows, columns=columns, key=key, duplicates=duplicates)


def _column(con: Con, table: str, name: str, kind: str) -> Column:
    c = q(name)
    filled, distinct, low, high, rows = _one(
        con, f"SELECT count({c}), count(DISTINCT {c}), min({c}), max({c}), count(*) FROM {q(table)}"
    )
    column = Column(
        name=name,
        type=kind,
        nulls=int(str(rows)) - int(str(filled)),
        distinct=int(str(distinct)),
        low=str(low),
        high=str(high),
    )
    if column.distinct <= FEW and (column.is_text or kind == "BOOLEAN"):
        found = con.execute(
            f"SELECT CAST({c} AS VARCHAR), count(*) FROM {q(table)} WHERE {c} IS NOT NULL "
            "GROUP BY 1 ORDER BY 2 DESC, 1"
        ).fetchall()
        column.values = {str(v): int(n) for v, n in found}
    return column


def _duplicates(con: Con, table: str, columns: list[Column], rows: int) -> DuplicateLoads | None:
    ids = [c.name for c in columns if c.name.endswith("_id")]
    times = [c.name for c in columns if c.is_time]
    for key in ids:
        if next(c for c in columns if c.name == key).distinct == rows:
            return None
    for key in ids:
        others = [c.name for c in columns if c.name != key]
        varies = {
            c: _count(
                con,
                f"SELECT count(*) FROM (SELECT 1 FROM {q(table)} GROUP BY {q(key)} "
                f"HAVING count(*) > 1 AND count(DISTINCT {q(c)}) > 1)",
            )
            for c in others
        }
        groups = _count(
            con,
            f"SELECT count(*) FROM (SELECT 1 FROM {q(table)} GROUP BY {q(key)} HAVING count(*)>1)",
        )
        always = [t for t in times if varies[t] == groups]
        if not groups or not always or any(varies[i] for i in ids if i != key):
            continue
        latest_by = always[-1]
        kept = _count(con, f"SELECT count(DISTINCT {q(key)}) FROM {q(table)}")
        differs = [c for c in others if varies[c] and c != latest_by]
        return DuplicateLoads(
            key=key,
            latest_by=latest_by,
            extra_rows=rows - kept,
            ids_affected=groups,
            also_differs=differs,
            vanishing_values=_vanishing(con, table, key, latest_by, columns, differs),
        )
    return None


def _vanishing(
    con: Con, table: str, key: str, latest_by: str, columns: list[Column], differs: list[str]
) -> dict[str, list[str]]:
    gone = {}
    for column in columns:
        if column.name not in differs or not column.values:
            continue
        kept = con.execute(
            f"SELECT DISTINCT {q(column.name)} FROM (SELECT * FROM {q(table)} QUALIFY row_number() "
            f"OVER (PARTITION BY {q(key)} ORDER BY {q(latest_by)} DESC) = 1)"
        ).fetchall()
        lost = sorted(set(column.values) - {str(v) for (v,) in kept})
        if lost:
            gone[column.name] = lost
    return gone


def _key(con: Con, table: str, columns: list[Column], rows: int) -> list[str]:
    """The smallest unique set of columns, preferring ids and dates over measurements."""
    usable = [c for c in columns if not c.nulls and c.type != "DOUBLE"]
    usable.sort(key=lambda c: not c.name.endswith("_id"))
    for size in (1, 2):
        for group in combinations(usable, size):
            listed = ", ".join(q(c.name) for c in group)
            distinct = f"SELECT count(*) FROM (SELECT DISTINCT {listed} FROM {q(table)})"
            if _count(con, distinct) == rows:
                return [c.name for c in group]
    return []


def _links(con: Con, tables: list[Table]) -> list[Link]:
    links = []
    for parent in tables:
        if len(parent.key) != 1 or not parent.key[0].endswith("_id"):
            continue
        key = parent.key[0]
        for child in tables:
            if child.name == parent.name or key not in child.names:
                continue
            orphans = _count(
                con,
                f"SELECT count(*) FROM {q(child.name)} WHERE {q(key)} IS NOT NULL AND {q(key)} "
                f"NOT IN (SELECT {q(key)} FROM {q(parent.name)})",
            )
            if orphans <= 0.1 * child.rows:
                links.append(
                    Link(
                        child=child.name,
                        parent=parent.name,
                        column=key,
                        parent_column=key,
                        orphans=orphans,
                    )
                )
    return links


def explain_variant(value: str, spellings: dict[str, int]) -> tuple[str, str]:
    """Match a value to a fuller spelling by letters alone. World knowledge is out of reach."""

    def plain(text: str) -> str:
        return re.sub(r"[^a-z0-9]", "", text.casefold())

    def preferred(options: list[str]) -> str:
        return max(options, key=lambda v: (v not in (v.lower(), v.upper()), spellings[v], v))

    best: dict[str, str] = {
        letters: preferred([v for v in spellings if plain(v) == letters])
        for letters in {plain(v) for v in spellings}
    }
    if best[plain(value)] != value:
        return best[plain(value)], "same letters, different case or punctuation"
    if len(value) > 4:
        return "", ""
    hits = []
    for letters, other in best.items():
        rest = iter(letters)
        longer = len(letters) > len(plain(value)) + 1
        same_start = letters[:1] == plain(value)[:1]
        if longer and same_start and all(ch in rest for ch in plain(value)):
            hits.append(other)
    if len(hits) == 1:
        return hits[0], f"its letters appear in order in {hits[0]}"
    return "", ""


def _variants(table: Table) -> list[Variant]:
    found = []
    for column in table.columns:
        if not column.is_text or len(column.values) < 2:
            continue
        words = [v for v in column.values if len(v) > 4]
        for value, rows in column.values.items():
            means, why = explain_variant(value, column.values)
            is_code = value.isupper() and len(value) <= 3
            if not means and is_code and len(words) >= 2:
                why = (
                    "looks like a code in a column of full names, and no spelling rule explains it"
                )
            if why:
                found.append(
                    Variant(
                        table=table.name,
                        column=column.name,
                        value=value,
                        rows=rows,
                        means=means,
                        why=why,
                    )
                )
    return found


def _is_currency(column: Column) -> bool:
    codes = [v for v in column.values if re.fullmatch(r"[A-Z]{3}", v)]
    return column.is_text and bool(codes) and len(codes) == len(column.values)


def _rates(con: Con, tables: list[Table]) -> RateTable | None:
    for table in tables:
        codes = [c.name for c in table.columns if _is_currency(c)]
        dates = [c.name for c in table.columns if c.type == "DATE"]
        numbers = [c.name for c in table.columns if c.type == "DOUBLE"]
        if not (len(codes) == len(dates) == len(numbers) == 1):
            continue
        if sorted(table.key) != sorted([codes[0], dates[0]]):
            continue
        base = con.execute(
            f"SELECT {q(codes[0])} FROM {q(table.name)} GROUP BY 1 "
            f"HAVING min({q(numbers[0])}) = 1 AND max({q(numbers[0])}) = 1"
        ).fetchall()
        mid = _count(con, f"SELECT count(*) FROM {q(table.name)} WHERE day({q(dates[0])}) <> 1")
        if len(base) == 1:
            return RateTable(
                table=table.name,
                currency=codes[0],
                period=dates[0],
                rate=numbers[0],
                grain="day" if mid else "month",
                base=str(base[0][0]),
            )
    return None


def _currencies(tables: list[Table], rates: RateTable | None) -> list[MixedCurrency]:
    return [
        MixedCurrency(
            table=t.name,
            column=c.name,
            currencies=c.values,
            dates=[d.name for d in t.columns if d.is_time or d.type == "DATE"],
        )
        for t in tables
        for c in t.columns
        if _is_currency(c) and len(c.values) > 1 and not (rates and t.name == rates.table)
    ]


def _money(
    con: Con,
    tables: list[Table],
    links: list[Link],
    rates: RateTable | None,
    currencies: list[MixedCurrency],
) -> list[Money]:
    holders = {c.table: c for c in currencies}
    found = []
    for table in tables:
        if rates and table.name == rates.table:
            continue
        near = [table.name, *(link.parent for link in links if link.child == table.name)]
        source = next((n for n in near if n in holders), "")
        for column in table.columns:
            if column.is_number and MONEY.search(column.name) and not column.name.endswith("_id"):
                found.append(
                    Money(
                        table=table.name,
                        column=column.name,
                        in_cents=column.name.endswith("_cents"),
                        currency_from=source,
                    )
                )
    if rates:
        for money in found:
            if not money.currency_from:
                money.note = _price_match(con, money, found, links, holders, rates.base)
    return found


def _price_match(
    con: Con,
    money: Money,
    found: list[Money],
    links: list[Link],
    holders: dict[str, MixedCurrency],
    base: str,
) -> str:
    """Does this unlabelled amount equal a labelled one on rows in the base currency?"""
    for link in links:
        if link.parent != money.table:
            continue
        for other in found:
            if other.table != link.child or not other.currency_from:
                continue
            holder = holders[other.currency_from]
            join = ""
            owner = "c"
            if holder.table != other.table:
                up = next(x for x in links if (x.child, x.parent) == (other.table, holder.table))
                join = f"JOIN {q(holder.table)} h ON h.{q(up.parent_column)} = c.{q(up.column)} "
                owner = "h"
            share = _one(
                con,
                f"SELECT avg(CAST(c.{q(other.column)} = p.{q(money.column)} AS INT)) "
                f"FROM {q(other.table)} c JOIN {q(money.table)} p "
                f"ON p.{q(link.parent_column)} = c.{q(link.column)} {join}"
                f"WHERE {owner}.{q(holder.column)} = '{base}'",
            )[0]
            if share is not None and float(str(share)) > 0.95:
                return (
                    f"equals {other.table}.{other.column} on {float(str(share)):.0%} of {base} rows"
                )
    return ""


def _test_rows(con: Con, table: Table) -> list[TestRows]:
    found = []
    for column in table.columns:
        if column.type == "BOOLEAN" and TEST_FLAG.search(column.name) and "true" in column.values:
            rows = column.values["true"]
            why = f"the flag {column.name} is set"
            found.append(
                TestRows(table=table.name, column=column.name, value="true", rows=rows, why=why)
            )
        elif column.is_text and column.name in {"name", "email", "company", "title"}:
            rows = _count(
                con,
                f"SELECT count(*) FROM {q(table.name)} "
                f"WHERE regexp_matches({q(column.name)}, '{TEST_TEXT}')",
            )
            if 0 < rows < table.rows:
                why = "the text contains a word such as test or demo"
                found.append(
                    TestRows(table=table.name, column=column.name, value="", rows=rows, why=why)
                )
    return found


def _time_pairs(con: Con, table: Table) -> list[TimePair]:
    times = [c for c in table.columns if c.is_time]
    skip = table.duplicates.latest_by if table.duplicates else ""
    pairs = []
    for start in times:
        for end in times:
            if start.name == end.name or skip in (start.name, end.name) or start.nulls:
                continue
            wrong = _count(
                con,
                f"SELECT count(*) FROM {q(table.name)} WHERE {q(end.name)} <= {q(start.name)}",
            )
            if not wrong:
                pairs.append(
                    TimePair(table=table.name, start=start.name, end=end.name, open_rows=end.nulls)
                )
    return pairs
