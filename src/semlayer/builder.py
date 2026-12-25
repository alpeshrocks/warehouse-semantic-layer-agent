"""The builder agent: a small model reads the profile and fills in the proposal.

The work is split into narrow decisions, one short call each, because a 7B model loses
track of a whole warehouse in one reply. It is asked only where the profiler found something
to decide, and every choice is a closed list made from the profile. An earlier version with
open lists dropped all exchange rates as "not real business" and failed the same way after
every repair; `results/practice/first-design.agent.calls.jsonl` has that run. Free text is
left for names.

The input is a profile and, in one arm, the company's written definitions. This module and
everything it imports stay away from the questions, the answers and the hand-made views.
"""

import json
from collections.abc import Awaitable, Callable
from typing import Any

import duckdb
from pydantic import BaseModel, ValidationError

from semlayer.analyst.model import BackendDownError, Model, ModelError
from semlayer.compiler import Layer, money_name
from semlayer.profile import Profile
from semlayer.proposal import (
    NAME,
    Amount,
    Condition,
    Conversion,
    Duration,
    Exclusion,
    KeepLatest,
    Metric,
    MoneyRule,
    Proposal,
    Rollup,
    Synonym,
    TableRules,
)
from semlayer.validate import Problem, build_checked

SYSTEM = """You are a data engineer. You turn messy raw tables into clean views that other people \
can query without mistakes. A profiler has measured the tables. You decide the cleaning rules by \
filling in a form. You do not write SQL.

{definitions}Base every decision on {basis}. Leave a list empty when nothing applies."""
NO_DEFINITIONS = "There are no written definitions. Use the profile and ordinary business sense."


class Call(BaseModel):
    """One exchange with the model, kept so the leakage test can read what it was shown."""

    section: str
    round: int
    system: str
    turns: list[dict[str, str]]
    reply: dict[str, Any] | None
    problems: list[str] = []


class Built(BaseModel):
    proposal: Proposal
    calls: list[Call]
    rounds: int
    first_problems: list[Problem]
    unresolved: list[Problem]


def table_text(profile: Profile, name: str) -> str:
    """One table's profile in words."""
    table = profile.table(name)
    unique = "should be unique by" if table.duplicates else "unique by"
    lines = [f"Table {name}, {table.rows} rows, {unique} {' and '.join(table.key) or 'nothing'}."]
    for c in table.columns:
        line = f"- {c.name} {c.type}: {c.distinct} distinct, {c.nulls} empty"
        if c.values:
            line += ", values " + ", ".join(f"{v} ({n})" for v, n in c.values.items())
        elif not c.name.endswith("_id"):
            line += f", from {c.low} to {c.high}"
        lines.append(line)
    if table.duplicates:
        d = table.duplicates
        lines.append(
            f"Finding: {d.ids_affected} values of {d.key} appear in more than one row. Those rows "
            f"differ in {', '.join([d.latest_by, *d.also_differs])}."
        )
        for column, values in d.vanishing_values.items():
            lines.append(f"Finding: {column} = {', '.join(values)} occurs only in the older rows.")
    for v in profile.variants:
        if v.table == name:
            lines.append(f"Finding: {v.column} value {v.value} ({v.rows} rows): {v.why}.")
    for t in profile.test_rows:
        if t.table == name:
            lines.append(f"Finding: {t.rows} rows where {t.why}.")
    for p in profile.time_pairs:
        if p.table == name:
            lines.append(f"Finding: {p.end} is always later than {p.start}, or empty.")
    return "\n".join(lines)


def _object(**properties: Any) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _choice(options: list[str]) -> dict[str, Any]:
    return {"type": "string", "enum": options}


def _list(items: dict[str, Any], most: int) -> dict[str, Any]:
    return {"type": "array", "items": items, "maxItems": most}


NAMED = {"type": "string", "pattern": NAME, "maxLength": 40}


def conditions(profile: Profile, name: str) -> dict[str, Condition]:
    """Every `column = value` of a table's columns with few values."""
    return {
        f"{c.name} = {v}": Condition(column=c.name, value=v)
        for c in profile.table(name).columns
        for v in c.values
    }


class Builder:
    def __init__(
        self,
        profile: Profile,
        model: Model,
        *,
        definitions: str = "",
        rounds: int = 3,
        repairer: Model | None = None,
    ) -> None:
        """`repairer` answers after a failed check. In the practice run the same settings gave
        the same failing answer three times, so the command line passes a higher temperature."""
        self.profile, self.model, self.rounds = profile, model, rounds
        self.repairer = repairer or model
        self.system = SYSTEM.format(
            definitions=(definitions or NO_DEFINITIONS) + "\n\n",
            basis="the profile and the written definitions" if definitions else "the profile",
        )
        self.calls: list[Call] = []
        self.turns: dict[str, list[dict[str, str]]] = {}
        source = "agent with definitions" if definitions else "agent"
        self.proposal = Proposal(source=source, tables=[])

    # Each step fills in one part of the proposal from one reply.

    async def _table(self, name: str, fix: list[Problem]) -> None:
        table, facts = self.profile.table(name), conditions(self.profile, name)
        odd = [v for v in self.profile.variants if v.table == name]
        flags = [f"{c.name} = true" for c in table.columns if "true" in c.values]
        pairs = {f"{p.start} to {p.end}": p for p in self.profile.time_pairs if p.table == name}
        form: dict[str, Any] = {}
        ask = [f"Decide the cleaning rules for {name}."]
        if table.duplicates:
            times = [c.name for c in table.columns if c.is_time]
            form["keep_latest_by"] = _choice(["keep all rows", *times])
            ask.append(
                "keep_latest_by: if repeated rows are reloads of the same record, the column that "
                "tells which row is newest."
            )
        if flags:
            form["drop_rows_where"] = _list(_choice(flags), len(flags))
            form["drop_linked_rows"] = {"type": "boolean"}
            ask.append(
                "drop_rows_where: flags that mark rows as not real business, which must never be "
                "counted. drop_linked_rows: whether rows in other tables that point at a dropped "
                "row must go too."
            )
        if odd:
            columns = {v.column for v in odd}
            full = [k for k, c in facts.items() if c.column in columns and len(c.value) > 3]
            for v in odd:
                form[f"{v.column} = {v.value}"] = _choice(["leave as it is", *full])
            ask.append(
                "For each odd value, choose the full value it stands for. Leave it only if it has "
                "a meaning of its own."
            )
        if pairs:
            form["durations"] = _list(_object(between=_choice(list(pairs)), name=NAMED), len(pairs))
            ask.append("durations: lengths of time in hours worth having, with a clear name.")
        rules = TableRules(table=name)
        if form:
            prompt = f"{table_text(self.profile, name)}\n\n" + "\n".join(ask)
            reply = await self._ask(f"table:{name}", prompt, _object(**form), fix)
            latest = reply.get("keep_latest_by", "keep all rows")
            if table.duplicates and latest != "keep all rows":
                rules.keep_latest = KeepLatest(key=table.duplicates.key, latest_by=latest)
            linked = bool(reply.get("drop_linked_rows"))
            rules.exclusions = [
                Exclusion(where=facts[w], linked_rows_too=linked)
                for w in dict.fromkeys(reply.get("drop_rows_where", []))
            ]
            for v in odd:
                target = facts.get(reply[f"{v.column} = {v.value}"])
                if target and target.value != v.value:
                    rules.synonyms.append(
                        Synonym(column=v.column, value=v.value, means=target.value)
                    )
            rules.durations = [
                Duration(
                    name=d["name"], start=pairs[d["between"]].start, end=pairs[d["between"]].end
                )
                for d in reply.get("durations", [])
            ]
        self.proposal.tables = [t for t in self.proposal.tables if t.table != name] + [rules]

    async def _money(self, fix: list[Problem]) -> None:
        """Ask only about amounts that sit next to a currency. The rest are an assumption."""
        rates, holders = self.profile.rates, {c.table: c for c in self.profile.currencies}
        mixed = [m for m in self.profile.money if m.currency_from] if rates else []
        options: dict[str, dict[str, Conversion]] = {}
        lines = ["Amounts of money stored in several currencies:"]
        for m in mixed:
            holder = holders[m.currency_from]
            listed = ", ".join(f"{k} ({n})" for k, n in holder.currencies.items())
            lines.append(
                f"- {m.table}.{m.column}, in the currency given by {holder.table}.{holder.column}: "
                f"{listed}"
            )
            options[f"{m.table}.{m.column}"] = {
                f"convert at the rate of {holder.table}.{date}": Conversion(
                    currency_table=holder.table, currency=holder.column, date=date
                )
                for date in holder.dates
            }
        reply: dict[str, Any] = {}
        if mixed and rates:
            lines.append(
                f"{rates.table} has one rate per {rates.currency} and {rates.grain}. {rates.base} "
                "is always 1, so it is the reporting currency.\n\nFor each amount, choose the date "
                "that decides the exchange rate."
            )
            form = {k: _choice(["do not convert", *v]) for k, v in options.items()}
            reply = await self._ask("money", "\n".join(lines), _object(**form), fix)
        self.proposal.money = []
        for m in self.profile.money:
            label = f"{m.table}.{m.column}"
            how = options.get(label, {}).get(reply.get(label, ""))
            self.proposal.money.append(
                MoneyRule(
                    table=m.table,
                    column=m.column,
                    in_cents=m.in_cents,
                    currency="convert" if how else "already_base",
                    conversion=how,
                )
            )

    async def _amounts(self, fix: list[Problem]) -> None:
        """Line amounts: a count of something times its price or cost."""
        options: dict[str, tuple[str, str, str, str]] = {}
        up: dict[str, Rollup] = {}
        money = {(m.table, m.column) for m in self.profile.money}
        for table in self.profile.tables:
            near = [table.name, *(x.parent for x in self.profile.parents(table.name))]
            counts = [
                c.name
                for c in table.columns
                if c.is_number
                and c.type != "DOUBLE"
                and not c.name.endswith("_id")
                and (table.name, c.name) not in money
            ]
            for count in counts:
                for rule in self.proposal.money:
                    if rule.table in near:
                        shown = f"{rule.table}.{money_name(rule, self.profile)}"
                        options[f"{table.name}.{count} x {shown}"] = (
                            *(table.name, count),
                            *(rule.table, rule.column),
                        )
                for link in self.profile.parents(table.name):
                    if any(c.is_time for c in self.profile.table(link.parent).columns):
                        up[link.parent] = Rollup(child=table.name, parent=link.parent)
        self.proposal.amounts, self.proposal.rollups = [], []
        if not options:
            return
        form: dict[str, Any] = {
            "amounts": _list(_object(formula=_choice(list(options)), name=NAMED), len(options))
        }
        base = self.profile.rates.base.lower() if self.profile.rates else "amount"
        prompt = (
            "Possible calculated columns:\n"
            + "\n".join(f"- {o}" for o in options)
            + "\n\namounts: choose the ones a business needs to measure what it earns and what "
            "that costs it. Leave out a second version of the same thing. Name each for its "
            f"business meaning, ending in _{base}."
        )
        if up:
            form["add_up_on"] = _list(_choice(list(up)), len(up))
            prompt += "\nadd_up_on: tables whose rows should carry the totals of their lines."
        reply = await self._ask("amounts", prompt, _object(**form), fix)
        for item in reply["amounts"]:
            owner, count, money_table, column = options[item["formula"]]
            self.proposal.amounts.append(
                Amount(
                    name=item["name"],
                    table=owner,
                    quantity=count,
                    money_table=money_table,
                    money=column,
                )
            )
        if self.proposal.amounts:
            self.proposal.rollups = [up[u] for u in dict.fromkeys(reply.get("add_up_on", []))]

    async def _metrics(self, fix: list[Problem]) -> None:
        self.proposal.metrics = []
        amounts = [a.name for a in self.proposal.amounts]
        if not amounts:
            return
        rollups = [r.parent for r in self.proposal.rollups]
        place = rollups[0] if rollups else self.proposal.amounts[0].table
        table = self.profile.table(place)
        where = self._countable(place)
        formulas: dict[str, tuple[str, str | None, bool]] = {}
        for a in amounts:
            formulas[f"total {a}"] = (a, None, False)
            formulas[f"average {a} per row"] = (a, None, True)
            for b in amounts:
                if a != b:
                    formulas[f"total {a} - {b}"] = (a, b, False)
        lines = [f"{place} has one row per {' and '.join(table.key)}, with {', '.join(amounts)}."]
        for name in dict.fromkeys(c.column for c in where.values()):
            values = [c.value for c in where.values() if c.column == name]
            lines.append(f"- {name} is one of {', '.join(values)}")
        metric = _object(
            formula=_choice(list(formulas)),
            only_where=_choice(["all rows", *where]),
            name={"type": "string", "maxLength": 40},
        )
        prompt = (
            "\n".join(lines) + "\n\nmetrics: define the headline measures of the business, at most "
            "4. For each, choose the formula, then which rows count, then name it."
        )
        reply = await self._ask("metrics", prompt, _object(metrics=_list(metric, 4)), fix)
        for item in reply["metrics"]:
            add, less, average = formulas[item["formula"]]
            self.proposal.metrics.append(
                Metric(
                    name=item["name"] or item["formula"],
                    table=place,
                    add=add,
                    subtract=less,
                    per_row=average,
                    where=where.get(item["only_where"]),
                )
            )

    def _countable(self, place: str) -> dict[str, Condition]:
        """Conditions a measure can use: the table's own columns and those its view gets from
        parents, without values that disappear with old loads or flags that are already dropped."""
        found: dict[str, Condition] = {}
        taken: set[str] = {"name"}  # the compiler renames these when it copies them down
        for name in [place, *(link.parent for link in self.profile.parents(place))]:
            table = self.profile.table(name)
            gone = table.duplicates.vanishing_values if table.duplicates else {}
            dropped = {e.where.column for e in self.proposal.rules_for(name).exclusions}
            for label, c in conditions(self.profile, name).items():
                if c.column not in taken | dropped and c.value not in gone.get(c.column, []):
                    found[label] = c
            taken |= set(table.names)
        return found

    async def _ask(
        self, section: str, prompt: str, schema: dict[str, Any], fix: list[Problem]
    ) -> dict[str, Any]:
        turns = self.turns.setdefault(section, [])
        if fix:
            listed = "\n".join(f"- {p}" for p in fix)
            turns.append(
                {
                    "role": "user",
                    "content": f"The checks failed:\n{listed}\nFill the form again and change "
                    "the answers that caused this.",
                }
            )
        else:
            turns[:] = [{"role": "user", "content": prompt}]
        call = Call(
            section=section,
            round=sum(c.section == section for c in self.calls),
            system=self.system,
            turns=list(turns),
            reply=None,
            problems=[str(p) for p in fix],
        )
        self.calls.append(call)
        model = self.repairer if fix else self.model
        call.reply = await model.complete(self.system, turns, schema)
        turns.append({"role": "assistant", "content": json.dumps(call.reply)})
        return call.reply

    async def _step(self, section: str, fix: list[Problem]) -> list[Problem]:
        """Run one step. A reply that does not fit the form is a problem like any other."""
        steps: dict[str, Callable[[list[Problem]], Awaitable[None]]] = {
            "money": self._money,
            "amounts": self._amounts,
            "metrics": self._metrics,
        }
        try:
            if section.startswith("table:"):
                await self._table(section.removeprefix("table:"), fix)
            else:
                await steps[section](fix)
        except BackendDownError:
            raise
        except (ModelError, ValidationError, KeyError) as error:
            message = str(error).splitlines()[0]
            return [Problem(code="BAD_REPLY", section=section, message=message)]
        return []

    async def build(self, con: duckdb.DuckDBPyConnection) -> Built:
        order = [f"table:{t.name}" for t in self.profile.tables] + ["money", "amounts", "metrics"]
        bad: list[Problem] = []
        for section in order:
            bad += await self._step(section, [])
        _, problems = self._check(con, bad)
        first, used = problems, 0
        while problems and used < self.rounds:
            used += 1
            bad = []
            asked = [s for s in order if any(p.section == s for p in problems)]
            for section in asked:
                bad += await self._step(section, [p for p in problems if p.section == section])
            if any(s in asked for s in ("money", "amounts")) and "metrics" not in asked:
                bad += await self._step("metrics", [])
            _, problems = self._check(con, bad)
        unresolved = list(problems)
        while problems:
            before = self.proposal.model_dump_json()
            self._give_up(problems)
            if self.proposal.model_dump_json() == before:
                break
            _, problems = self._check(con, [])
        return Built(
            proposal=self.proposal,
            calls=self.calls,
            rounds=used,
            first_problems=first,
            unresolved=unresolved,
        )

    def _check(
        self, con: duckdb.DuckDBPyConnection, bad: list[Problem]
    ) -> tuple[Layer | None, list[Problem]]:
        layer, problems = build_checked(con, self.profile, self.proposal)
        return layer, bad + problems

    def _give_up(self, problems: list[Problem]) -> None:
        """Remove what still fails, so the views at least load. The report lists it as open."""
        for problem in problems:
            section = problem.section
            if section == "metrics":
                self.proposal.metrics = []
            elif section == "amounts":
                self.proposal.amounts, self.proposal.rollups = [], []
                self.proposal.metrics = []
            elif section == "money":
                self._leave_unconverted()
            elif problem.code in ("UNKNOWN_SPELLING", "DROPS_MOST_ROWS", "NAME_TAKEN"):
                rules = self.proposal.rules_for(section.removeprefix("table:"))
                values = self.profile.table(rules.table)
                rules.synonyms = [
                    s
                    for s in rules.synonyms
                    if s.means in values.column(s.column).values
                    and s.means not in {o.value for o in rules.synonyms}
                ]
                if problem.code != "UNKNOWN_SPELLING":
                    rules.exclusions, rules.durations = [], []

    def _leave_unconverted(self) -> None:
        """Keep mixed-currency columns as they are, and drop every total that relied on them."""
        mixed = {(m.table, m.column) for m in self.profile.money if m.currency_from}
        self.proposal.money = [
            MoneyRule(
                table=m.table,
                column=m.column,
                in_cents=m.in_cents,
                currency="leave" if m.currency_from else "already_base",
            )
            for m in self.profile.money
        ]
        kept = [a for a in self.proposal.amounts if (a.money_table, a.money) not in mixed]
        names, children = {a.name for a in kept}, {a.table for a in kept}
        self.proposal.amounts = kept
        self.proposal.rollups = [r for r in self.proposal.rollups if r.child in children]
        self.proposal.metrics = [
            m
            for m in self.proposal.metrics
            if m.add in names and (m.subtract is None or m.subtract in names)
        ]
