"""Run the benchmark.

    python -m change_order.run faults
    python -m change_order.run quality                      # scripted agents, free
    python -m change_order.run quality --model sonnet --cases 30 --repeats 3
    python -m change_order.run show 7                       # look at one case

Run it from the ``benchmarks`` folder.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .arms import ARMS, run_arm, supports
from .cases import Case, make_case, make_cases
from .faults import Kit, TodayKit, run_checks
from .scoring import Score, score, summarize
from .swarm_kit import SwarmKit
from .workers import ClaudeCLI, ModelError, ModelWorker, Scripted

MARKS = json.loads((Path(__file__).parent / "pass_marks.json").read_text())


def kits() -> dict[str, Kit]:
    return {"today": TodayKit(), "swarm": SwarmKit()}


def verdicts(summaries: dict[str, dict[str, Any]], repeats: int) -> list[dict[str, Any]]:
    """Hold the summaries against the pass marks. ``None`` means not enough data."""

    def value(arm: str, metric: str) -> float | None:
        summary = summaries.get(arm)
        if summary is None:
            return None
        if metric == "solved_rate":
            return summary["solved"] / summary["cases"]
        if metric == "cost_per_case":
            return summary["cost_usd"] / summary["cases"]
        return summary[metric]

    need = MARKS["quality"]["minimumRun"]
    results = []
    for mark in MARKS["quality"]["marks"]:
        mine = value(mark["arm"], mark["metric"])
        against = mark.get("beats") or mark.get("versus")
        other = value(against, mark["metric"]) if against else 0.0
        passed: bool | None = None
        if mine is not None and other is not None:
            if "atMostTimes" in mark:
                passed = mine <= mark["atMostTimes"] * other
            elif "atMost" in mark:
                passed = mine <= mark["atMost"]
            else:
                passed = mine - other >= mark.get("by", mark.get("atLeast")) - 1e-9
        cases = summaries.get(mark["arm"], {}).get("cases", 0)
        enough = repeats >= need["repeats"] and cases >= need["cases"] * need["repeats"]
        results.append({**mark, "passed": passed, "enoughData": enough})
    return results


def read_log(path: Path | None, worker: str) -> dict[tuple[str, str, int], Score]:
    """Runs already made. Interrupted ones are left out, so they are made again."""
    done = {}
    for line in path.read_text().splitlines() if path and path.exists() else []:
        row = json.loads(line)
        key = row.pop("arm"), row["case"], row.pop("repeat")
        if row.pop("worker") == worker and not row["interrupted"]:
            done[key] = Score(**row)
    return done


async def quality(args: argparse.Namespace) -> dict[str, Any]:
    model = ClaudeCLI(args.model) if args.model else None
    arms = [a for a in args.arms if supports(a, ModelWorker(model) if model else Scripted())]
    cases = make_cases(args.cases, start=args.start)
    gate = asyncio.Semaphore(args.parallel)
    done = read_log(args.log, args.model or "scripted")
    spent = sum(s.cost_usd for s in done.values())

    if model:  # fail now, not after a hundred identical errors
        await model.complete("Answer with the word ok.", "ok?")

    async def one(arm: str, case: Case, repeat: int) -> Score | None:
        nonlocal spent
        if (arm, case.id, repeat) in done:
            return done[arm, case.id, repeat]
        async with gate:
            if args.max_usd is not None and spent >= args.max_usd:
                return None
            answer = await run_arm(arm, case, ModelWorker(model) if model else Scripted())
            spent += answer.cost_usd
            result = score(case, answer)
            word = "solved" if result.solved else "missed"
            if result.interrupted:
                word = f"interrupted, not counted ({result.error})"
            print(f"  {arm:15} {case.id:22} {word}", file=sys.stderr)
            if args.log:
                row = {"worker": args.model or "scripted", "arm": arm, "repeat": repeat}
                with args.log.open("a") as log:
                    log.write(json.dumps({**row, **result.as_dict()}) + "\n")
            return result

    jobs = [(arm, case, n) for n in range(args.repeats) for case in cases for arm in arms]
    scores = await asyncio.gather(*(one(*job) for job in jobs))
    interrupted = sum(s is not None and s.interrupted for s in scores)
    by_arm = {
        arm: [
            s
            for (a, _, _), s in zip(jobs, scores, strict=True)
            if a == arm and s and not s.interrupted
        ]
        for arm in arms
    }
    skipped = sum(s is None for s in scores)
    summaries = {arm: summarize(s) for arm, s in by_arm.items() if s}
    return {
        "track": "quality",
        "worker": args.model or "scripted",
        "cases": args.cases,
        "repeats": args.repeats,
        "skippedForBudget": skipped,
        "interrupted": interrupted,
        "summary": summaries,
        "marks": verdicts(summaries, args.repeats)
        if model and not skipped and not interrupted
        else [],
        "runs": {arm: [s.as_dict() for s in rows] for arm, rows in by_arm.items()},
    }


async def faults(args: argparse.Namespace) -> dict[str, Any]:
    available = kits()
    chosen = args.kits or list(available)
    return {
        "track": "faults",
        "kits": {name: [asdict(r) for r in await run_checks(available[name])] for name in chosen},
    }


def print_quality(report: dict[str, Any]) -> None:
    print(f"\nWorker: {report['worker']}, {report['cases']} cases x {report['repeats']}\n")
    print(
        f"{'setup':16}{'solved':>9}{'trades found':>14}{'cost error':>12}{'days off':>10}"
        f"{'leaks':>7}{'firm w/o ok':>13}{'calls':>7}{'tokens':>9}{'errors':>8}"
    )
    for arm, s in report["summary"].items():
        leaks, firm = ("-" if s[k] is None else s[k] for k in ("leaks", "unapproved_commitments"))
        print(
            f"{arm:16}{s['solved']:>5}/{s['cases']:<3}{s['trades_found']:>14.0%}"
            f"{s['cost_error']:>12.1%}{s['days_error']:>10.1f}{leaks:>7}{firm:>13}"
            f"{s['model_calls']:>7.1f}{s['tokens']:>9.0f}{s['errors']:>8}"
        )
    if report["worker"] == "scripted":
        print("\nScripted agents make no mistakes, so this shows what each way of working can")
        print("reach at best. It is not evidence about language models.")
    if report["skippedForBudget"]:
        print(
            f"\n{report['skippedForBudget']} runs were skipped at the spending limit: no verdict."
        )
    if report["interrupted"]:
        print(
            f"\n{report['interrupted']} runs were interrupted and are not counted: no verdict. "
            "Run the same command again with --log to make up for them."
        )
    for mark in report["marks"]:
        word = {True: "met", False: "MISSED", None: "no data"}[mark["passed"]]
        note = "" if mark["enoughData"] else " (too few runs to count)"
        print(f"  {word:8} {mark['claim']}{note}")


def print_faults(report: dict[str, Any]) -> None:
    for kit, results in report["kits"].items():
        print(f"\n{kit}: {sum(r['passed'] for r in results)} of {len(results)} pass")
        for r in results:
            facts = "; ".join(f"{k}: {v}" for k, v in r["measured"].items())
            print(f"  {'pass' if r['passed'] else 'FAIL'}  {r['name']:32} {facts}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="change_order.run", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    f = commands.add_parser("faults", help="break things and count what happens")
    f.add_argument("--kits", nargs="+", choices=list(kits()))
    f.add_argument("--strict", action="store_true", help="exit with an error if a check fails")
    q = commands.add_parser("quality", help="price change orders with each setup")
    q.add_argument("--model", help="Claude model name; leave out for scripted agents")
    q.add_argument("--cases", type=int, default=30)
    q.add_argument("--start", type=int, default=0, help="first case number")
    q.add_argument("--repeats", type=int, default=1)
    q.add_argument("--arms", nargs="+", choices=ARMS, default=list(ARMS))
    q.add_argument("--parallel", type=int, default=4, help="cases running at once")
    q.add_argument("--max-usd", type=float, help="start no new run after spending this much")
    q.add_argument("--log", type=Path, help="save each run here and continue from it next time")
    s = commands.add_parser("show", help="print one case and its answer")
    s.add_argument("case", type=int)
    for p in (f, q):
        p.add_argument("--out", type=Path, help="also save the full report as JSON")
    args = parser.parse_args()

    if args.command == "show":
        case = make_case(args.case)
        print(json.dumps({"public": case.public, "private": case.private}, indent=2))
        print("\nAnswer:")
        for trade, impact in case.truth.items():
            text = f"${impact.cost:,}, {impact.added_days} days" if impact.affected else "no change"
            print(f"  {trade:16} {text}")
        print(f"  {'total':16} ${case.total_cost:,}, job ends {case.delay_days} days later")
        print(
            f"  Longest chain {case.chain}, needed only as a total {case.combined}, "
            f"needed only after a detour {case.ripples}, trades that lost a zone {case.moved}"
        )
        return

    # The checks break agents on purpose; their log lines are only noise here.
    logging.disable(logging.CRITICAL)
    try:
        report = asyncio.run(faults(args) if args.command == "faults" else quality(args))
    except ModelError as exc:
        sys.exit(f"The model could not be reached: {exc}")
    (print_faults if args.command == "faults" else print_quality)(report)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n")
        print(f"\nSaved {args.out}")
    if args.command == "faults" and args.strict:
        sys.exit(any(not r["passed"] for results in report["kits"].values() for r in results))


if __name__ == "__main__":
    main()
