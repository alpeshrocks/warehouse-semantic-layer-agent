"""Compare a built layer with the hand-made views, rule by rule and column by column.

Forty-two questions is a small sample and mixes the layer's quality with the analyst's.
This looks at the data in the views instead. It runs after building, on the measuring
side only: nothing here is reachable from the builder.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Literal

import duckdb
from pydantic import BaseModel

from semlayer.compiler import metric_sql
from semlayer.handmade import build_handmade
from semlayer.layers import load_layer, open_layer
from semlayer.profiler import q
from semlayer.proposal import Metric, Proposal
from semlayer.validate import number

Con = duckdb.DuckDBPyConnection
Verdict = Literal["recovered", "missed", "wrong"]
# What it takes to know a rule. Only the first two can be read off the tables.
Basis = Literal["measured", "convention", "outside knowledge", "policy"]
NEAR = 0.001  # the same tolerance the question grader uses
PAIRS = {  # hand-made view, built view, key
    "customers": ("customers", ["customer_id"]),
    "orders": ("orders", ["order_id"]),
    "order_lines": ("order_items", ["order_id", "product_id"]),
    "tickets": ("tickets", ["ticket_id"]),
}


class RuleResult(BaseModel):
    rule: str
    verdict: Verdict
    detail: str
    basis: Basis


class ColumnResult(BaseModel):
    view: str
    column: str
    best: str
    agreement: float


class Comparison(BaseModel):
    arm: str
    rules: list[RuleResult]
    columns: list[ColumnResult]

    def count(self, verdict: Verdict) -> int:
        return sum(r.verdict == verdict for r in self.rules)

    @property
    def exact_columns(self) -> int:
        return sum(c.agreement == 1.0 for c in self.columns)


def compare(arm: str, saved: Path, data: Path) -> Comparison:
    built, gold = data / f"compare-{arm}.duckdb", data / f"compare-gold-{arm}.duckdb"
    open_layer(saved, built)
    build_handmade(gold)
    con = duckdb.connect(str(built))
    con.execute(f"ATTACH '{gold}' AS gold (READ_ONLY)")
    con.execute(
        "CREATE TEMP TABLE gold_order_lines AS SELECT p.product_id, l.* "
        "FROM gold.analytics.order_lines l JOIN main.raw_products p ON p.name = l.product"
    )
    for name in {b for b, _ in PAIRS.values()}:  # copied once, because views are recomputed
        con.execute(f"CREATE TEMP TABLE {q('built_' + name)} AS SELECT * FROM analytics.{q(name)}")
    try:
        columns = _columns(con)
        proposal = load_layer(saved).proposal
        rules = [
            *_rows(con),
            *_spellings(con),
            *_amounts(con, columns, proposal),
            *_metrics(con, proposal),
        ]
        return Comparison(arm=arm, rules=rules, columns=columns)
    finally:
        con.close()


def _gold(view: str) -> str:
    return "gold_order_lines" if view == "order_lines" else f"gold.analytics.{q(view)}"


def _columns(con: Con) -> list[ColumnResult]:
    """For each hand-made column, the built column whose values agree on the most rows."""
    found = []
    for view, (built, key) in PAIRS.items():
        ours = f"{q('built_' + built)}"
        wanted, offered = _kinds(con, _gold(view)), _kinds(con, ours)
        pairs = [
            (w, o, same)
            for w in wanted
            if w not in key
            for o in offered
            if (same := _same(f"g.{q(w)}", wanted[w], f"b.{q(o)}", offered[o]))
        ]
        on = " AND ".join(f"g.{q(k)} = b.{q(k)}" for k in key)
        counted = con.execute(
            f"SELECT count(*), {', '.join(f'count(*) FILTER ({same})' for _, _, same in pairs)} "
            f"FROM {_gold(view)} g LEFT JOIN {ours} b ON {on}"
        ).fetchone()
        assert counted is not None
        best = {w: ("none", 0) for w in wanted if w not in key}
        for (w, o, _), hits in zip(pairs, counted[1:], strict=True):
            if hits > best[w][1]:
                best[w] = (o, hits)
        for w, (o, hits) in best.items():
            share = round(hits / counted[0], 4)
            found.append(ColumnResult(view=view, column=w, best=o, agreement=share))
    return found


def _kinds(con: Con, table: str) -> dict[str, str]:
    return {str(name): str(kind) for name, kind, *_ in con.execute(f"DESCRIBE {table}").fetchall()}


def _same(want: str, want_kind: str, got: str, got_kind: str) -> str:
    """SQL that says whether two values agree, or nothing when the types never could."""
    numeric, times = {"INTEGER", "BIGINT", "HUGEINT", "DOUBLE"}, {"DATE", "TIMESTAMP"}
    if {want_kind, got_kind} <= numeric:
        test = f"abs({want} - {got}) <= {NEAR} * abs({want}) + 1e-9"
    elif want_kind == got_kind or {want_kind, got_kind} <= times:
        test = f"{want} = {got}"
    else:
        return ""
    return f"coalesce({test}, {want} IS NULL AND {got} IS NULL AND b.rowid IS NOT NULL)"


def _judge(rule: str, left: int, total: int, lost: int, what: str) -> RuleResult:
    """Rows that should be gone and are still there, and good rows that went with them."""
    verdict: Verdict = "wrong" if lost else ("missed" if left else "recovered")
    detail = f"{left} of {total} {what} still there" if left else f"all {total} {what} removed"
    if lost:
        detail += f"; {lost} good rows lost"
    return RuleResult(rule=rule, verdict=verdict, detail=detail, basis="convention")


def _rows(con: Con) -> list[RuleResult]:
    def count(sql: str) -> int:
        return int(number(con, sql))

    extra = count("SELECT count(*) - count(DISTINCT order_id) FROM analytics.orders")
    loads = count("SELECT count(*) - count(DISTINCT order_id) FROM main.raw_orders")
    found = [
        RuleResult(
            rule="Each order appears once",
            verdict="missed" if extra else "recovered",
            detail=f"{extra} repeated rows ({loads} in the raw table)",
            basis="measured",
        )
    ]
    stale = count(
        "SELECT count(*) FROM gold.analytics.orders g JOIN analytics.orders b USING (order_id) "
        "WHERE g.status <> b.status"
    )
    found.append(
        RuleResult(
            rule="The latest load of an order wins",
            verdict="recovered" if not stale else ("missed" if extra else "wrong"),
            detail=f"{stale} orders have an out-of-date status row",
            basis="measured",
        )
    )
    test = "SELECT customer_id FROM main.raw_customers WHERE is_test"
    for view, key in (
        ("customers", "customer_id"),
        ("orders", "order_id"),
        ("tickets", "ticket_id"),
    ):
        left = count(f"SELECT count(*) FROM analytics.{view} WHERE customer_id IN ({test})")
        total = count(
            f"SELECT count(DISTINCT {key}) FROM main.raw_{view} WHERE customer_id IN ({test})"
        )
        lost = count(
            f"SELECT count(*) FROM gold.analytics.{view} WHERE {key} NOT IN "
            f"(SELECT {key} FROM analytics.{view})"
        )
        label = "Test customers are left out"
        label += "" if view == "customers" else f" of {view}"
        found.append(_judge(label, left, total, lost, "test rows"))
    return found


def _spellings(con: Con) -> list[RuleResult]:
    found = []
    for code, name in con.execute(
        "SELECT DISTINCT r.country, g.country FROM main.raw_customers r "
        "JOIN gold.analytics.customers g USING (customer_id) "
        "WHERE r.country <> g.country ORDER BY 1"
    ).fetchall():
        shown = con.execute(
            "SELECT DISTINCT b.country FROM main.raw_customers r JOIN analytics.customers b "
            "USING (customer_id) WHERE r.country = ?",
            [code],
        ).fetchall()
        values = sorted(str(v) for (v,) in shown)
        verdict: Verdict = "recovered" if values == [name] else "wrong"
        if values == [code]:
            verdict = "missed"
        found.append(
            RuleResult(
                rule=f"{code} means {name}",
                verdict=verdict,
                detail=f"shown as {', '.join(values)}",
                basis="outside knowledge",
            )
        )
    return found


def _amounts(con: Con, columns: list[ColumnResult], proposal: Proposal) -> list[RuleResult]:
    """Wrong means the layer offers a figure for this that differs. Missed means it has none."""
    best = {(c.view, c.column): c for c in columns}
    local = number(
        con,
        "SELECT sum(i.quantity * i.unit_price_cents) / 100.0 FROM main.raw_order_items i "
        "JOIN gold.analytics.orders USING (order_id)",
    )
    found = []
    shapes: tuple[tuple[str, str, str, Basis], ...] = (
        (
            "Line revenue in dollars, at the order month's rate",
            "order_lines",
            "revenue_usd",
            "convention",
        ),
        ("Line cost is in dollars already", "order_lines", "cost_usd", "policy"),
        ("Order totals of revenue", "orders", "revenue_usd", "convention"),
        ("Order totals of cost", "orders", "cost_usd", "policy"),
        ("Hours to close a ticket", "tickets", "hours_to_close", "measured"),
    )
    for rule, view, column, basis in shapes:
        match = best[view, column]
        verdict: Verdict = "recovered" if match.agreement == 1.0 else "missed"
        detail = f"{match.best} agrees on {match.agreement:.1%} of rows"
        if match.agreement < 0.5:
            detail = "no column comes close"
        elif verdict == "missed" and match.best in {a.name for a in proposal.amounts}:
            verdict = "wrong"
        if verdict == "missed" and column == "revenue_usd":
            built = PAIRS[view][0]
            for name in _numbers(con, built):
                total = number(con, f"SELECT sum({q(name)}) FROM analytics.{q(built)}")
                if name.endswith("_usd") and abs(total - local) <= NEAR * local:
                    verdict, detail = "wrong", f"{name} adds three currencies as if they were one"
        found.append(RuleResult(rule=rule, verdict=verdict, detail=detail, basis=basis))
    return found


def _numbers(con: Con, view: str) -> list[str]:
    found = con.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'analytics' "
        "AND table_name = ? AND data_type = 'DOUBLE' AND table_catalog = current_database()",
        [view],
    ).fetchall()
    return [str(name) for (name,) in found]


def _metrics(con: Con, proposal: Proposal) -> list[RuleResult]:
    """A definition counts as recovered when it returns the hand-made value, whatever its name."""
    orders, done = "FROM gold.analytics.orders", "WHERE status = 'completed'"
    costs = {a.name for a in proposal.amounts if a.money == "cost_cents"}
    values = {m.name: number(con, metric_sql(m)) for m in proposal.metrics}
    found = []
    shapes: tuple[tuple[str, str, Callable[[Metric], bool]], ...] = (
        ("Revenue counts completed orders only", "sum(revenue_usd)", lambda m: not m.subtract),
        (
            "Profit is revenue minus cost on completed orders",
            "sum(revenue_usd - cost_usd)",
            lambda m: bool(m.subtract),
        ),
        (
            "Average order value is per completed order",
            "sum(revenue_usd) / count(*)",
            lambda m: m.per_row and not m.subtract and m.add not in costs,
        ),
    )
    for rule, formula, matches in shapes:
        want = number(con, f"SELECT {formula} {orders} {done}")
        tried = {m.name: values[m.name] for m in proposal.metrics if matches(m)}
        hit = [n for n, v in values.items() if abs(v - want) <= NEAR * abs(want)]
        verdict: Verdict = "recovered" if hit else ("wrong" if tried else "missed")
        listed = ", ".join(f"{n} = {v:,.2f}" for n, v in tried.items()) or "not defined"
        found.append(
            RuleResult(
                rule=rule,
                verdict=verdict,
                detail=f"{hit[0] if hit else listed}; hand-made value {want:,.2f}",
                basis="policy",
            )
        )
    return found
