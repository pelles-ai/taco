#!/usr/bin/env python3
"""One change, three companies, and a person who approves.

A drawing changes. The contractor's agent asks mechanical, whose answer means
electrical has to be asked, whose answer changes mechanical's price. When no
question is left, it asks both for a firm price, and each one waits until you
approve it here in the terminal.

Run:
    pip install "taco-agent[all]"     # or, from this repo: pip install -e "../sdk[all]"
    python shared_job.py              # asks you to approve
    python shared_job.py --yes        # approves for you

The agents are plain functions with made-up prices: no AI model and no key.
Shared jobs are experimental and may change in a minor version.
"""

import asyncio
import logging
import sys
from datetime import datetime, timezone

import uvicorn
from taco import (
    Ask,
    ConstructionAgentCard,
    ConstructionSkill,
    TacoAgent,
    make_artifact,
    make_data_part,
    request_approval,
)

# The contractor below only asks and is never served, so its card has no address
# or skills. The A2A library warns about that.
logging.getLogger("a2a").setLevel(logging.ERROR)

CHANGE = "change-order-analysis"
PORTS = {"mechanical": 9101, "electrical": 9102}


def change_order(trade, work, needs, firm):
    """A change-order-v1 answer. ``needs`` is our own addition: extra fields are allowed."""
    return {
        "projectId": "PRJ-0042",
        "changeOrderNumber": "PCO-017",
        "title": "Replace RTU-2 with a larger unit",
        "reason": "design-change",
        "status": "submitted" if firm else "draft",
        "lineItems": [
            {"id": f"{trade}-{n}", "description": text, "trade": trade, "costImpact": cost}
            for n, (text, cost) in enumerate(work.items(), 1)
        ],
        "totalCostImpact": sum(work.values()),
        "metadata": {
            "generatedBy": f"{trade}-agent",
            "generatedAt": datetime.now(timezone.utc).isoformat(),
        },
        "needs": needs,
    }


def price(trade, asked_for):
    """What the change costs one trade, and what it needs from another."""
    if trade == "electrical":
        return {"Set a transformer and run a feeder": 41_000}, [
            {"trade": "mechanical", "kind": "heat"}
        ]
    work = {"Set the larger rooftop unit": 118_900}
    if "heat" in asked_for:
        work["Cool the electrical room"] = 14_300
    return work, [{"trade": "electrical", "kind": "power"}]


def trade_agent(trade):
    """One company's agent. In real life each runs at its own company."""
    card = ConstructionAgentCard(
        name=f"{trade.title()} Contractor",
        description=f"Prices changes to the {trade} work.",
        url=f"http://127.0.0.1:{PORTS[trade]}",
        trade=trade,
        csi_divisions=["23"] if trade == "mechanical" else ["26"],
        skills=[ConstructionSkill(id=CHANGE, task_type=CHANGE, output_schema="change-order-v1")],
    )
    agent = TacoAgent(card)

    async def analyze(task, data):
        work, needs = price(trade, [need["kind"] for need in data["needs"]])
        firm = data.get("firm", False)
        artifact = make_artifact(
            parts=[make_data_part(change_order(trade, work, needs, firm))], name="Price"
        )
        # Waits for a person. No message from another agent can approve it.
        return await request_approval(artifact, commitment="firm-offer") if firm else artifact

    agent.register_handler(CHANGE, analyze)
    return agent


async def approve_prices(agents, yes):
    """Each company's own tool: show what is waiting, pass on the decision."""
    while True:
        for agent in agents:
            for item in agent.pending_approvals():
                total = item.artifact.parts[0].root.data["totalCostImpact"]
                question = f"{agent.agent_card.name}: approve ${total:,} as a firm price? [y/n] "
                if yes:
                    print(f"{question}y")
                if yes or (await asyncio.to_thread(input, question)).lower().startswith("y"):
                    agent.approve(item.approval_id, person="Priya Nair")
                else:
                    agent.reject(item.approval_id, person="Priya Nair", reason="not at this price")
        await asyncio.sleep(0.05)


async def contractor():
    """Ask in rounds until nothing changes, then ask everyone for a firm price."""
    card = ConstructionAgentCard(
        name="General Contractor", trade="general", csi_divisions=["01"], skills=[]
    )
    agent = TacoAgent(card, peers=[f"http://127.0.0.1:{port}" for port in PORTS.values()])
    try:
        # A served agent finds its peers by itself. A script has to look.
        missing = await agent.discover_peers()
        if missing:
            sys.exit(f"Not reachable: {', '.join(missing)}")
        trades = {peer.trade: peer for peer in agent.find_peers(CHANGE)}

        def questions(answers):
            """Everything that should stand now, given the answers so far."""
            needs = {trade: [] for trade in trades}
            for reply in answers:
                for need in reply.data["needs"]:
                    needs[need["trade"]].append({"kind": need["kind"]})
            return [
                Ask(peer, CHANGE, {"drawing": "M-201", "needs": needs[trade]})
                for trade, peer in trades.items()
                if trade == "mechanical" or needs[trade]
            ]

        result = await agent.coordinate(
            questions, basis={"M-201": "4"}, hop="subcontracted", deadline=30
        )
        show(result, f"{result.stopped} after {result.rounds} rounds")
        if not result.complete:
            return

        firm = await agent.fan_out(
            [Ask(r.peer, CHANGE, {**r.ask.data, "firm": True}) for r in result.answers],
            basis={"M-201": "4"},
            hop="subcontracted",
            deadline=600,  # people take longer than agents
        )
        show(firm, "firm prices")
    finally:
        await agent.close()


def show(result, title):
    print(f"\n{title}")
    for reply in result.answers:
        approved = f", approved by {reply.approval.person}" if reply.approval else ""
        print(f"  {reply.peer.name}: ${reply.data['totalCostImpact']:,}{approved}")
    for reply in result.not_usable:
        print(f"  {reply.peer.name}: {reply.state} ({reply.reason})")
    if result.complete:
        print(f"  Total: ${sum(r.data['totalCostImpact'] for r in result.answers):,}")
    else:
        print("  No total: somebody is missing.")


async def main():
    agents = [trade_agent(trade) for trade in PORTS]
    servers = [
        uvicorn.Server(uvicorn.Config(a.app, host="127.0.0.1", port=port, log_level="warning"))
        for a, port in zip(agents, PORTS.values(), strict=True)
    ]
    running = [asyncio.create_task(server.serve()) for server in servers]
    while not all(server.started for server in servers):
        await asyncio.sleep(0.05)
    approving = asyncio.create_task(approve_prices(agents, "--yes" in sys.argv))
    try:
        await contractor()
    finally:
        approving.cancel()
        for server in servers:
            server.should_exit = True
        await asyncio.gather(*running)


if __name__ == "__main__":
    asyncio.run(main())
