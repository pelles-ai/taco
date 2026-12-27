#!/usr/bin/env python3
"""Four trades are asked for a price. One is broken and one waits for a supplier.

Today the contractor cannot tell them apart. With the two fields of the draft
ADR-0014 it can, before the deadline, and without learning who the supplier is.

Run:
    python ball_in_court/run.py           # today, then with the two fields
    python ball_in_court/run.py --times   # the owners share the time, not that they wait
    python ball_in_court/run.py --quiet   # the owners share neither

One second stands for an hour. Prices are made up; there is no AI model.
"""

import asyncio
import json
import logging
import socket
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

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

sys.path.insert(0, str(Path(__file__).parent))
from ball import ANOTHER_COMPANY, listen, may_say, say

logging.getLogger("a2a").setLevel(logging.ERROR)  # the contractor's card has no address
logging.getLogger("taco").setLevel(logging.CRITICAL)  # a late trade gives up, as it should

CHANGE, QUOTE = "change-order-analysis", "material-procurement"
DEADLINE = 3.0
SUPPLIER_TAKES = 5.0
OUR_PART = 4.0  # after the supplier: noticing its answer takes up to 2 s, then our own work.
# Always the same amount gives the supplier's time away (section 3). A real agent should not.
HANGS = 60.0
SUPPLIER = "Hidden Valley Air Handlers"


def seconds_from_now(seconds):
    return datetime.now(timezone.utc) + timedelta(seconds=seconds)


def answer(**data):
    return make_artifact(parts=[make_data_part(data)], name="Price")


def make_agent(name, trade, skill=None, *, port=None, peers=(), speaks=True):
    form = {CHANGE: "change-order-v1", QUOTE: "quote-v1"}.get(skill)
    skills = [ConstructionSkill(id=skill, task_type=skill, output_schema=form)] if skill else []
    url = f"http://127.0.0.1:{port}" if port else ""
    card = ConstructionAgentCard(name=name, trade=trade, csi_divisions=[], url=url, skills=skills)
    agent = TacoAgent(card, peers=list(peers))
    return may_say(agent, waits=speaks != "times") if speaks else agent


async def supplier(task, data):
    """Works for a long time, and says how long."""
    await say(seconds_from_now(SUPPLIER_TAKES))
    await asyncio.sleep(SUPPLIER_TAKES)
    return answer(price=61_350)


def mechanical(agent):
    async def price(task, data):
        """Needs a price from its supplier. Says that it waits, not for whom."""
        [peer] = agent.find_peers(QUOTE)
        told = []

        def heard(ball):
            if ball.expected_by and ball.expected_by not in told:
                told.append(ball.expected_by)
                ours = ball.expected_by + timedelta(seconds=OUR_PART)
                telling.append(asyncio.ensure_future(say(ours, ANOTHER_COMPANY)))

        telling = []
        await say(waiting_for=ANOTHER_COMPANY)
        listen(agent._get_or_create_client(peer.url), heard)
        result = await agent.fan_out([Ask(peer, QUOTE, {})], hop="subcontracted", deadline=60)
        await asyncio.gather(*telling)
        if not result.complete:
            raise RuntimeError("no price for the unit")
        return answer(totalCostImpact=round(result.answers[0].data["price"] * 1.2))

    return price


async def electrical(task, data):
    return answer(totalCostImpact=41_000)


async def plumbing(task, data):
    """Broken: it took the work and will never finish."""
    await asyncio.sleep(HANGS)


async def structural(task, data):
    """A person has to look at it first."""
    return await request_approval(answer(totalCostImpact=18_500), commitment="firm-offer")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@asynccontextmanager
async def served(agents):
    """Every company's agent on its own address."""
    configs = [
        uvicorn.Config(agent.app, host="127.0.0.1", port=port, log_level="warning")
        for port, agent in agents.items()
    ]
    servers = [uvicorn.Server(config) for config in configs]
    running = [asyncio.ensure_future(server.serve()) for server in servers]
    while not all(server.started for server in servers):
        await asyncio.sleep(0.02)
    try:
        yield
    finally:
        for server in servers:
            server.should_exit = True
        await asyncio.gather(*running)


async def ask_everyone(*, speaks=True, deadline=DEADLINE):
    """Returns the result, what each trade last said, and all the contractor received."""
    trades = {
        "mechanical": None,  # needs its own agent to ask with
        "electrical": electrical,
        "plumbing": plumbing,
        "structural": structural,
    }
    at_supplier, *ports = (free_port() for _ in range(5))
    selling = make_agent(SUPPLIER, "mechanical", QUOTE, port=at_supplier, speaks=speaks)
    agents = {at_supplier: selling}
    selling.register_handler(QUOTE, supplier)
    for port, (trade, handler) in zip(ports, trades.items(), strict=True):
        peers = [f"http://127.0.0.1:{at_supplier}"] if trade == "mechanical" else []
        agent = make_agent(trade.title(), trade, CHANGE, port=port, peers=peers, speaks=speaks)
        agent.register_handler(CHANGE, handler or mechanical(agent))
        agents[port] = agent

    async with served(agents):
        await agents[ports[0]].discover_peers()
        contractor = make_agent(
            "General Contractor", "general", peers=[f"http://127.0.0.1:{port}" for port in ports]
        )
        await contractor.discover_peers()
        peers = contractor.find_peers(CHANGE)
        said, first_said, received = {}, {}, []
        start = asyncio.get_running_loop().time()
        for peer in peers:
            client = contractor._get_or_create_client(peer.url)
            call = client._call

            async def recorded(*args, call=call):
                received.append(await call(*args))
                return received[-1]

            def heard(ball, trade=peer.trade):
                said[trade] = ball
                if ball.expected_by:
                    first_said.setdefault(trade, asyncio.get_running_loop().time() - start)

            client._call = recorded
            listen(client, heard)
        try:
            result = await contractor.fan_out(
                [Ask(peer, CHANGE, {}) for peer in peers], hop="subcontracted", deadline=deadline
            )
        finally:
            await contractor.close()
    wire = json.dumps(received, default=str)
    return result, said, first_said, wire, f"127.0.0.1:{at_supplier}"


def show(result, said=None):
    for reply in result.replies:
        line = f"  {reply.peer.name:<11} {reply.state}"
        if reply.state == "answered":
            line += f", ${reply.data['totalCostImpact']:,}"
        elif said is not None:
            line += f": {said[reply.peer.trade]}"
        print(line)


async def main():
    speaks = "--quiet" not in sys.argv and ("times" if "--times" in sys.argv else True)
    result, said, first_said, wire, supplier_at = await ask_everyone(speaks=speaks)
    print("Today:")
    show(result)
    print("\nWith the two fields:")
    show(result, said)
    if first_said:
        print(f"\nThe contractor knew after {first_said['mechanical']:.1f} s. ", end="")
        print(f"The deadline was at {DEADLINE:.0f} s.")
    found = [what for what in (SUPPLIER, supplier_at, "61350") if what in wire]
    print(f"Supplier's name, address or price in what it received: {', '.join(found) or 'none'}")


if __name__ == "__main__":
    asyncio.run(main())
