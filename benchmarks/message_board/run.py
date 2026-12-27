"""Compare the board with today's rounds and with asking everyone.

    python -m message_board.run                  # all 30 cases, free
    python -m message_board.run --cases 3        # a quick look

Run it from the ``benchmarks`` folder. No language model is involved.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from functools import partial
from pathlib import Path
from statistics import mean
from typing import Any

from change_order.cases import make_case

from .setups import SETUPS, SITUATIONS, Run, affected, run

MARKS = json.loads((Path(__file__).parent / "pass_marks.json").read_text())


TOGETHER = 2
"""Situations at once in one process. The agents mostly wait."""


def one_case(number: int, setups: Sequence[str], situations: Sequence[str]) -> list[Run]:
    """Every setup in every situation. The setups run one after another, so times compare."""
    logging.disable(logging.CRITICAL)
    case = make_case(number)
    gate = asyncio.Semaphore(TOGETHER)

    async def compare(situation: str, who: str | None) -> list[Run]:
        async with gate:
            return [await run(setup, case, situation, who) for setup in setups]

    async def all_runs() -> list[Run]:
        await compare("nobody-forgotten", None)  # the first run of a program is slow
        jobs = [
            compare(situation, who)
            for situation in situations
            for who in ([None] if situation == "nobody-forgotten" else affected(case))
        ]
        return [r for rows in await asyncio.gather(*jobs) for r in rows]

    return asyncio.run(all_runs())


def summary(
    runs: list[Run], setups: Sequence[str] = SETUPS, situations: Sequence[str] = SITUATIONS
) -> dict[str, dict[str, Any]]:
    table: dict[str, dict[str, Any]] = {}
    for situation in situations:
        for setup in setups:
            some = [r for r in runs if (r.setup, r.situation) == (setup, situation)]
            table.setdefault(situation, {})[setup] = {
                "runs": len(some),
                "solved": sum(r.solved for r in some),
                "silent": sum(r.silent for r in some),
                "silentWithCheck": sum(r.silent and not r.named for r in some),
                "thoughts": round(mean(r.thoughts for r in some), 1),
                "requests": round(mean(r.requests for r in some), 1),
                "seconds": round(mean(r.seconds for r in some), 2),
                "privateSeen": sum(r.private_seen for r in some),
            }
    return table


def verdicts(runs: list[Run], table: dict[str, dict[str, Any]]) -> dict[str, tuple[bool, str]]:
    forgotten, normal = table["forgotten"], table["nobody-forgotten"]
    solved = {(r.setup, r.case) for r in runs if r.situation == "nobody-forgotten" and r.solved}
    worse = [c for s, c in solved if s == "rounds" and ("board", c) not in solved]
    wins = []
    for situation in SITUATIONS:
        if situation == "cannot-be-called":  # by design, so it does not count
            continue
        board, everyone = table[situation]["board"], table[situation]["everyone"]
        if board["solved"] > everyone["solved"]:
            wins.append(f"{situation}: more solved")
        for what in ("thoughts", "seconds"):
            if board[what] <= 0.8 * everyone[what]:
                wins.append(f"{situation}: {what} {board[what] / everyone[what]:.0%}")
    silent = sum(r.silent for r in runs if r.setup == "board")
    seen = sum(r.private_seen for r in runs if r.setup == "board")
    times = normal["board"]["thoughts"] / normal["rounds"]["thoughts"]
    return {
        "test-is-real": (forgotten["rounds"]["solved"] == 0, f"{forgotten['rounds']['solved']}"),
        "finds-the-trade": (
            forgotten["board"]["solved"] == forgotten["board"]["runs"],
            f"{forgotten['board']['solved']} of {forgotten['board']['runs']}",
        ),
        "no-harm": (not worse, f"{len(worse)} worse"),
        "never-silent": (silent == 0, f"{silent}"),
        "nothing-private": (seen == 0, f"{seen}"),
        "beats-asking-everyone": (bool(wins), "; ".join(wins) or "nowhere"),
        "affordable": (times <= 2, f"{times:.2f} times"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--cases", type=int, default=30)
    parser.add_argument("--start", type=int, default=0, help="first case number")
    parser.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--setups", nargs="+", choices=SETUPS, default=SETUPS)
    parser.add_argument("--situations", nargs="+", choices=SITUATIONS, default=SITUATIONS)
    parser.add_argument("--out", type=Path, help="also save every run as JSON")
    args = parser.parse_args()
    numbers = range(args.start, args.start + args.cases)
    work = partial(one_case, setups=args.setups, situations=args.situations)
    with ProcessPoolExecutor(args.workers) as pool:
        runs = [r for rows in pool.map(work, numbers) for r in rows]
    table = summary(runs, args.setups, args.situations)
    print(
        f"{'situation':18}{'setup':10}{'solved':>10}{'wrong but “complete”':>22}"
        f"{'thinks':>8}{'requests':>10}{'seconds':>9}"
    )
    for situation, rows in table.items():
        for setup, s in rows.items():
            silent = str(s["silent"])
            if s["silent"] != s["silentWithCheck"]:
                silent += f" ({s['silentWithCheck']} with a check)"
            print(
                f"{situation:18}{setup:10}{s['solved']:>5}/{s['runs']:<4}{silent:>22}"
                f"{s['thoughts']:>8}{s['requests']:>10}{s['seconds']:>9}"
            )
    everything = set(args.setups) == set(SETUPS) and set(args.situations) == set(SITUATIONS)
    results = verdicts(runs, table) if everything else {}
    print()
    for mark in MARKS["marks"] if results else []:
        passed, detail = results[mark["id"]]
        print(f"  {'met' if passed else 'MISSED':8}{mark['claim']} ({detail})")
    if args.out:
        report = {"summary": table, "marks": results, "runs": [asdict(r) for r in runs]}
        args.out.write_text(json.dumps(report, indent=1) + "\n")


if __name__ == "__main__":
    main()
