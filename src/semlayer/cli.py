"""Command line entry point."""

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

from semlayer import practice
from semlayer.analyst.model import Model, Ollama
from semlayer.arms import ARMS, run_arm
from semlayer.builder import Builder
from semlayer.compare import Comparison, compare
from semlayer.compiler import Compiler, install, view_name, write_notes
from semlayer.definitions import WRITTEN
from semlayer.heuristics import propose
from semlayer.layers import WAREHOUSES, SavedLayer, load_layer, raw_warehouse
from semlayer.review import reject, render, rules
from semlayer.validate import build_checked

BUILT = ["profile", "agent", "agent-defs"]
DEFINITIONS = {"shop": WRITTEN, "practice": practice.DEFINITIONS}
DATA = Path(".data")


def save(path: Path, layer: SavedLayer) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(layer.model_dump_json(indent=1) + "\n")


def build(args: argparse.Namespace) -> int:
    out = Path(args.out)
    con, found = raw_warehouse(args.warehouse, DATA / f"build-{args.warehouse}-{args.arm}.duckdb")
    out.mkdir(parents=True, exist_ok=True)
    (out / "findings.json").write_text(found.model_dump_json(indent=1) + "\n")
    if args.arm == "profile":
        proposal = propose(found)
        _, problems = build_checked(con, found, proposal)
        layer = SavedLayer(
            warehouse=args.warehouse, model="none", proposal=proposal, unresolved=problems
        )
    else:
        told = DEFINITIONS[args.warehouse] if args.arm == "agent-defs" else ""
        model: Model = Ollama(args.model, seed=args.seed, temperature=args.temperature)
        again: Model = Ollama(args.model, seed=args.seed + 1, temperature=0.7)
        built = asyncio.run(Builder(found, model, definitions=told, repairer=again).build(con))
        with (out / f"{args.arm}.calls.jsonl").open("w") as handle:
            for call in built.calls:
                handle.write(call.model_dump_json() + "\n")
        layer = SavedLayer(
            warehouse=args.warehouse,
            model=args.model,
            proposal=built.proposal,
            model_calls=len(built.calls),
            repair_rounds=built.rounds,
            first_problems=built.first_problems,
            unresolved=built.unresolved,
        )
    con.close()
    save(out / f"{args.arm}.json", layer)
    print(
        f"{args.arm}: {layer.model_calls} model calls, {layer.repair_rounds} repair rounds, "
        f"{len(layer.first_problems)} problems at first, {len(layer.unresolved)} left"
    )
    return review(args)


def review(args: argparse.Namespace) -> int:
    out = Path(args.out)
    layer = load_layer(out / f"{args.arm}.json")
    con, found = raw_warehouse(layer.warehouse, DATA / f"review-{args.arm}.duckdb")
    install(con, Compiler(found, layer.proposal).compile())
    name = args.arm
    if args.reject:
        listed = rules(con, found, layer.proposal)
        unknown = set(args.reject) - {r.id for r in listed}
        if unknown:
            print(f"no such rule: {', '.join(sorted(unknown))}", file=sys.stderr)
            return 1
        layer.proposal = reject(listed, layer.proposal, args.reject)
        _, layer.unresolved = build_checked(con, found, layer.proposal)
        name = f"{args.arm}-approved"
        save(out / f"{name}.json", layer)
    compiled = Compiler(found, layer.proposal).compile()
    install(con, compiled)
    page = render(con, found, layer, f"{name} layer on the {layer.warehouse} warehouse")
    (out / f"{name}.review.md").write_text(page)
    notes = write_notes(con, found, layer.proposal, compiled)
    sql = ";\n\n".join(compiled.statements) + ";\n"
    (out / f"{name}.sql").write_text(
        "-- Compiled from the proposal. Do not edit.\n\n" + sql + "\n/*\n" + notes + "\n*/\n"
    )
    con.close()
    print(f"wrote {out / f'{name}.review.md'}")
    return 0


def compared(args: argparse.Namespace) -> int:
    layers, results = Path(args.out), []
    for arm in BUILT:
        if (layers / f"{arm}.json").exists():
            result: Comparison = compare(arm, layers / f"{arm}.json", DATA)
            results.append(result.model_dump())
            print(
                f"{arm}: {result.count('recovered')} recovered, {result.count('missed')} missed, "
                f"{result.count('wrong')} wrong of {len(result.rules)} rules; "
                f"{result.exact_columns} of {len(result.columns)} columns exact"
            )
    (layers.parent / "comparison.json").write_text(json.dumps(results, indent=1) + "\n")
    return 0


def evaluate(args: argparse.Namespace) -> int:
    model = Ollama(args.model, seed=args.seed, temperature=args.temperature)
    left = asyncio.run(
        run_arm(
            args.arm,
            model,
            questions=Path("evals/questions.json"),
            out=Path(args.rows),
            layers=Path(args.out),
            data=DATA,
            minutes=args.minutes,
            say=lambda line: print(line, flush=True),
        )
    )
    print(f"{left} questions left")
    return 0


def demo(args: argparse.Namespace) -> int:
    """No model needed: profile, fixed rules, checks, review page and one repaired mistake."""
    con, found = raw_warehouse("shop", DATA / "demo.duckdb")
    print("What the profiler found in the raw tables")
    for table in found.tables:
        if table.duplicates:
            d = table.duplicates
            print(f"  {table.name}: {d.extra_rows} repeated loads, newest by {d.latest_by}")
    for variant in found.variants:
        print(f"  {variant.table}.{variant.column} {variant.value}: {variant.why}")
    for mixed in found.currencies:
        print(f"  {mixed.table}.{mixed.column}: {', '.join(mixed.currencies)}")
    for test in found.test_rows:
        print(f"  {test.table}: {test.rows} rows where {test.why}")
    proposal = propose(found)
    broken = proposal.model_copy(deep=True)
    broken.rules_for("raw_orders").keep_latest = None
    _, problems = build_checked(con, found, broken)
    print("\nThe checks when the duplicate rule is left out")
    for problem in problems:
        print(f"  [{problem.section}] {problem}")
    layer, problems = build_checked(con, found, proposal)
    assert layer is not None
    print(f"\nThe full rule set: {len(problems)} problems")
    for view in layer.order:
        row = con.execute(f"SELECT count(*) FROM analytics.{view_name(view)}").fetchone()
        print(f"  analytics.{view}: {row[0] if row else 0} rows")
    saved = SavedLayer(warehouse="shop", model="none", proposal=proposal)
    print("\n" + render(con, found, saved, "fixed rules, no model"))
    con.close()
    return 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="semlayer", description=__doc__)
    root.add_argument("--model", default="qwen2.5-coder")
    root.add_argument("--seed", type=int, default=0)
    commands = root.add_subparsers(dest="command", required=True)
    p = commands.add_parser("build", help="propose, check and save a layer")
    p.add_argument("arm", choices=BUILT)
    p.add_argument("--warehouse", choices=list(WAREHOUSES), default="shop")
    p.add_argument("--temperature", type=float, default=0.0)
    p.add_argument("--out", default="results/layers")
    p.set_defaults(run=build, reject=[])
    p = commands.add_parser("review", help="write the review page, optionally without some rules")
    p.add_argument("arm", choices=BUILT)
    p.add_argument("--reject", nargs="*", default=[], metavar="RULE")
    p.add_argument("--out", default="results/layers")
    p.set_defaults(run=review)
    p = commands.add_parser("compare", help="measure built layers against the hand-made views")
    p.add_argument("--out", default="results/layers")
    p.set_defaults(run=compared)
    p = commands.add_parser("eval", help="answer the questions with one arm; resumes")
    p.add_argument("arm", choices=list(ARMS))
    p.add_argument("--minutes", type=float, default=7.0)
    p.add_argument("--temperature", type=float, default=0.2)
    p.add_argument("--rows", default="results/arms", help="folder the answers are appended to")
    p.add_argument("--out", default="results/layers")
    p.set_defaults(run=evaluate)
    p = commands.add_parser("demo", help="the pipeline without a model")
    p.set_defaults(run=demo)
    return root


def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    args = parser().parse_args()
    DATA.mkdir(exist_ok=True)
    sys.exit(args.run(args))
