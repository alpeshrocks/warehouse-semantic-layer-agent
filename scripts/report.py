"""Rebuild results/RESULTS.md and the README tables from the raw rows. Runs no model."""

import json
from pathlib import Path

from semlayer.arms import ARMS, finished
from semlayer.compare import Comparison
from semlayer.evaluate import Score, summarise
from semlayer.layers import load_layer
from semlayer.stats import gap_closed, paired

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
KINDS = ["total", "breakdown", "trend", "ranking", "multi_step", "unanswerable"]
MARK = {"recovered": "yes", "missed": "missed", "wrong": "WRONG"}


def table(rows: list[list[str]]) -> str:
    head, *body = rows
    return "\n".join("| " + " | ".join(r) + " |" for r in [head, ["---"] * len(head), *body])


def percent(value: float) -> str:
    return f"{100 * value:.0f}%"


def main() -> None:
    scores = {arm: finished(RESULTS / "arms" / f"{arm}.jsonl") for arm in ARMS}
    whole = {arm: s for arm, s in scores.items() if len(s) == 42}
    hits = {arm: {x.id: x.correct for x in s} for arm, s in whole.items()}
    compared = [
        Comparison.model_validate(c) for c in json.loads((RESULTS / "comparison.json").read_text())
    ]
    recovered = {c.arm: f"{c.count('recovered')} of {len(c.rules)}" for c in compared}
    accuracy, rules = accuracy_table(whole, hits, recovered), rule_table(compared)
    parts = [
        "# Results",
        "Written by `make report` from the rows in `results/arms`, `results/layers` and "
        "`results/comparison.json`.",
        "## Questions answered",
        accuracy,
        "## By kind of question",
        kind_table(whole),
        "## Arm against arm, question by question",
        pair_table(hits),
        "No correction is made for looking at six pairs.",
        "## Two checks on the stored answers",
        "Both were thought of after seeing the results. Neither runs a model.",
        recheck_tables(),
        "## Rules in the built layers, checked against the hand-made views",
        rules,
        "### What each layer does instead",
        *(rule_details(c) for c in compared),
        "## Columns of the hand-made views",
        column_table(compared),
        "## How the layers were built",
        build_table(),
        "## Every miss",
        "\n".join(
            f"- {ARMS[arm]}, {x.id}: {x.note}"
            for arm, s in whole.items()
            for x in s
            if not x.correct
        ),
    ]
    (RESULTS / "RESULTS.md").write_text("\n\n".join(parts) + "\n")
    readme = (ROOT / "README.md").read_text()
    for name, body in (("results", accuracy), ("rules", rules)):
        begin, end = f"<!-- {name}:begin -->\n", f"<!-- {name}:end -->"
        if begin not in readme or end not in readme:
            raise SystemExit(f"README.md has no {name} section to fill")
        before, _, rest = readme.partition(begin)
        readme = before + begin + body + "\n" + end + rest.partition(end)[2]
    (ROOT / "README.md").write_text(readme)


def accuracy_table(
    whole: dict[str, list[Score]], hits: dict[str, dict[str, bool]], rules: dict[str, str]
) -> str:
    rows = [
        ["What the analyst was given", "Correct", "95% interval", "Gap closed", "Rules recovered"]
    ]
    for arm, label in ARMS.items():
        if arm not in whole:
            rows.append([label, "not yet run", "", "", ""])
            continue
        s = summarise(whole[arm])
        closed = ""
        if arm not in ("raw", "handmade") and {"raw", "handmade"} <= set(hits):
            point, low, high = gap_closed(hits["raw"], hits[arm], hits["handmade"])
            closed = f"{percent(point)} ({percent(low)} to {percent(high)})"
        rows.append(
            [
                label,
                f"{s['correct']} of {s['answers']}",
                f"{percent(s['ci95'][0])} to {percent(s['ci95'][1])}",
                closed,
                rules.get(arm, "all 18, by definition" if arm == "handmade" else ""),
            ]
        )
    return table(rows)


def kind_table(whole: dict[str, list[Score]]) -> str:
    rows = [["What the analyst was given", *(k.replace("_", " ") for k in KINDS)]]
    for arm, s in whole.items():
        kinds = summarise(s)["by_kind"]
        rows.append([ARMS[arm], *(f"{kinds[k][0]}/{kinds[k][1]}" for k in KINDS)])
    return table(rows)


def pair_table(hits: dict[str, dict[str, bool]]) -> str:
    rows = [["First", "Second", "Only first right", "Only second right", "Exact sign test p"]]
    for a, b in (
        ("raw", "profile"),
        ("profile", "agent"),
        ("profile", "agent-defs"),
        ("agent", "agent-defs"),
        ("agent-defs", "handmade"),
        ("profile", "handmade"),
    ):
        if a in hits and b in hits:
            first, second, p = paired(hits[a], hits[b])
            rows.append(
                [ARMS[a], ARMS[b], str(first), str(second), "<0.001" if p < 0.001 else f"{p:.3f}"]
            )
    return table(rows)


def recheck_tables() -> str:
    found = json.loads((RESULTS / "recheck.json").read_text())
    rows = [["What the analyst was given", "Correct within 0.1%", "Correct within 0.0001%"]]
    rows += [[ARMS[a], str(s["usual"]), str(s["strict"])] for a, s in found["strict"].items()]
    fixed = [["If linked test rows had been dropped too", *rows[0][1:], "Rules recovered"]]
    fixed += [
        [ARMS[c["arm"]], str(c["usual"]), str(c["strict"]), f"{c['rules']} of 18"]
        for c in found["corrected"]
    ]
    return table(rows) + "\n\n" + table(fixed)


def rule_table(compared: list[Comparison]) -> str:
    rows = [
        ["Rule in the hand-made views", "How it can be known", *(ARMS[c.arm] for c in compared)]
    ]
    for i, rule in enumerate(compared[0].rules):
        rows.append([rule.rule, rule.basis, *(MARK[c.rules[i].verdict] for c in compared)])
    total = [f"{c.count('recovered')} of {len(c.rules)}" for c in compared]
    return table([*rows, ["**Recovered**", "", *(f"**{t}**" for t in total)]])


def rule_details(comparison: Comparison) -> str:
    lines = [
        f"- {r.rule}: {r.verdict}. {r.detail}."
        for r in comparison.rules
        if r.verdict != "recovered"
    ]
    return f"**{ARMS[comparison.arm]}**\n\n" + ("\n".join(lines) or "- Nothing missed.")


def column_table(compared: list[Comparison]) -> str:
    rows = [["Hand-made column", *(ARMS[c.arm] for c in compared)]]
    for i, column in enumerate(compared[0].columns):
        shown = [f"{c.columns[i].best} ({c.columns[i].agreement:.1%})" for c in compared]
        rows.append([f"{column.view}.{column.column}", *shown])
    exact = [f"{c.exact_columns} of {len(c.columns)}" for c in compared]
    return table([*rows, ["**Exact match on every row**", *exact]])


def build_table() -> str:
    rows = [["Layer", "Model calls", "Repair rounds", "Problems at first", "Left at the end"]]
    for arm in ("profile", "agent", "agent-defs"):
        path = RESULTS / "layers" / f"{arm}.json"
        if path.exists():
            s = load_layer(path)
            codes = ", ".join(p.code for p in s.first_problems) or "none"
            left = ", ".join(p.code for p in s.unresolved) or "none"
            rows.append([ARMS[arm], str(s.model_calls), str(s.repair_rounds), codes, left])
    return table(rows)


if __name__ == "__main__":
    main()
