#!/usr/bin/env python3
"""The homepage's change, with the needs written the way ADR-0013 proposes.

    pip install "taco-agent[all]"
    python needs/run.py                 # everybody follows the draft
    python needs/run.py --ignores       # structural skips a need it was sent
    python needs/run.py --old           # electrical does not know about needs

Six trades run as real HTTP servers on this machine. They are plain functions
with made-up prices: no AI model and no key. This is a draft to try out.
"""

import asyncio
import logging
import socket
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import uvicorn
from taco import (
    Ask,
    ConstructionAgentCard,
    ConstructionSkill,
    Coordination,
    TacoAgent,
    make_artifact,
    make_data_part,
)

sys.path.insert(0, str(Path(__file__).parent))
from needs import NeedsError, add_up, check_answer, dump, pass_on, read_needs

logging.getLogger("a2a").setLevel(logging.ERROR)

CHANGE = "change-order-analysis"
ROOF, ROOM = "Roof, grid C4", "Electrical room"
Answer = Callable[[dict[str, Any]], dict[str, Any]]


def need(trade: str, kind: str, amount: float, unit: str, location: str) -> dict[str, Any]:
    return {
        "trade": trade, "kind": kind, "amount": amount, "unit": unit, "location": location,
    }  # fmt: skip


def work_for(trade: str, total: Callable[[str], float]) -> tuple[dict[str, int], list[dict]]:
    """What the change costs one trade, and what its work needs from others."""
    if trade == "mechanical":
        work = {"Set the larger rooftop unit": 96_200, "Refit the supply duct": 22_700}
        needs = [
            need("electrical", "electrical-load", 70, "KVA", ROOF),
            need("structural", "structural-load", 3_100, "LB", ROOF),
            need("fire-protection", "sprinkler-heads", 6, "EA", "Level 3 corridor"),
        ]
        if total("heat-gain"):
            work["Cool the electrical room"] = 14_300
            needs.append(need("plumbing", "drain-connections", 1, "EA", ROOM))
        return work, needs
    if trade == "electrical":
        return {"Set a transformer and run a feeder": 41_000}, [
            need("mechanical", "heat-gain", 5, "MBH", ROOM)
        ]
    if trade == "structural":
        work = {"Reinforce the roof joists": 18_600}
        if total("floor-openings"):
            work["Core the floors for the drain"] = 5_400
        return work, [need("architectural", "ceiling-access", 260, "SF", "Level 3")]
    if trade == "architectural":
        return {"Open and repair the ceiling": 9_800}, [
            need("fire-protection", "sprinkler-heads", 4, "EA", "Level 3")
        ]
    if trade == "fire-protection":
        return {"Move sprinkler heads": int(total("sprinkler-heads")) * 700}, []
    return {"Run a drain for the cooling unit": 7_900}, [
        need("structural", "floor-openings", 3, "EA", "Levels 1 to 3")
    ]


def trade_answer(trade: str) -> Answer:
    """One company's agent: a question goes in, a change-order-v1 answer comes out."""

    def answer(question: dict[str, Any]) -> dict[str, Any]:
        got = read_needs(question)  # refuses a kind or unit it does not know
        work, needs = work_for(trade, lambda kind: sum(add_up(got, kind).values()))
        return {
            "projectId": question["projectId"],
            "changeOrderNumber": "PCO-017",
            "title": question["change"],
            "reason": "design-change",
            "status": "draft",
            "lineItems": [
                {"id": f"{trade}-{n}", "description": text, "trade": trade, "costImpact": cost}
                for n, (text, cost) in enumerate(work.items(), 1)
            ],
            "totalCostImpact": sum(work.values()),
            "metadata": {"generatedBy": f"{trade}-agent", "generatedAt": "2026-12-26T09:00:00Z"},
            "needs": needs,
            "needsIncluded": dump(got),
        }

    return answer


TRADES = (
    "mechanical",
    "electrical",
    "structural",
    "fire-protection",
    "architectural",
    "plumbing",
)


def serve(trade: str, answer: Answer) -> tuple[uvicorn.Server, str]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    agent = TacoAgent(
        ConstructionAgentCard(
            name=trade,
            url=url,
            trade=trade,
            csi_divisions=["01"],
            skills=[
                ConstructionSkill(id=CHANGE, task_type=CHANGE, output_schema="change-order-v1")
            ],
        )
    )

    async def analyze(task: Any, data: dict[str, Any]) -> Any:
        return make_artifact(parts=[make_data_part(answer(data))], name="Price")

    agent.register_handler(CHANGE, analyze)
    config = uvicorn.Config(agent.app, host="127.0.0.1", port=port, log_level="critical")
    return uvicorn.Server(config), url


async def price_change(
    answers: dict[str, Answer], lead: str = "mechanical", deadline: float = 30
) -> Coordination:
    """The contractor's side: start every agent, then ask in rounds."""
    started = {trade: serve(trade, answer) for trade, answer in answers.items()}
    running = [asyncio.create_task(server.serve()) for server, _ in started.values()]
    while not all(server.started for server, _ in started.values()):
        await asyncio.sleep(0.01)
    card = ConstructionAgentCard(
        name="General Contractor", trade="general", csi_divisions=["01"], skills=[]
    )
    agent = TacoAgent(card, peers=[url for _, url in started.values()])
    try:
        await agent.discover_peers()
        trades = {peer.trade: peer for peer in agent.find_peers(CHANGE)}

        def check(reply: Any) -> None:
            for n in check_answer(reply.ask.data, reply.data):
                if n.trade not in trades:
                    raise NeedsError(f"nobody was found for {n.trade} ({n.kind})")

        def questions(replies: list[Any]) -> list[Ask]:
            wanted = pass_on(reply.data for reply in replies)
            fixed = {"projectId": "PRJ-0042", "change": "Replace RTU-2 with a larger unit"}
            return [
                Ask(peer, CHANGE, {**fixed, "needs": wanted.get(trade, [])})
                for trade, peer in trades.items()
                if trade == lead or trade in wanted
            ]

        return await agent.coordinate(
            questions, check=check, basis={"M-201": "4"}, hop="subcontracted", deadline=deadline
        )
    finally:
        await agent.close()
        for server, _ in started.values():
            server.should_exit = True
        await asyncio.gather(*running)


def show(result: Coordination) -> None:
    for reply in result.answers:
        print(f"{reply.peer.name}: ${reply.data['totalCostImpact']:,}")
        for n in reply.data["needs"]:
            print(f"    needs {n['amount']:,} {n['unit']} {n['kind']} from {n['trade']}")
    for reply in result.not_usable:
        print(f"{reply.peer.name}: {reply.state} ({reply.reason})")
    total = sum(r.data["totalCostImpact"] for r in result.answers)
    print(f"\n{result.stopped} after {result.rounds} rounds")
    print(f"Total: ${total:,}" if result.complete else "No total: somebody is missing.")


def ignores_openings(question: dict[str, Any]) -> dict[str, Any]:
    """Prices what it understands and says so. The rest is missing from needsIncluded."""
    known = [n for n in question["needs"] if n["kind"] != "floor-openings"]
    return trade_answer("structural")({**question, "needs": known})


def knows_no_needs(question: dict[str, Any]) -> dict[str, Any]:
    """An agent from before this proposal."""
    answer = trade_answer("electrical")(question)
    return {k: v for k, v in answer.items() if k not in ("needs", "needsIncluded")}


if __name__ == "__main__":
    everyone = {trade: trade_answer(trade) for trade in TRADES}
    if "--ignores" in sys.argv:
        everyone["structural"] = ignores_openings
    if "--old" in sys.argv:
        everyone["electrical"] = knows_no_needs
    show(asyncio.run(price_change(everyone)))
