"""Record the change-order job that the homepage and the guide play back.

    pip install "taco-agent[all]"
    python website/scripts/record-job.py

Nine agents run as real HTTP servers on this machine and work one change
together with the released SDK. The agents are short scripts with made-up
prices, and no language model is involved. What is recorded is what went over
the wire: who asked whom, when, and the exact JSON.

Visitors put their own agent on the job and sign its price, or refuse to. That
is recorded once for each trade, so the page never has to make anything up.

Writes ``src/data/job-runs.json`` (the timelines) and one file per run in
``static/data/job-wire/`` for the runs that go wrong (the messages, loaded when
somebody opens one).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import socket
import time
from importlib.metadata import version
from pathlib import Path
from typing import Any

import uvicorn
from taco import (
    Ask,
    ConstructionAgentCard,
    ConstructionSkill,
    TacoAgent,
    TacoClient,
    get_all_stopped,
    get_cancel_report,
    make_artifact,
    make_data_part,
    request_approval,
)
from taco.schemas import get_schema_model

SITE = Path(__file__).resolve().parent.parent
PROJECT = "PRJ-0042"
CHANGE = "change-order-analysis"
BUY = "material-procurement"

TRADES = {
    "mechanical": "Dana Ruiz",
    "electrical": "Priya Nair",
    "structural": "Ines Falk",
    "fire-protection": "Kofi Mensah",
    "architectural": "Lena Brandt",
    "plumbing": "Omar Reyes",
}
SUPPLIERS = {"air-unit-supplier": "mechanical", "switchgear-supplier": "electrical"}
PACE = {
    "mechanical": 0.5, "electrical": 0.7, "structural": 0.9, "fire-protection": 0.55,
    "architectural": 0.8, "plumbing": 0.75, "air-unit-supplier": 0.6, "switchgear-supplier": 0.65,
}  # fmt: skip
"""Seconds of pretend work, so that answers arrive one after another."""

Work = tuple[str, str, int, int]
Need = dict[str, Any]


def need(trade: str, kind: str, amount: int, unit: str) -> Need:
    return {"trade": trade, "kind": kind, "amount": amount, "unit": unit}


def work_for(trade: str, wants: dict[str, int], revision: str) -> tuple[list[Work], list[Need]]:
    """What the change costs one trade: (id, description, dollars, days), and what it asks for."""
    if trade == "mechanical":
        duct = 26_100 if revision == "5" else 22_700
        work = [
            ("rtu", "Set the larger rooftop unit", 96_200, 4),
            ("duct", "Refit the supply duct", duct, 3),
        ]
        needs = [
            need("electrical", "circuit-load", 84, "A"),
            need("structural", "steel-load", 3_100, "lb"),
            need("fire-protection", "sprinkler-moves", 6, "EA"),
        ]
        if wants.get("room-heat"):
            work.append(("room-cooling", "Cool the electrical room", 14_300, 2))
            needs.append(need("plumbing", "drain-flow", 6, "GPM"))
        return work, needs
    if trade == "electrical":
        return (
            [("feeder", "Run a new feeder to the roof", 41_000, 3)],
            [need("mechanical", "room-heat", 18, "MBH")],
        )
    if trade == "structural":
        work = [("joists", "Reinforce the roof joists", 18_600, 3)]
        if wants.get("floor-cores"):
            work.append(("cores", "Core and reinforce the slab", 5_400, 1))
        return work, [need("architectural", "ceiling-removal", 260, "SF")]
    if trade == "architectural":
        return (
            [("ceiling", "Open and repair the ceiling", 9_800, 2)],
            [need("fire-protection", "sprinkler-moves", 4, "EA")],
        )
    if trade == "fire-protection":
        heads = wants["sprinkler-moves"]
        return [("heads", f"Move {heads} sprinkler heads", heads * 700, 1)], []
    return (
        [("drain", "Run a new drain line", 7_900, 2)],
        [need("structural", "floor-cores", 3, "EA")],
    )


def change_order(trade: str, data: dict[str, Any], revision: str) -> dict[str, Any]:
    wants: dict[str, int] = {}
    for n in data["needs"]:
        wants[n["kind"]] = wants.get(n["kind"], 0) + n["amount"]
    work, needs = work_for(trade, wants, revision)
    answer = {
        "projectId": PROJECT,
        "changeOrderNumber": "PCO-017",
        "title": "Replace RTU-2 with a larger unit",
        "reason": "design-change",
        "status": "submitted" if data.get("firm") else "draft",
        "lineItems": [
            {"id": i, "description": d, "trade": trade, "costImpact": c, "scheduleImpactDays": days}
            for i, d, c, days in work
        ],
        "totalCostImpact": sum(c for _, _, c, _ in work),
        "metadata": {
            "generatedBy": f"{trade}-agent",
            "generatedAt": "2026-12-24T09:00:00Z",
            "confidence": 0.9,
        },
        "needs": needs,
    }
    get_schema_model("change-order-v1").model_validate(answer)  # what we show has to be valid
    return answer


def quote(supplier: str) -> dict[str, Any]:
    unit = supplier == "air-unit-supplier"
    price = 74_400 if unit else 16_800
    answer = {
        "projectId": PROJECT,
        "supplierName": "Air unit supplier" if unit else "Switchgear supplier",
        "quoteNumber": "Q-2207" if unit else "Q-0914",
        "validUntil": "2027-02-28",
        "lineItems": [
            {
                "bomItemId": "RTU-2" if unit else "FDR-7",
                "description": "Rooftop unit, 40 ton" if unit else "Breaker and feeder set, 100 A",
                "quantity": 1,
                "unit": "EA",
                "unitPrice": price,
                "extendedPrice": price,
                "manufacturer": "Example",
                "partNumber": "EX-40" if unit else "EX-100",
                "leadTimeDays": 42 if unit else 14,
                "availability": "made-to-order" if unit else "in-stock",
            }
        ],
        "summary": {"subtotal": price, "taxRate": 0, "taxAmount": 0, "freight": 0, "total": price},
        "terms": {
            "paymentTerms": "Net 30",
            "deliveryMethod": "To site",
            "warranty": "Standard",
            "returnPolicy": "None",
        },
        "metadata": {
            "generatedBy": f"{supplier}-agent",
            "generatedAt": "2026-12-24T09:00:00Z",
            "confidence": 0.95,
        },
    }
    get_schema_model("quote-v1").model_validate(answer)
    return answer


class Recorder:
    def __init__(self) -> None:
        self.zero = time.monotonic()
        self.events: list[dict[str, Any]] = []
        self.wire: list[dict[str, Any]] = []

    def start(self) -> None:
        self.zero = time.monotonic()

    def add(self, kind: str, **fields: Any) -> None:
        t = round(time.monotonic() - self.zero, 2)
        self.events.append({"t": t, "type": kind, **fields})

    def tap(self, app: Any, agent: str) -> Any:
        """Wrap an agent's app and keep every JSON body that goes in and out."""

        async def tapped(scope: Any, receive: Any, send: Any) -> None:
            if scope["type"] != "http" or scope["method"] != "POST":
                await app(scope, receive, send)
                return
            came_in, went_out = bytearray(), bytearray()

            async def listen() -> Any:
                message = await receive()
                came_in.extend(message.get("body", b""))
                return message

            async def speak(message: Any) -> None:
                went_out.extend(message.get("body", b""))
                await send(message)

            asked = time.monotonic()
            try:
                await app(scope, listen, speak)
            finally:
                with contextlib.suppress(ValueError):
                    self.wire.append(
                        {
                            "agent": agent,
                            "asked": round(asked - self.zero, 2),
                            "answered": round(time.monotonic() - self.zero, 2),
                            "request": json.loads(came_in),
                            "response": json.loads(went_out) if went_out else None,
                        }
                    )

        return tapped


def port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


async def play(story: str, you: str = "") -> dict[str, Any]:
    """One run. ``story`` says what goes wrong, if anything; ``you`` is the
    trade whose person the visitor plays, so its signature comes last."""
    rec = Recorder()
    drawing = {"M-201": "4"}
    ports = {name: port() for name in [*TRADES, *SUPPLIERS, "contractor"]}
    url = {name: f"http://127.0.0.1:{p}" for name, p in ports.items()}
    agents: dict[str, TacoAgent] = {}
    calls = 0

    def make(name: str, task_type: str, schema: str, handler: Any, peers: list[str] | None) -> None:
        agent = TacoAgent(
            ConstructionAgentCard(
                name=name,
                url=url[name],
                trade=name if name in TRADES else "general",
                csi_divisions=["01"],
                skills=[ConstructionSkill(id=task_type, task_type=task_type, output_schema=schema)],
            ),
            peers=[url[p] for p in peers] if peers else None,
            peer_retry_attempts=200,
            peer_retry_delay=0.05,
            share_cancel_report=name == "contractor",  # only our own project manager calls it
        )
        agent.register_handler(task_type, handler)
        agents[name] = agent

    def log(asker: str, name: str, handler: Any) -> Any:
        async def logged(task: Any, data: dict[str, Any]) -> Any:
            nonlocal calls
            calls += 1
            call = calls
            rec.add("ask", id=call, by=asker, to=name, firm=bool(data.get("firm")),
                    needs=data.get("needs", []), task=task.id)  # fmt: skip
            try:
                artifact = await handler(task, data, call)
            except asyncio.CancelledError:
                rec.add("stopped", id=call, to=name)
                raise
            body = artifact.parts[0].root.data
            rec.add(
                "answer", id=call, to=name, needs=body.get("needs", []),
                work=[[w["id"], w["description"], w.get("costImpact")] for w in body["lineItems"]]
                if "changeOrderNumber" in body else [],
                cost=body.get("totalCostImpact", body.get("summary", {}).get("total")),
            )  # fmt: skip
            return artifact

        return logged

    def supplier(name: str) -> Any:
        async def handler(task: Any, data: dict[str, Any], call: int) -> Any:
            await asyncio.sleep(PACE[name])
            return make_artifact(parts=[make_data_part(quote(name))], name="Quote")

        return handler

    def trade(name: str) -> Any:
        buys = [s for s, t in SUPPLIERS.items() if t == name]
        bought: set[str] = set()

        async def handler(task: Any, data: dict[str, Any], call: int) -> Any:
            if story == "quiet" and name == "plumbing":
                await asyncio.sleep(60)
            await asyncio.sleep(PACE[name] / 2)
            if buys and data["revision"] not in bought:
                item = "RTU-2" if name == "mechanical" else "FDR-7"
                peers = agents[name].find_peers(BUY)
                got = await agents[name].fan_out(
                    [Ask(p, BUY, {"items": [{"id": item, "quantity": 1}]}) for p in peers],
                    hop="subcontracted",
                )
                if got.complete:
                    bought.add(data["revision"])
            await asyncio.sleep(PACE[name] / 2)
            answer = change_order(name, data, data["revision"])
            artifact = make_artifact(parts=[make_data_part(answer)], name="Price for PCO-017")
            if data.get("firm"):
                rec.add("waiting", id=call, to=name, person=TRADES[name],
                        cost=answer["totalCostImpact"])  # fmt: skip
                artifact = await request_approval(artifact)
            return artifact

        return handler

    async def lead(task: Any, data: dict[str, Any]) -> Any:
        """The contractor's agent: ask in rounds, then ask for firm prices."""
        boss = agents["contractor"]
        peers = {p.trade: p for p in boss.find_peers(CHANGE)}
        seen: dict[str, Any] = {}

        def questions(answers: Any) -> list[Ask]:
            wants: dict[str, list[Need]] = {t: [] for t in TRADES}
            for reply in answers:
                for n in reply.data["needs"]:
                    wants[n["trade"]].append({k: n[k] for k in ("kind", "amount", "unit")})
            asks = [
                Ask(peers[t], CHANGE,
                    {"projectId": PROJECT, "drawing": "M-201", "revision": drawing["M-201"],
                     "change": "Replace RTU-2 with a larger unit", "needs": wants[t]})
                for t in TRADES if t == "mechanical" or wants[t]
            ]  # fmt: skip
            seen["asks"] = asks
            return asks

        result = await boss.coordinate(
            questions,
            basis=lambda: dict(drawing),
            hop="subcontracted",
            deadline=60,
            round_deadline=2.5,
        )
        rec.add(
            "settled",
            stopped=result.stopped,
            rounds=result.rounds,
            complete=result.complete,
            cost=sum(r.data["totalCostImpact"] for r in result.answers),
            missing=[[r.peer.name, r.state] for r in result.not_usable],
        )
        if story in ("approve", "reject"):
            firm = await boss.fan_out(
                [Ask(a.peer, CHANGE, {**a.data, "firm": True}) for a in seen["asks"]],
                basis=lambda: dict(drawing),
                hop="subcontracted",
                deadline=30,
            )
            rec.add(
                "bound",
                complete=firm.complete,
                cost=sum(r.data["totalCostImpact"] for r in firm.answers if r.approval),
                approvals=[[r.peer.name, r.approval.person] for r in firm.answers if r.approval],
                missing=[[r.peer.name, r.state] for r in firm.not_usable],
            )
        return make_artifact(parts=[make_data_part({"done": True})], name="Summary")

    async def people() -> None:
        """Everybody signs after a moment. The person the visitor plays is last."""
        names = [t for t in TRADES if t != you]
        while not all(agents[t].pending_approvals() for t in TRADES):
            await asyncio.sleep(0.02)
        for name in names:
            await asyncio.sleep(0.25)
            agents[name].approve(
                agents[name].pending_approvals()[0].approval_id, person=TRADES[name]
            )
            rec.add("approved", to=name, person=TRADES[name])
        await asyncio.sleep(0.6)
        item = agents[you].pending_approvals()[0]
        rec.add("your-turn", to=you, person=TRADES[you])
        await asyncio.sleep(0.4)
        if story == "approve":
            agents[you].approve(item.approval_id, person=TRADES[you])
            rec.add("approved", to=you, person=TRADES[you])
        else:
            agents[you].reject(item.approval_id, person=TRADES[you], reason="margin too low")
            rec.add("rejected", to=you, person=TRADES[you])

    for name in TRADES:
        buys = [s for s, t in SUPPLIERS.items() if t == name]
        make(name, CHANGE, "change-order-v1", log("contractor", name, trade(name)), buys)
    for name, buyer in SUPPLIERS.items():
        make(name, BUY, "quote-v1", log(buyer, name, supplier(name)), None)
    make("contractor", CHANGE, "change-order-v1", lead, list(TRADES))

    servers = [
        uvicorn.Server(
            uvicorn.Config(
                rec.tap(a.app, n), host="127.0.0.1", port=ports[n], log_level="critical",
                timeout_graceful_shutdown=1, lifespan="on",
            )
        )
        for n, a in agents.items()
    ]  # fmt: skip
    jobs = [asyncio.create_task(s.serve()) for s in servers]
    while not all(s.started for s in servers):
        await asyncio.sleep(0.01)
    while any(a.missing_peers for a in agents.values()):
        await asyncio.sleep(0.05)

    async with TacoClient(agent_url=url["contractor"]) as manager:
        rec.start()
        rec.add("start", drawing="M-201", revision="4")
        helper = asyncio.create_task(people()) if story in ("approve", "reject") else None
        started = await manager.send_message(CHANGE, {"drawing": "M-201"}, return_immediately=True)

        async def until(kind: str, to: str) -> None:
            while not any(e["type"] == kind and e.get("to") == to for e in rec.events):
                await asyncio.sleep(0.01)

        if story == "revised":
            await until("ask", "switchgear-supplier")
            drawing["M-201"] = "5"
            rec.add("revision", drawing="M-201", revision="5")
        if story == "canceled":
            await until("ask", "switchgear-supplier")
            await asyncio.sleep(0.2)
            rec.add("cancel")
            ended = await manager.cancel_task(started.id)
            await asyncio.sleep(0.2)
            rec.add(
                "canceled",
                allStopped=get_all_stopped(ended),
                report=[
                    [b.agent, b.outcome, b.all_stopped] for b in get_cancel_report(ended) or []
                ],
            )
        else:
            while (await manager.get_task(started.id)).status.state.value not in (
                "completed", "failed", "canceled",
            ):  # fmt: skip
                await asyncio.sleep(0.05)
        if helper:
            await helper
        rec.add("end")
    for s in servers:
        s.should_exit = True
    await asyncio.gather(*jobs, return_exceptions=True)
    return {"events": rec.events, "wire": rec.wire}


async def main() -> None:
    signed = [(story, you) for you in TRADES for story in ("approve", "reject")]
    todo = [*signed, ("quiet", ""), ("revised", ""), ("canceled", "")]
    runs = {}
    for n in range(0, len(todo), 5):  # a few at a time, so the machine sets no pace
        batch = todo[n : n + 5]
        for (story, you), run in zip(
            batch, await asyncio.gather(*(play(*run) for run in batch)), strict=True
        ):
            runs[f"{story}-{you}" if you else story] = run
    wires = {}
    for name, run in runs.items():
        messages = {}
        for event in run["events"]:
            if event["type"] != "ask":
                continue
            task = event.pop("task")
            hits = [
                w
                for w in run["wire"]
                if w["agent"] == event["to"] and task in json.dumps(w["response"])
            ]
            if hits:
                # The last word on this task: a request can be followed by status questions.
                response = hits[-1]["response"]
                response["result"].pop("history", None)  # repeats the request
                messages[event["id"]] = {"request": hits[0]["request"], "response": response}
        wires[name] = messages
    sdk = version("taco-agent")
    events = {n: r["events"] for n, r in runs.items()}
    folder = SITE / "static/data/job-wire"
    folder.mkdir(parents=True, exist_ok=True)
    (SITE / "src/data/job-runs.json").write_text(
        json.dumps({"sdk": sdk, "runs": events}, separators=(",", ":")) + "\n"
    )
    for name in ("quiet", "revised", "canceled"):  # the runs where a message can be opened
        messages = wires[name]
        (folder / f"{name}.json").write_text(
            json.dumps({"sdk": sdk, "messages": messages}, separators=(",", ":")) + "\n"
        )


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(main(), 120))
