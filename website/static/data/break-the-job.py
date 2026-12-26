"""The job behind https://taco-protocol.com/break-the-job, to run and to break.

    pip install "taco-agent[all]"
    python break-the-job.py                       # nobody breaks anything
    python break-the-job.py silent=plumbing       # plumbing never answers
    python break-the-job.py off silent=plumbing   # the same, without a shared job
    python break-the-job.py forever silent=plumbing   # a shared job with no deadline

Nine agents work one change together: a general contractor, six trades and two
suppliers. They are real TACO agents built with the released SDK. The page runs
this same file in your browser, where the requests go through memory instead of
a network. The agents are short scripts with made-up prices. There is no AI model.

``shared=True`` uses ``TacoAgent.coordinate``. ``shared=False`` asks the same
questions with ``send_to_peer`` and ``asyncio.gather``: a plain loop, without
deadlines, checks or a cancel that is passed on.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from collections import Counter
from typing import Any

import httpx
from taco import (
    Ask,
    ConstructionAgentCard,
    ConstructionSkill,
    Reply,
    TacoAgent,
    TacoClient,
    extract_structured_data,
    get_all_stopped,
    make_artifact,
    make_data_part,
)

CHANGE, BUY = "change-order-analysis", "material-procurement"
TRADES = [
    "mechanical", "electrical", "structural", "fire-protection", "architectural", "plumbing",
]  # fmt: skip
SUPPLIERS = {"air-unit-supplier": "mechanical", "switchgear-supplier": "electrical"}
PACE = {
    "mechanical": 1.3, "electrical": 1.9, "structural": 2.4, "fire-protection": 1.5,
    "architectural": 2.2, "plumbing": 2.0, "air-unit-supplier": 0.9, "switchgear-supplier": 1.1,
}  # fmt: skip
"""Seconds of pretend work, long enough to break something meanwhile."""

RIGHT = {"4": 222_900, "5": 226_300}
"""The right total for each revision of the drawing, when every agent does its part."""
ROUND_DEADLINE = 6.0
LOOP_LIMIT = 10
"""The plain loop never ends by itself when two agents argue. We stop it here."""

BEHAVIORS = ("silent", "skips", "hides", "argues")
"""silent: never answers. skips: leaves out something it was asked for and does
not say so. hides: does not say what it needs from others. argues: electrical
and mechanical undo each other's answer again and again."""


def need(trade: str, kind: str, amount: int, unit: str) -> dict[str, Any]:
    return {"trade": trade, "kind": kind, "amount": amount, "unit": unit}


def work_for(
    trade: str, wants: Counter[str], revision: str, argues: bool
) -> tuple[dict[str, int], list[dict[str, Any]]]:
    """What the change costs one trade, and what its work needs from others."""
    if trade == "mechanical":
        duct = 26_100 if revision == "5" else 22_700
        work = {"Set the larger rooftop unit": 96_200, "Refit the supply duct": duct}
        power = 84
        needs = []
        if wants["room-heat"]:
            if argues:  # "then we take the smaller motor", so the transformer goes away again
                power = 50
            else:
                work["Cool the electrical room"] = 14_300
                needs.append(need("plumbing", "condensate-drain", 1, "EA"))
        return work, [
            need("electrical", "circuit-load", power, "A"),
            need("structural", "steel-load", 3_100, "lb"),
            need("fire-protection", "sprinkler-moves", 6, "EA"),
            *needs,
        ]
    if trade == "electrical":
        if wants["circuit-load"] <= 60:
            return {"Use the spare circuit": 0}, []
        work = {"Set a transformer and run a feeder to the roof": 41_000}
        return work, [need("mechanical", "room-heat", 5, "MBH")]
    if trade == "structural":
        if not wants["steel-load"]:
            return {}, []
        work = {"Reinforce the roof joists": 18_600}
        if wants["floor-cores"]:
            work["Core three floors for the drain"] = 5_400
        return work, [need("architectural", "ceiling-removal", 260, "SF")]
    if trade == "architectural":
        if not wants["ceiling-removal"]:
            return {}, []
        return {"Open and repair the ceiling": 9_800}, [
            need("fire-protection", "sprinkler-moves", 4, "EA")
        ]
    if trade == "fire-protection":
        heads = wants["sprinkler-moves"]
        return {f"Move {heads} sprinkler heads": heads * 700}, []
    if not wants["condensate-drain"]:
        return {}, []
    return {"Run a drain for the cooling unit": 7_900}, [need("structural", "floor-cores", 3, "EA")]


def as_counter(needs: list[dict[str, Any]]) -> Counter[tuple[Any, ...]]:
    return Counter((n["kind"], n["amount"], n["unit"]) for n in needs)


def check(reply: Reply) -> None:
    """Our own rule, not part of TACO yet: an answer says what it needs and what it covers."""
    if "needs" not in reply.data:
        raise ValueError("it does not say what it needs from others")
    left_out = as_counter(reply.ask.data["needs"]) - as_counter(reply.data["covers"])
    if left_out:
        raise ValueError(f"its price leaves out {', '.join(kind for kind, _, _ in left_out)}")


class Memory(httpx.AsyncBaseTransport):
    """A network without sockets: a browser tab has none."""

    def __init__(self) -> None:
        self.hosts: dict[str, httpx.ASGITransport] = {}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.host not in self.hosts:
            raise httpx.ConnectError(f"nobody at {request.url.host}")
        return await self.hosts[request.url.host].handle_async_request(request)


class Job:
    """One run. Break it while it runs, with ``behave``, ``revise`` and ``cancel``."""

    def __init__(
        self, emit: Any, shared: bool = True, deadline: bool = True, pace: float = 1.0
    ) -> None:
        self.emit_to = emit
        self.shared = shared
        self.deadline = deadline
        self.pace = pace
        self.revision = "4"
        self.behavior: dict[str, str] = {}
        self.agents: dict[str, TacoAgent] = {}
        self.calls = 0
        self.zero = time.monotonic()
        self.over = asyncio.Event()
        self.manager: TacoClient | None = None
        self.task_id: str | None = None
        self.canceling = False
        self.net = Memory()

    def emit(self, kind: str, **fields: Any) -> None:
        self.emit_to({"t": round(time.monotonic() - self.zero, 2), "type": kind, **fields})

    # What a visitor can do ------------------------------------------------

    def behave(self, name: str, behavior: str | None) -> None:
        """From its next answer on. ``None`` makes the agent do its part again."""
        self.behavior.pop(name, None)
        if behavior:
            self.behavior[name] = behavior
        self.emit("behave", to=name, how=behavior)

    def revise(self) -> None:
        self.revision = "5"
        self.emit("revision", revision="5")

    def stop(self) -> None:
        """End the run and let every agent go, whatever it waits for."""
        self.over.set()

    async def cancel(self) -> None:
        if self.canceling or self.over.is_set() or not (self.manager and self.task_id):
            return
        self.canceling = True
        self.emit("cancel")
        task = await self.manager.cancel_task(self.task_id)
        self.emit("canceled", state=task.status.state.value, all_stopped=get_all_stopped(task))
        # Without a shared job the others were not told. Let them finish, to show it.
        while any(self.working.values()):
            if all(self.behavior.get(name) == "silent" for name, n in self.working.items() if n):
                break
            await asyncio.sleep(0.05)
        self.over.set()

    # The agents -----------------------------------------------------------

    def make(self, name: str, task_type: str, handler: Any, peers: list[str]) -> None:
        agent = TacoAgent(
            ConstructionAgentCard(
                name=name,
                url=f"http://{name}",
                trade=name if name in TRADES else "general",
                csi_divisions=["01"],
                skills=[
                    ConstructionSkill(
                        id=task_type,
                        task_type=task_type,
                        output_schema="change-order-v1" if task_type == CHANGE else "quote-v1",
                    )
                ],
            ),
            peers=[f"http://{peer}" for peer in peers] or None,
        )
        agent.register_handler(task_type, handler)
        self.agents[name] = agent
        self.net.hosts[name] = httpx.ASGITransport(app=agent.app)

    def worker(self, name: str, answer: Any) -> Any:
        """Log what goes in and out, and take the time that work takes."""

        async def handler(task: Any, data: dict[str, Any]) -> Any:
            self.calls += 1
            call = self.calls
            by = SUPPLIERS.get(name, "contractor")
            self.emit("ask", id=call, by=by, to=name, needs=data.get("needs", []))
            self.working[name] += 1
            try:
                await asyncio.sleep(PACE[name] * self.pace)
                if self.behavior.get(name) == "silent":
                    self.emit("quiet", id=call, to=name)
                    await asyncio.Event().wait()
                body = await answer(data)
            except asyncio.CancelledError:
                self.emit("stopped", id=call, to=name)
                raise
            finally:
                self.working[name] -= 1
            self.emit(
                "answer", id=call, by=by, to=name, cost=body["totalCostImpact"],
                needs=body.get("needs"), revision=data["revision"],
            )  # fmt: skip
            return make_artifact(parts=[make_data_part(body)], name="Price")

        return handler

    def trade(self, name: str) -> Any:
        bought: set[str] = set()

        async def answer(data: dict[str, Any]) -> dict[str, Any]:
            agent = self.agents[name]
            if data["revision"] not in bought:
                for supplier in agent.find_peers(BUY):
                    if self.shared:
                        await agent.fan_out(
                            [Ask(supplier, BUY, data)], hop="subcontracted", deadline=4
                        )
                    else:
                        await agent.send_to_peer(BUY, data)
                bought.add(data["revision"])
            how, asked = self.behavior.get(name), data["needs"]
            covers = asked[:-1] if how == "skips" else asked
            wants: Counter[str] = Counter()
            for n in covers:
                wants[n["kind"]] += n["amount"]
            argues = "argues" in self.behavior.values()
            work, needs = work_for(name, wants, data["revision"], argues)
            body = {
                "projectId": "PRJ-0042",
                "changeOrderNumber": "PCO-017",
                "title": "Replace RTU-2 with a larger unit",
                "reason": "design-change",
                "status": "draft",
                "lineItems": [
                    {"id": f"{name}-{i}", "description": text, "trade": name, "costImpact": cost}
                    for i, (text, cost) in enumerate(work.items(), 1)
                ],
                "totalCostImpact": sum(work.values()),
                "metadata": {"generatedBy": name, "generatedAt": "2026-12-26T09:00:00Z"},
                "needs": needs,
                "covers": covers,
            }
            if how == "hides":
                del body["needs"]
            return body

        return answer

    async def supply(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"totalCostImpact": 0, "note": "in stock"}

    # The contractor -------------------------------------------------------

    def wanted(self, answers: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        """What every trade should be asked, given the answers so far."""
        needs: dict[str, list[dict[str, Any]]] = {trade: [] for trade in TRADES}
        for answer in answers:
            for n in answer.get("needs") or []:
                needs[n["trade"]].append({k: n[k] for k in ("kind", "amount", "unit")})
        return {
            trade: {"drawing": "M-201", "revision": self.revision, "needs": needs[trade]}
            for trade in TRADES
            if trade == "mechanical" or needs[trade]
        }

    async def with_shared_job(self) -> None:
        boss = self.agents["contractor"]
        peers = {peer.trade: peer for peer in boss.find_peers(CHANGE)}

        def questions(replies: list[Reply]) -> list[Ask]:
            asks = self.wanted([r.data for r in replies])
            return [Ask(peers[trade], CHANGE, data) for trade, data in asks.items()]

        result = await boss.coordinate(
            questions,
            check=check,
            basis=lambda: {"M-201": self.revision},
            hop="subcontracted",
            deadline=60 if self.deadline else None,
            round_deadline=ROUND_DEADLINE * max(self.pace, 0.2) if self.deadline else None,
        )
        self.emit(
            "settled",
            stopped=result.stopped,
            complete=result.complete,
            rounds=result.rounds,
            cost=sum(r.data["totalCostImpact"] for r in result.answers),
            missing=[[r.peer.name, r.state, r.reason] for r in result.not_usable],
        )

    async def with_plain_loop(self) -> None:
        boss = self.agents["contractor"]
        asked: dict[str, dict[str, Any]] = {}
        answers: dict[str, dict[str, Any]] = {}
        rounds = 0
        peers = {peer.trade: peer for peer in boss.find_peers(CHANGE)}

        async def ask(trade: str, data: dict[str, Any]) -> None:
            async with TacoClient(agent_url=peers[trade].url) as client:
                task = await client.send_message(CHANGE, data)
            answers[trade] = extract_structured_data(task.artifacts[0].parts[0]) or {}

        revision = self.revision
        while rounds < LOOP_LIMIT:
            asks = self.wanted([answers[t] for t in TRADES if t in answers])
            asks = {t: {**data, "revision": revision} for t, data in asks.items()}
            answers = {t: a for t, a in answers.items() if t in asks}
            todo = [t for t in asks if asked.get(t) != asks[t]]
            if not todo:
                break
            asked = asks
            rounds += 1
            await asyncio.gather(*(ask(t, asks[t]) for t in todo), return_exceptions=True)
        self.emit(
            "settled",
            stopped="settled" if rounds < LOOP_LIMIT else "we-stopped-it",
            complete=rounds < LOOP_LIMIT,  # what it believes: nothing tells it otherwise
            rounds=rounds,
            cost=sum(a["totalCostImpact"] for a in answers.values()),
            missing=[],
        )

    async def lead(self, task: Any, data: dict[str, Any]) -> Any:
        await (self.with_shared_job() if self.shared else self.with_plain_loop())
        self.over.set()
        return make_artifact(parts=[make_data_part({"done": True})], name="Summary")

    async def run(self) -> None:
        self.working: Counter[str] = Counter()
        others = asyncio.all_tasks()
        client = httpx.AsyncClient

        class InMemory(client):  # type: ignore[misc, valid-type]
            def __init__(this, **kwargs: Any) -> None:
                super().__init__(**{**kwargs, "transport": self.net})

        httpx.AsyncClient = InMemory  # type: ignore[misc]
        try:
            for name in TRADES:
                buys = [s for s, t in SUPPLIERS.items() if t == name]
                self.make(name, CHANGE, self.worker(name, self.trade(name)), buys)
            for name in SUPPLIERS:
                self.make(name, BUY, self.worker(name, self.supply), [])
            self.make("contractor", CHANGE, self.lead, TRADES)
            for agent in self.agents.values():
                await agent.discover_peers()
            self.manager = TacoClient(agent_url="http://contractor")
            self.zero = time.monotonic()
            self.emit("start", shared=self.shared, deadline=self.deadline, revision=self.revision)
            started = await self.manager.send_message(
                CHANGE, {"drawing": "M-201"}, return_immediately=True
            )
            self.task_id = started.id
            await self.over.wait()
        finally:
            # Whoever still waits stops here, or it would report into the next job.
            self.emit = lambda *args, **fields: None
            left = asyncio.all_tasks() - others - {asyncio.current_task()}
            if left:
                _, left = await asyncio.wait(left, timeout=0.4)  # most are about to end
            for work in left:
                work.cancel()
            if left:
                await asyncio.wait(left, timeout=2)
            if self.manager:
                await self.manager.close()
            for agent in self.agents.values():
                await agent.close()
            httpx.AsyncClient = client  # type: ignore[misc]


async def main(args: list[str]) -> None:
    job = Job(print, shared="off" not in args, deadline="forever" not in args)
    for arg in args:
        how, _, name = arg.partition("=")
        if name:
            job.behave(name, how)
    running = asyncio.create_task(job.run())
    if "revise" in args or "cancel" in args:
        await asyncio.sleep(4)
        job.revise() if "revise" in args else await job.cancel()
    await asyncio.wait_for(running, 30)


if __name__ == "__main__":
    logging.getLogger("taco").setLevel(logging.ERROR)
    asyncio.run(main(sys.argv[1:]))
