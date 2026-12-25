"""Check compiled views against the raw tables and report problems as data.

Expected numbers are worked out here from the raw tables with separate SQL, not by asking
the compiler, so a compiler mistake shows up too. The checks know nothing about policy:
they can say that rows went missing, not that refunded orders should not count as revenue.
"""

import duckdb
from pydantic import BaseModel

from semlayer.compiler import (
    CompileError,
    Compiler,
    Layer,
    install,
    metric_sql,
    money_name,
    text,
    view_name,
)
from semlayer.profile import Profile
from semlayer.profiler import q
from semlayer.proposal import Proposal

CLOSE = 1e-6


class Problem(BaseModel):
    code: str
    section: str  # table:<name>, money, amounts or metrics; says what to propose again
    message: str
    expected: float | None = None
    found: float | None = None

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"


Con = duckdb.DuckDBPyConnection


def number(con: Con, sql: str) -> float:
    row = con.execute(sql).fetchone()
    return float(row[0]) if row and row[0] is not None else 0.0


def build_checked(
    con: Con, profile: Profile, proposal: Proposal
) -> tuple[Layer | None, list[Problem]]:
    """Compile, install and check. A layer comes back only when it could be installed."""
    problems = check_static(profile, proposal)
    if problems:
        return None, problems
    try:
        layer = Compiler(profile, proposal).compile()
        install(con, layer)
    except CompileError as error:
        return None, [Problem(code=error.code, section=error.section, message=error.message)]
    except duckdb.Error as error:
        message = str(error).splitlines()[0]
        return None, [Problem(code="VIEW_FAILED", section="amounts", message=message)]
    # Repeated rows also spoil every total, so totals are only judged once the rows are right.
    problems = check_rows(con, profile, proposal, layer)
    if not problems:
        checks = (check_money, check_rollups, check_metrics)
        problems = [p for check in checks for p in check(con, profile, proposal, layer)]
    return layer, problems


def check_static(profile: Profile, proposal: Proposal) -> list[Problem]:
    """Contradictions between the proposal and the profile, found without running anything."""
    found = []
    for rules in proposal.tables:
        table, section = profile.table(rules.table), f"table:{rules.table}"
        for synonym in rules.synonyms:
            values = table.column(synonym.column).values
            chained = [s for s in rules.synonyms if s.value == synonym.means != synonym.value]
            if synonym.means not in values or chained:
                known = ", ".join(v for v in values if len(v) > 4)
                found.append(
                    Problem(
                        code="UNKNOWN_SPELLING",
                        section=section,
                        message=f"{synonym.column} {synonym.value} is mapped to {synonym.means!r}, "
                        f"which is not a full spelling in the data. Those are: {known}",
                    )
                )
        for exclusion in rules.exclusions:
            rows = table.column(exclusion.where.column).values.get(exclusion.where.value, 0)
            if rows > table.rows / 2:
                found.append(
                    Problem(
                        code="DROPS_MOST_ROWS",
                        section=section,
                        message=f"dropping {exclusion.where} removes {rows} of {table.rows} rows",
                        expected=table.rows / 2,
                        found=rows,
                    )
                )
    mixed = {(m.table, m.column): m for m in profile.money if m.currency_from}
    for rule in proposal.money:
        money = mixed.get((rule.table, rule.column))
        if money and rule.currency == "already_base":
            found.append(
                Problem(
                    code="MIXED_CURRENCIES",
                    section="money",
                    message=f"{rule.table}.{rule.column} holds several currencies, given by "
                    f"{money.currency_from}, so it is not already in one currency",
                )
            )
        if rule.in_cents != rule.column.endswith("_cents"):
            found.append(
                Problem(
                    code="WRONG_UNIT",
                    section="money",
                    message=f"{rule.table}.{rule.column}: in_cents={rule.in_cents} contradicts "
                    "the column name",
                )
            )
    return found


def _survivors(profile: Profile, proposal: Proposal, table: str) -> str:
    """Raw rows that should be left, written without the compiler's staging views."""
    rules = proposal.rules_for(table)
    where = [f"NOT ({_lost(proposal, table, 'x', linked=False)})"]
    if rules.keep_latest:
        k, by = q(rules.keep_latest.key), q(rules.keep_latest.latest_by)
        where.append(
            f"NOT EXISTS (SELECT 1 FROM main.{q(table)} y WHERE y.{k} = x.{k} AND y.{by} > x.{by})"
        )
    for link in profile.parents(table):
        gone = _gone(profile, proposal, link.parent)
        if gone:
            where.append(
                f"(x.{q(link.column)} IS NULL OR x.{q(link.column)} NOT IN "
                f"(SELECT {q(link.parent_column)} FROM ({gone})))"
            )
    return f"SELECT x.* FROM main.{q(table)} x WHERE {' AND '.join(where)}"


def _lost(proposal: Proposal, table: str, alias: str, *, linked: bool) -> str:
    tests = [
        f"coalesce(CAST({alias}.{q(e.where.column)} AS VARCHAR) = {text(e.where.value)}, false)"
        for e in proposal.rules_for(table).exclusions
        if e.linked_rows_too or not linked
    ]
    return " OR ".join(tests) or "false"


def _gone(profile: Profile, proposal: Proposal, table: str) -> str:
    """Parent rows whose removal must also remove what points at them."""
    parts = []
    if any(e.linked_rows_too for e in proposal.rules_for(table).exclusions):
        lost = _lost(proposal, table, "z", linked=True)
        parts.append(f"SELECT * FROM main.{q(table)} z WHERE {lost}")
    for link in profile.parents(table):
        above = _gone(profile, proposal, link.parent)
        if above:
            parts.append(
                f"SELECT * FROM main.{q(table)} WHERE {q(link.column)} IN "
                f"(SELECT {q(link.parent_column)} FROM ({above}))"
            )
    return " UNION ALL ".join(parts)


def check_rows(con: Con, profile: Profile, proposal: Proposal, layer: Layer) -> list[Problem]:
    """One row per key and no rows lost. A fault is reported where it starts, not below it."""
    found: list[Problem] = []
    faulty: set[str] = set()
    parents_first = sorted(profile.tables, key=lambda t: _depth(profile, t.name))
    for table in parents_first:
        view = view_name(table.name)
        if view not in layer.views:
            continue
        if any(link.parent in faulty for link in profile.parents(table.name)):
            faulty.add(table.name)
            continue
        before = len(found)
        section = f"table:{table.name}"
        rows = int(number(con, f"SELECT count(*) FROM analytics.{q(view)}"))
        if table.key:
            keys = ", ".join(q(k) for k in table.key)
            distinct = f"SELECT count(*) FROM (SELECT DISTINCT {keys} FROM analytics.{q(view)})"
            unique = int(number(con, distinct))
            if unique != rows:
                hint = ""
                if table.duplicates and not proposal.rules_for(table.name).keep_latest:
                    hint = f". The same {table.duplicates.key} was loaded more than once"
                found.append(
                    Problem(
                        code="KEY_NOT_UNIQUE",
                        section=section,
                        message=f"{view} should have one row per {' and '.join(table.key)} but "
                        f"{rows - unique} rows repeat a key{hint}",
                        expected=unique,
                        found=rows,
                    )
                )
        survivors = _survivors(profile, proposal, table.name)
        expected = int(number(con, f"SELECT count(*) FROM ({survivors})"))
        if expected != rows:
            found.append(
                Problem(
                    code="ROW_COUNT",
                    section=section,
                    message=f"{view} has {rows} rows; the raw table and the rules give {expected}",
                    expected=expected,
                    found=rows,
                )
            )
        if len(found) > before:
            faulty.add(table.name)
    return found


def _depth(profile: Profile, table: str) -> int:
    return 1 + max((_depth(profile, x.parent) for x in profile.parents(table)), default=0)


def check_money(con: Con, profile: Profile, proposal: Proposal, layer: Layer) -> list[Problem]:
    """Every converted total must lie between the lowest and highest rate for its currency."""
    found: list[Problem] = []
    rates = profile.rates
    for rule in proposal.money:
        how = rule.conversion
        if rule.currency != "convert" or how is None or rates is None:
            continue
        column = money_name(rule, profile)
        empty = int(
            number(
                con,
                f"SELECT count(*) FROM staging.{q(rule.table)} "
                f"WHERE {q(rule.column)} IS NOT NULL AND {q(column)} IS NULL",
            )
        )
        if empty:
            found.append(
                Problem(
                    code="NO_RATE",
                    section="money",
                    message=f"{empty} rows of {column} found no exchange rate at {how.date}",
                    expected=0,
                    found=empty,
                )
            )
        source, owner = f"({_survivors(profile, proposal, rule.table)}) s", "s"
        if how.currency_table != rule.table:
            link = next(x for x in profile.parents(rule.table) if x.parent == how.currency_table)
            holder = profile.table(how.currency_table)
            one_each = (
                f"(SELECT {q(link.parent_column)} AS k, any_value({q(how.currency)}) AS "
                f"{q(how.currency)} FROM main.{q(holder.name)} GROUP BY 1)"
            )
            source += f" JOIN {one_each} o ON o.k = s.{q(link.column)}"
            owner = "o"
        unit = "100.0" if rule.in_cents else "1.0"
        low, high = (
            number(
                con,
                f"SELECT sum(native * edge) FROM (SELECT {owner}.{q(how.currency)} AS cur, "
                f"sum(s.{q(rule.column)}) / {unit} AS native FROM {source} GROUP BY 1) JOIN "
                f"(SELECT {q(rates.currency)} AS cur, {edge}({q(rates.rate)}) AS edge "
                f"FROM main.{q(rates.table)} GROUP BY 1) USING (cur)",
            )
            for edge in ("min", "max")
        )
        total = number(con, f"SELECT sum({q(column)}) FROM staging.{q(rule.table)}")
        if not low * (1 - CLOSE) <= total <= high * (1 + CLOSE):
            found.append(
                Problem(
                    code="TOTAL_OUT_OF_RANGE",
                    section="money",
                    message=f"sum of {column} is {total:,.2f}; the raw amounts and rates allow "
                    f"{low:,.2f} to {high:,.2f}",
                    expected=low,
                    found=total,
                )
            )
    return found


def check_rollups(con: Con, profile: Profile, proposal: Proposal, layer: Layer) -> list[Problem]:
    found = []
    for rollup in proposal.rollups:
        child, parent = view_name(rollup.child), view_name(rollup.parent)
        for amount in (a for a in proposal.amounts if a.table == rollup.child):
            below = number(con, f"SELECT sum({q(amount.name)}) FROM analytics.{q(child)}")
            above = number(con, f"SELECT sum({q(amount.name)}) FROM analytics.{q(parent)}")
            if abs(below - above) > CLOSE * max(abs(below), 1):
                found.append(
                    Problem(
                        code="TOTALS_DISAGREE",
                        section="amounts",
                        message=f"{amount.name} adds up to {below:,.2f} on {child} and "
                        f"{above:,.2f} on {parent}",
                        expected=below,
                        found=above,
                    )
                )
    return found


def check_metrics(con: Con, profile: Profile, proposal: Proposal, layer: Layer) -> list[Problem]:
    found = []
    for metric in proposal.metrics:
        try:
            value = con.execute(metric_sql(metric)).fetchone()
            message = "" if value and value[0] is not None else "matches no rows"
        except duckdb.Error as error:
            message = str(error).splitlines()[0]
        if message:
            found.append(
                Problem(code="METRIC_EMPTY", section="metrics", message=f"{metric.name}: {message}")
            )
    return found
