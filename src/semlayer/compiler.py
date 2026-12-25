"""Turn a proposal into DuckDB views. Deterministic: the same proposal gives the same SQL.

Views are built in two steps. The `staging` schema holds one cleaned view per raw table,
with duplicate loads, excluded rows, spellings, currencies and amounts dealt with. The
`analytics` schema is what an analyst sees: staging plus the descriptive columns of parent
tables and the rolled-up amounts of child tables. Joins to parents are left joins, so a
missing parent leaves a gap that a validator can see instead of silently losing the row.
"""

from dataclasses import dataclass, field

import duckdb

from semlayer.profile import Link, Profile
from semlayer.profiler import q
from semlayer.proposal import Amount, Condition, Metric, MoneyRule, Proposal


class CompileError(Exception):
    """The proposal contradicts itself or the warehouse. `section` says which part to fix."""

    def __init__(self, code: str, section: str, message: str) -> None:
        super().__init__(message)
        self.code, self.section, self.message = code, section, message


@dataclass
class Layer:
    statements: list[str]
    views: dict[str, list[str]]  # view name -> output columns
    grain: dict[str, list[str]]
    notes: str = ""
    order: list[str] = field(default_factory=list)


def view_name(table: str) -> str:
    return table.removeprefix("raw_").removeprefix("stg_")


def singular(table: str) -> str:
    name = view_name(table)
    return name[:-1] if name.endswith("s") and not name.endswith("ss") else name


def text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def money_name(rule: MoneyRule, profile: Profile) -> str:
    base = profile.rates.base.lower() if profile.rates else "amount"
    stem = rule.column.removesuffix("_cents") if rule.in_cents else rule.column
    return f"{stem}_local" if rule.currency == "leave" else f"{stem}_{base}"


class Compiler:
    def __init__(self, profile: Profile, proposal: Proposal) -> None:
        self.profile, self.proposal = profile, proposal
        self.money = {(m.table, m.column): m for m in proposal.money}
        rates = profile.rates
        used = rates and any(m.currency == "convert" for m in proposal.money)
        hidden = rates.table if used and rates else ""
        self.tables = [t.name for t in profile.tables if t.name != hidden]

    def compile(self) -> Layer:
        order = self._parents_first()
        statements = ["CREATE SCHEMA staging", "CREATE SCHEMA analytics"]
        statements += [self._clean(t) for t in order]
        statements += [self._amounts(t) for t in order]
        views, grain = {}, {}
        for table in order:
            sql, columns = self._final(table)
            statements.append(sql)
            views[view_name(table)] = columns
            grain[view_name(table)] = self.profile.table(table).key
        self._check_metrics(views)
        return Layer(statements, views, grain, order=[view_name(t) for t in order])

    def _parents_first(self) -> list[str]:
        order: list[str] = []
        while len(order) < len(self.tables):
            ready = [
                t
                for t in self.tables
                if t not in order and all(x.parent in order for x in self.profile.parents(t))
            ]
            if not ready:
                raise CompileError("LINK_CYCLE", "tables", "tables point at each other in a circle")
            order += ready
        return order

    def _clean(self, table: str) -> str:
        """Latest load, spellings, and two flags: drop this row, and drop what points at it."""
        found, rules = self.profile.table(table), self.proposal.rules_for(table)
        columns = []
        for column in found.columns:
            swaps = [s for s in rules.synonyms if s.column == column.name]
            if swaps:
                whens = " ".join(f"WHEN {text(s.value)} THEN {text(s.means)}" for s in swaps)
                columns.append(
                    f"CASE t.{q(column.name)} {whens} ELSE t.{q(column.name)} END "
                    f"AS {q(column.name)}"
                )
            else:
                columns.append(f"t.{q(column.name)}")
        own = [(self._condition(table, "t", e.where), e.linked_rows_too) for e in rules.exclusions]
        joins: list[str] = []
        drop = [sql for sql, _ in own]
        spread = [sql for sql, linked in own if linked]
        for n, link in enumerate(self.profile.parents(table)):
            joins.append(
                f"LEFT JOIN staging.{q(link.parent + '_all')} p{n} "
                f"ON p{n}.{q(link.parent_column)} = t.{q(link.column)}"
            )
            drop.append(f"coalesce(p{n}._spread, false)")
            spread.append(f"coalesce(p{n}._spread, false)")
        source = f"main.{q(table)}"
        if rules.keep_latest:
            keep = rules.keep_latest
            source = (
                f"(SELECT * FROM main.{q(table)} QUALIFY row_number() OVER "
                f"(PARTITION BY {q(keep.key)} ORDER BY {q(keep.latest_by)} DESC) = 1)"
            )
        return (
            f"CREATE VIEW staging.{q(table + '_all')} AS SELECT {', '.join(columns)}, "
            f"{' OR '.join(drop) or 'false'} AS _drop, {' OR '.join(spread) or 'false'} AS _spread "
            f"FROM {source} t {' '.join(joins)}"
        )

    def _condition(self, table: str, alias: str, where: Condition) -> str:
        if where.column not in self.profile.table(table).names:
            raise CompileError(
                "UNKNOWN_COLUMN", f"table:{table}", f"{table} has no column {where.column}"
            )
        return f"coalesce(CAST({alias}.{q(where.column)} AS VARCHAR) = {text(where.value)}, false)"

    def _amounts(self, table: str) -> str:
        """Money in one currency, quantity x price, and hours between two times."""
        extra: list[str] = []
        joins: list[str] = []
        for n, rule in enumerate(m for m in self.proposal.money if m.table == table):
            value = f"t.{q(rule.column)}" + (" / 100.0" if rule.in_cents else "")
            if rule.currency == "convert":
                factor, join = self._rate(rule, n)
                value, joins = f"{value} * {factor}", [*joins, join]
            extra.append(f"{value} AS {q(money_name(rule, self.profile))}")
        for duration in self.proposal.rules_for(table).durations:
            extra.append(
                f"date_diff('hour', t.{q(duration.start)}, t.{q(duration.end)}) "
                f"AS {q(duration.name)}"
            )
        cleaned = ", ".join(["t.*", *extra])
        return (
            f"CREATE VIEW staging.{q(table)} AS SELECT {cleaned} "
            f"FROM staging.{q(table + '_all')} t {' '.join(joins)} WHERE NOT t._drop"
        )

    def _rate(self, rule: MoneyRule, n: int) -> tuple[str, str]:
        rates, how = self.profile.rates, rule.conversion
        section = "money"
        if rates is None or how is None:
            raise CompileError(
                "NO_RATES", section, f"{rule.table}.{rule.column} has nothing to convert it with"
            )
        owner, join = "t", ""
        if how.currency_table != rule.table:
            link = self._link(rule.table, how.currency_table, section)
            owner = f"c{n}"
            join = (
                f"LEFT JOIN staging.{q(how.currency_table + '_all')} {owner} "
                f"ON {owner}.{q(link.parent_column)} = t.{q(link.column)} "
            )
        join += (
            f"LEFT JOIN main.{q(rates.table)} r{n} "
            f"ON r{n}.{q(rates.currency)} = {owner}.{q(how.currency)} "
            f"AND r{n}.{q(rates.period)} = date_trunc('{rates.grain}', {owner}.{q(how.date)})"
        )
        return f"r{n}.{q(rates.rate)}", join

    def _link(self, child: str, parent: str, section: str) -> Link:
        for link in self.profile.parents(child):
            if link.parent == parent:
                return link
        raise CompileError(
            "NO_LINK", section, f"{child} does not point at {parent}, so they cannot be joined"
        )

    def _amount_sql(self, amount: Amount) -> tuple[str, str]:
        rule = self.money.get((amount.money_table, amount.money))
        if rule is None:
            raise CompileError(
                "NO_MONEY_RULE",
                "amounts",
                f"amount {amount.name} uses {amount.money_table}.{amount.money}, "
                "which has no money rule",
            )
        column = q(money_name(rule, self.profile))
        if amount.money_table == amount.table:
            return f"t.{q(amount.quantity)} * t.{column}", ""
        link = self._link(amount.table, amount.money_table, "amounts")
        alias = f"m_{singular(amount.money_table)}"
        return f"t.{q(amount.quantity)} * {alias}.{column}", (
            f"LEFT JOIN staging.{q(amount.money_table)} {alias} "
            f"ON {alias}.{q(link.parent_column)} = t.{q(link.column)}"
        )

    def _own_columns(self, table: str, alias: str) -> list[tuple[str, str]]:
        """(expression, name) for a table's own output, without columns the rules used up."""
        rules = self.proposal.rules_for(table)
        gone = {e.where.column for e in rules.exclusions if e.where.value in {"true", "false"}}
        if rules.keep_latest:
            gone.add(rules.keep_latest.latest_by)
        listed = []
        for column in self.profile.table(table).columns:
            rule = self.money.get((table, column.name))
            if column.name in gone:
                continue
            if rule:
                name = money_name(rule, self.profile)
                listed.append((f"{alias}.{q(name)}", name))
            else:
                listed.append((f"{alias}.{q(column.name)}", column.name))
                if column.is_time:
                    date = column.name.removesuffix("_at") + "_date"
                    listed.append((f"CAST({alias}.{q(column.name)} AS DATE)", date))
        listed += [(f"{alias}.{q(d.name)}", d.name) for d in rules.durations]
        return listed

    def _final(self, table: str) -> tuple[str, list[str]]:
        select: list[str] = []
        names: list[str] = []
        joins: list[str] = []
        for expression, name in self._own_columns(table, "t"):
            self._claim(name, names, f"table:{table}")
            select.append(f"{expression} AS {q(name)}")
        for amount in (a for a in self.proposal.amounts if a.table == table):
            expression, join = self._amount_sql(amount)
            self._claim(amount.name, names, "amounts")
            select.append(f"{expression} AS {q(amount.name)}")
            if join and join not in joins:
                joins.append(join)
        for link in self.profile.parents(table):
            alias = f"d_{singular(link.parent)}"
            joins.append(
                f"LEFT JOIN staging.{q(link.parent)} {alias} "
                f"ON {alias}.{q(link.parent_column)} = t.{q(link.column)}"
            )
            for expression, name in self._describing(link.parent, alias):
                shown = f"{singular(link.parent)}_{name}" if name in {*names, "name"} else name
                if shown in names or name in self.profile.table(link.parent).key:
                    continue
                select.append(f"{expression} AS {q(shown)}")
                names.append(shown)
        for rollup in (r for r in self.proposal.rollups if r.parent == table):
            join, added = self._rollup(rollup.child, table)
            joins.append(join)
            for source, name in added:
                self._claim(name, names, "amounts")
                select.append(f"{source} AS {q(name)}")
        sql = (
            f"CREATE VIEW analytics.{q(view_name(table))} AS SELECT {', '.join(select)} "
            f"FROM staging.{q(table)} t {' '.join(joins)}"
        )
        return sql, names

    @staticmethod
    def _claim(name: str, names: list[str], section: str) -> None:
        if name in names:
            raise CompileError("NAME_TAKEN", section, f"the name {name} is already a column")
        names.append(name)

    def _describing(self, parent: str, alias: str) -> list[tuple[str, str]]:
        """Parent columns worth repeating on the child: no money, so nobody adds it up twice."""
        money = {money_name(m, self.profile) for m in self.proposal.money if m.table == parent}
        numbers = {c.name for c in self.profile.table(parent).columns if c.type == "DOUBLE"}
        durations = {d.name for d in self.proposal.rules_for(parent).durations}
        return [
            (e, n)
            for e, n in self._own_columns(parent, alias)
            if n not in money | numbers | durations
        ]

    def _rollup(self, child: str, parent: str) -> tuple[str, list[tuple[str, str]]]:
        link = self._link(child, parent, "amounts")
        amounts = [a for a in self.proposal.amounts if a.table == child]
        if not amounts:
            raise CompileError(
                "EMPTY_ROLLUP", "amounts", f"{child} has no amounts to add up on {parent}"
            )
        alias = f"s_{singular(child)}"
        quantities = list(dict.fromkeys(a.quantity for a in amounts))
        sums = [f"sum(t.{q(c)}) AS {q(c)}" for c in quantities]
        inner_joins: list[str] = []
        for amount in amounts:
            expression, join = self._amount_sql(amount)
            sums.append(f"sum({expression}) AS {q(amount.name)}")
            if join and join not in inner_joins:
                inner_joins.append(join)
        added = [(f"{alias}.{q(a.name)}", a.name) for a in amounts]
        added += [(f"{alias}.{q(c)}", f"total_{c}") for c in quantities]
        join = (
            f"LEFT JOIN (SELECT t.{q(link.column)} AS _k, {', '.join(sums)} "
            f"FROM staging.{q(child)} t {' '.join(inner_joins)} GROUP BY 1) {alias} "
            f"ON {alias}._k = t.{q(link.parent_column)}"
        )
        return join, added

    def _check_metrics(self, views: dict[str, list[str]]) -> None:
        for metric in self.proposal.metrics:
            columns = views.get(view_name(metric.table), [])
            for name in (metric.add, metric.subtract, metric.where and metric.where.column):
                if name and name not in columns:
                    raise CompileError(
                        "UNKNOWN_COLUMN",
                        "metrics",
                        f"metric {metric.name}: {view_name(metric.table)} has no column {name}",
                    )


def metric_sql(metric: Metric) -> str:
    value = q(metric.add) if metric.subtract is None else f"{q(metric.add)} - {q(metric.subtract)}"
    where = f" WHERE {q(metric.where.column)} = {text(metric.where.value)}" if metric.where else ""
    top = f"sum({value})" + (" / count(*)" if metric.per_row else "")
    return f"SELECT {top} FROM analytics.{q(view_name(metric.table))}{where}"


def install(con: duckdb.DuckDBPyConnection, layer: Layer) -> None:
    con.execute("DROP SCHEMA IF EXISTS analytics CASCADE")
    con.execute("DROP SCHEMA IF EXISTS staging CASCADE")
    for statement in layer.statements:
        con.execute(statement)


def write_notes(
    con: duckdb.DuckDBPyConnection, profile: Profile, proposal: Proposal, layer: Layer
) -> str:
    """The short text an analyst gets with the views, generated from the proposal."""
    lines = ["Definitions:"]
    for metric in proposal.metrics:
        value = metric.add if metric.subtract is None else f"{metric.add} - {metric.subtract}"
        line = f"- {metric.name} means sum({value})"
        if metric.per_row:
            line += " divided by the number of rows"
        line += f" in analytics.{view_name(metric.table)}"
        if metric.where:
            line += f" where {metric.where.column} = '{metric.where.value}'"
        lines.append(line + ".")
    kinds = {(m.table, m.column): money_name(m, profile) for m in proposal.money}
    for amount in proposal.amounts:
        each = kinds[amount.money_table, amount.money]
        lines.append(
            f"- {amount.name} is {amount.quantity} x {each} of the {singular(amount.money_table)}."
        )
    if profile.rates and any(m.currency != "leave" for m in proposal.money):
        base = profile.rates.base
        lines.append(f"- Columns ending in _{base.lower()} are in {base}.")
    for table in profile.tables:
        view = view_name(table.name)
        if view not in layer.views:
            continue
        lines.append(f"- analytics.{view} has one row per {' and '.join(layer.grain[view])}.")
        for column in table.columns:
            if column.is_text and 1 < len(column.values) <= 12 and column.name in layer.views[view]:
                found = con.execute(
                    f"SELECT DISTINCT {q(column.name)} FROM analytics.{q(view)} "
                    f"WHERE {q(column.name)} IS NOT NULL ORDER BY 1"
                ).fetchall()
                values = [str(v) for (v,) in found]
                if not values:
                    continue
                listed = ", ".join(values[:-1]) + (" or " if len(values) > 1 else "") + values[-1]
                lines.append(f"- {column.name} is {listed}.")
    return "\n".join(dict.fromkeys(lines))
