"""The baseline: turn a profile into a proposal with fixed rules and no model.

It is written to be as strong as fixed rules can be. It acts on every finding, spreads
exclusions to linked tables and uses the first business date for exchange rates. What it
cannot do is name things for their meaning or know a policy, so it defines no metrics.
"""

from semlayer.compiler import money_name
from semlayer.profile import Profile
from semlayer.proposal import (
    Amount,
    Condition,
    Conversion,
    Duration,
    Exclusion,
    KeepLatest,
    MoneyRule,
    Proposal,
    Rollup,
    Synonym,
    TableRules,
)

QUANTITY = ("quantity", "qty", "units", "hours", "count")


def propose(profile: Profile) -> Proposal:
    tables = []
    for table in profile.tables:
        rules = TableRules(table=table.name)
        if table.duplicates:
            rules.keep_latest = KeepLatest(
                key=table.duplicates.key, latest_by=table.duplicates.latest_by
            )
        rules.exclusions = [
            Exclusion(where=Condition(column=t.column, value=t.value), linked_rows_too=True)
            for t in profile.test_rows
            if t.table == table.name and t.value
        ]
        rules.synonyms = [
            Synonym(column=v.column, value=v.value, means=v.means)
            for v in profile.variants
            if v.table == table.name and v.means
        ]
        rules.durations = [
            Duration(
                name=f"hours_{p.start.removesuffix('_at')}_to_{p.end.removesuffix('_at')}",
                start=p.start,
                end=p.end,
            )
            for p in profile.time_pairs
            if p.table == table.name
        ]
        tables.append(rules)
    proposal = Proposal(source="profile", tables=tables, money=money_rules(profile))
    _amounts(profile, proposal)
    return proposal


def money_rules(profile: Profile) -> list[MoneyRule]:
    holders = {c.table: c for c in profile.currencies}
    rules = []
    for money in profile.money:
        rule = MoneyRule(
            table=money.table, column=money.column, in_cents=money.in_cents, currency="already_base"
        )
        if money.currency_from and profile.rates:
            holder = holders[money.currency_from]
            table = profile.table(holder.table)
            loaded = table.duplicates.latest_by if table.duplicates else ""
            dates = [d for d in holder.dates if d != loaded]
            if dates:
                rule.currency = "convert"
                rule.conversion = Conversion(
                    currency_table=holder.table, currency=holder.column, date=dates[0]
                )
        rules.append(rule)
    return rules


def _amounts(profile: Profile, proposal: Proposal) -> None:
    for table in profile.tables:
        quantity = next((c.name for c in table.columns if c.name in QUANTITY), None)
        if quantity is None:
            continue
        near = [table.name, *(link.parent for link in profile.parents(table.name))]
        for rule in proposal.money:
            if rule.table in near:
                proposal.amounts.append(
                    Amount(
                        name=f"total_{money_name(rule, profile)}",
                        table=table.name,
                        quantity=quantity,
                        money_table=rule.table,
                        money=rule.column,
                    )
                )
        for link in profile.parents(table.name):
            parent = profile.table(link.parent)
            has_amounts = any(a.table == table.name for a in proposal.amounts)
            if has_amounts and any(c.is_time for c in parent.columns):
                proposal.rollups.append(Rollup(child=table.name, parent=parent.name))
