"""The page a person reads before the views go live: every rule, why, and what it changes."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass

import duckdb

from semlayer.compiler import metric_sql, money_name, view_name
from semlayer.layers import SavedLayer
from semlayer.profile import Profile
from semlayer.profiler import q
from semlayer.proposal import Metric, MoneyRule, Proposal, TableRules
from semlayer.validate import number

Con = duckdb.DuckDBPyConnection


@dataclass
class Rule:
    id: str
    text: str
    evidence: str
    effect: str
    remove: Callable[[Proposal], None]


def _rows(con: Con, sql: str) -> int:
    return int(number(con, sql))


def rules(con: Con, profile: Profile, proposal: Proposal) -> list[Rule]:
    """List the rules in a fixed order. `con` must already hold the compiled views."""
    found: list[Rule] = []

    def add(text: str, evidence: str, effect: str, remove: Callable[[Proposal], None]) -> None:
        found.append(Rule(f"R{len(found) + 1:02d}", text, evidence, effect, remove))

    for table in proposal.tables:
        _table_rules(con, profile, table, add)
    for money in proposal.money:
        _money_rule(con, profile, money, add)
    for amount in proposal.amounts:
        view = view_name(amount.table)
        total = number(con, f"SELECT sum({q(amount.name)}) FROM analytics.{q(view)}")
        add(
            f"{view}.{amount.name} is {amount.quantity} x {amount.money_table}.{amount.money}",
            "chosen from the products of a count and an amount that the tables allow",
            f"adds up to {total:,.2f}",
            _without("amounts", amount.name),
        )
    for rollup in proposal.rollups:
        child, parent = view_name(rollup.child), view_name(rollup.parent)
        add(
            f"{parent} carries the totals of its {child}",
            f"each {child} row points at one row of {parent}",
            "totals on both views agree",
            _without("rollups", f"{rollup.child}>{rollup.parent}"),
        )
    for metric in proposal.metrics:
        _metric_rule(con, metric, add)
    return found


Add = Callable[[str, str, str, Callable[[Proposal], None]], None]


def _table_rules(con: Con, profile: Profile, rules: TableRules, add: Add) -> None:
    table, view = profile.table(rules.table), view_name(rules.table)
    if rules.keep_latest and table.duplicates:
        keep, twice = rules.keep_latest, table.duplicates
        gone = "; ".join(f"{c} {', '.join(v)}" for c, v in twice.vanishing_values.items())
        add(
            f"{view}: keep the row with the latest {keep.latest_by} for each {keep.key}",
            f"{twice.ids_affected} ids were loaded more than once and differ in "
            f"{', '.join([twice.latest_by, *twice.also_differs])}"
            + (f"; only older rows have {gone}" if gone else ""),
            f"{twice.extra_rows} of {table.rows} rows dropped",
            lambda p: setattr(p.rules_for(rules.table), "keep_latest", None),
        )
    for e in rules.exclusions:
        own = table.column(e.where.column).values.get(e.where.value, 0)
        linked = []
        if e.linked_rows_too:
            for other in profile.tables:
                if other.name != rules.table and view_name(other.name) in _views(con):
                    n = _rows(
                        con, f"SELECT count(*) FROM staging.{q(other.name + '_all')} WHERE _drop"
                    )
                    if n:
                        linked.append(f"{n} {view_name(other.name)}")
        add(
            f"{view}: leave out rows where {e.where}"
            + (", and everything that points at them" if e.linked_rows_too else ""),
            next(
                (
                    t.why
                    for t in profile.test_rows
                    if (t.table, t.column) == (table.name, e.where.column)
                ),
                "no finding in the profile suggests this",
            ),
            f"{own} of {table.rows} rows dropped"
            + (f", with {', '.join(linked)}" if linked else ""),
            _without_exclusion(rules.table, str(e.where)),
        )
    for s in rules.synonyms:
        why = next(
            (
                v.why
                for v in profile.variants
                if (v.table, v.column, v.value) == (table.name, s.column, s.value)
            ),
            "no finding in the profile suggests this",
        )
        n = table.column(s.column).values.get(s.value, 0)
        add(
            f"{view}: {s.column} {s.value} means {s.means}",
            why,
            f"{n} rows renamed",
            _without_synonym(rules.table, s.column, s.value),
        )
    for d in rules.durations:
        n = _rows(con, f"SELECT count({q(d.name)}) FROM analytics.{q(view)}")
        negative = _rows(con, f"SELECT count(*) FROM analytics.{q(view)} WHERE {q(d.name)} < 0")
        add(
            f"{view}.{d.name} is the hours from {d.start} to {d.end}",
            f"{negative} rows are negative",
            f"{n} rows have a value",
            _without_duration(rules.table, d.name),
        )


def _money_rule(con: Con, profile: Profile, rule: MoneyRule, add: Add) -> None:
    column, base = (
        money_name(rule, profile),
        profile.rates.base if profile.rates else "one currency",
    )
    money = next(m for m in profile.money if (m.table, m.column) == (rule.table, rule.column))
    n = _rows(con, f"SELECT count({q(column)}) FROM staging.{q(rule.table)}")
    if rule.conversion and profile.rates:
        how = rule.conversion
        text = (
            f"converted to {base} at the {profile.rates.grain} of {how.currency_table}.{how.date}"
        )
        why = f"{how.currency_table}.{how.currency} holds more than one currency"
    elif rule.currency == "leave":
        text, why = "left in its own currency", "no working conversion was found"
    else:
        text = f"treated as {base} already"
        why = money.note or "ASSUMPTION: nothing in the data says which currency this is"
    cents = "divided by 100 and " if rule.in_cents else ""
    add(
        f"{view_name(rule.table)}.{column}: {rule.column} is {cents}{text}",
        why,
        f"{n} rows",
        _without_money(rule.table, rule.column),
    )


def _metric_rule(con: Con, metric: Metric, add: Add) -> None:
    value = number(con, metric_sql(metric))
    text = f"{metric.name} is " + ("the average " if metric.per_row else "the sum of ") + metric.add
    text += f" minus {metric.subtract}" if metric.subtract else ""
    text += f" on {view_name(metric.table)}"
    if metric.where:
        everything = number(con, metric_sql(metric.model_copy(update={"where": None})))
        text += f", counting only {metric.where}"
        effect = f"{value:,.2f}; without the condition it would be {everything:,.2f}"
    else:
        text += ", counting every row"
        effect = f"{value:,.2f}"
    add(text, "POLICY: the data cannot confirm this", effect, _without("metrics", metric.name))


def _views(con: Con) -> set[str]:
    sql = "SELECT table_name FROM information_schema.tables WHERE table_schema = 'analytics'"
    return {str(name) for (name,) in con.execute(sql).fetchall()}


def _without(part: str, label: str) -> Callable[[Proposal], None]:
    def remove(proposal: Proposal) -> None:
        if part == "rollups":
            proposal.rollups = [r for r in proposal.rollups if f"{r.child}>{r.parent}" != label]
        elif part == "amounts":
            proposal.amounts = [a for a in proposal.amounts if a.name != label]
            proposal.metrics = [m for m in proposal.metrics if label not in (m.add, m.subtract)]
        else:
            proposal.metrics = [m for m in proposal.metrics if m.name != label]

    return remove


def _without_exclusion(table: str, label: str) -> Callable[[Proposal], None]:
    def remove(proposal: Proposal) -> None:
        r = proposal.rules_for(table)
        r.exclusions = [e for e in r.exclusions if str(e.where) != label]

    return remove


def _without_synonym(table: str, column: str, value: str) -> Callable[[Proposal], None]:
    def remove(proposal: Proposal) -> None:
        r = proposal.rules_for(table)
        r.synonyms = [s for s in r.synonyms if (s.column, s.value) != (column, value)]

    return remove


def _without_duration(table: str, name: str) -> Callable[[Proposal], None]:
    def remove(proposal: Proposal) -> None:
        r = proposal.rules_for(table)
        r.durations = [d for d in r.durations if d.name != name]

    return remove


def _without_money(table: str, column: str) -> Callable[[Proposal], None]:
    """A rejected conversion leaves the amount in its own currency; what used it goes too."""

    def remove(proposal: Proposal) -> None:
        for rule in proposal.money:
            if (rule.table, rule.column) == (table, column):
                rule.currency, rule.conversion = "leave", None
        lost = {a.name for a in proposal.amounts if (a.money_table, a.money) == (table, column)}
        proposal.amounts = [a for a in proposal.amounts if a.name not in lost]
        proposal.metrics = [m for m in proposal.metrics if not lost & {m.add, m.subtract}]
        if not proposal.amounts:
            proposal.rollups = []

    return remove


def reject(listed: list[Rule], proposal: Proposal, ids: Iterable[str]) -> Proposal:
    """The proposal without the rules a person refused."""
    kept, by_id = proposal.model_copy(deep=True), {r.id: r for r in listed}
    for rule_id in ids:
        by_id[rule_id].remove(kept)
    return kept


def open_questions(profile: Profile, saved: SavedLayer) -> list[str]:
    """Findings no rule covers. These need a person, not a better prompt."""
    proposal, asked = saved.proposal, []
    for v in profile.variants:
        if not any(
            (s.column, s.value) == (v.column, v.value) for s in proposal.rules_for(v.table).synonyms
        ):
            asked.append(f"{v.table}.{v.column} still has {v.value} ({v.rows} rows): {v.why}.")
    for t in profile.test_rows:
        if not any(e.where.column == t.column for e in proposal.rules_for(t.table).exclusions):
            asked.append(f"{t.table} keeps {t.rows} rows where {t.why}. Should they count?")
    for table in profile.tables:
        if table.duplicates and not proposal.rules_for(table.name).keep_latest:
            asked.append(f"{table.name} keeps repeated loads of {table.duplicates.key}.")
    if not proposal.metrics:
        asked.append("No measure such as revenue is defined. Which rows count as earned money?")
    for m in proposal.metrics:
        if m.where is None:
            asked.append(f"{m.name} counts every row, whatever its state.")
    asked += [f"Not solved after {saved.repair_rounds} repairs: {p}" for p in saved.unresolved]
    return asked


def loose_ends(con: Con, profile: Profile, proposal: Proposal) -> list[str]:
    """Signs that rules do not fit together. The checks accept these, so a person has to look."""
    asked, views = [], _views(con)
    for table in proposal.tables:
        if not table.exclusions:
            continue
        for link in profile.links:
            if link.parent != table.table or view_name(link.child) not in views:
                continue
            n = (
                _rows(
                    con,
                    f"SELECT count(*) FROM staging.{q(link.child)} WHERE {q(link.column)} NOT IN "
                    f"(SELECT {q(link.parent_column)} FROM staging.{q(link.parent)})",
                )
                - link.orphans
            )
            if n > 0:
                asked.append(
                    f"{view_name(link.child)} keeps {n} rows that point at rows left out of "
                    f"{view_name(link.parent)}. Should they go too?"
                )
    used = {(a.money_table, a.money) for a in proposal.amounts}
    for m in proposal.money:
        if proposal.amounts and m.currency == "convert" and (m.table, m.column) not in used:
            asked.append(
                f"{m.table}.{m.column} is converted, but no total uses it. "
                "Is another price standing in for it?"
            )
    return asked


def render(con: Con, profile: Profile, saved: SavedLayer, title: str) -> str:
    listed = rules(con, profile, saved.proposal)
    asked = open_questions(profile, saved) + loose_ends(con, profile, saved.proposal)
    source = saved.proposal.source
    author = "fixed rules, no model" if source == "profile" else f"{source} ({saved.model})"
    lines = [
        f"# Review: {title}",
        "",
        f"Proposed by: {author}. {len(listed)} rules. "
        "Tick a rule to approve it, or rebuild without it using `--reject`.",
        "",
        "| Approve | Rule | What it does | Evidence | Effect |",
        "| --- | --- | --- | --- | --- |",
        *(f"| [ ] | {r.id} | {r.text} | {r.evidence} | {r.effect} |" for r in listed),
        "",
        "## Questions the data cannot settle",
        "",
        *(f"- {question}" for question in asked),
        "",
    ]
    return "\n".join(lines)
