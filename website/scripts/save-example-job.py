#!/usr/bin/env python3
"""Runs one job twice and saves both as website/static/saved-job.html.

The first time, plumbing never answers. The second time it does, on a newer
drawing, and electrical waits for a person to approve. The agents run on this
machine and answer with nothing: a saved job shows who and when, not what.

    pip install -e "sdk[all]"
    python website/scripts/save-example-job.py 0.13.0   # the version it ships with

Run it again when the page in sdk/taco/monitor/_map_ui.py changes.
"""

import asyncio
import sys
import time
from pathlib import Path

import taco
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
from taco.monitor._job_map import JobMap
from taco.monitor._saved_job import jobs_of, saved_page

PAGE = Path(__file__).parents[1] / "static" / "saved-job.html"
URL = "http://127.0.0.1:"
again = False  # is this the second run?


def agent(port, name, trade, peers=()):
    card = ConstructionAgentCard(
        name=name,
        url=f"{URL}{port}",
        trade=trade,
        csi_divisions=["01"],
        skills=[ConstructionSkill(id="price", task_type="price", output_schema="quote-v1")],
    )
    return TacoAgent(card, peers=[f"{URL}{p}" for p in peers], enable_monitor=True)


supplier = agent(9324, "Equipment Supplier", "general")
mechanical = agent(9321, "Mechanical Contractor", "mechanical", [9324])
electrical = agent(9322, "Electrical Contractor", "electrical")
plumbing = agent(9323, "Plumbing Contractor", "plumbing")
contractor = agent(9320, "General Contractor", "general", [9321, 9322, 9323])
agents = {9320: contractor, 9321: mechanical, 9322: electrical, 9323: plumbing, 9324: supplier}


async def answer(seconds):
    await asyncio.sleep(seconds)
    return make_artifact(parts=[make_data_part({})], name="Price")


async def price_unit(task, data):
    return await answer(0.8)


async def price_mechanical(task, data):
    await asyncio.sleep(0.4)
    asks = [Ask(peer, "price", {}) for peer in mechanical.find_peers("price")]
    await mechanical.fan_out(asks, hop="subcontracted", deadline=3)
    return await answer(0.2)


async def price_electrical(task, data):
    return await request_approval(await answer(0.6), commitment="firm-offer")


async def price_plumbing(task, data):
    return await answer(1.2 if again else 60)


async def lead(task, data):
    """Electrical is asked because of mechanical's answer, which then changes."""
    peers = {peer.trade: peer for peer in contractor.find_peers("price")}

    def questions(answers):
        got = {reply.peer.trade for reply in answers}
        asks = [
            Ask(peers["mechanical"], "price", {"heat": "electrical" in got}),
            Ask(peers["plumbing"], "price", {}),
        ]
        return [*asks, Ask(peers["electrical"], "price", {})] if "mechanical" in got else asks

    basis = {"M-201": "5" if again else "4"}
    await contractor.coordinate(questions, basis=basis, hop="subcontracted", deadline=8)
    return await answer(0)


async def approve():
    while True:
        for item in electrical.pending_approvals():
            await asyncio.sleep(1.5)
            electrical.approve(item.approval_id, person="Priya Nair")
        await asyncio.sleep(0.1)


async def main():
    global again
    handlers = [price_unit, price_mechanical, price_electrical, price_plumbing, lead]
    for one, handler in zip(
        [supplier, mechanical, electrical, plumbing, contractor], handlers, strict=True
    ):
        one.register_handler("price", handler)
    servers = [
        uvicorn.Server(uvicorn.Config(a.app, host="127.0.0.1", port=p, log_level="error"))
        for p, a in agents.items()
    ]
    running = [asyncio.create_task(server.serve()) for server in servers]
    approving = asyncio.create_task(approve())
    while not (all(s.started for s in servers) and len(contractor.find_peers("price")) == 3):
        await asyncio.sleep(0.1)
    while not mechanical.find_peers("price"):
        await asyncio.sleep(0.1)
    async with taco.TacoClient(agent_url=f"{URL}9320", timeout=60) as client:
        await client.send_message("price", {})
        await asyncio.sleep(1)  # until the late agent has stopped
        again = True
        await client.send_message("price", {})

    jobs = JobMap()
    for port, one in agents.items():
        for event in one.server.monitor_event_bus.jobs_after():
            jobs.add(f"{URL}{port}", one.agent_card.name, event)
    saved = jobs_of(jobs, time.time())
    PAGE.write_text(saved_page([job for _, job in saved]), encoding="utf-8")
    print(f"{PAGE}: {[job['headline'] for job, _ in saved]}")

    approving.cancel()
    for server in servers:
        server.should_exit = True
    await asyncio.gather(*running)


if __name__ == "__main__":
    taco.__version__ = sys.argv[1]
    asyncio.run(main())
