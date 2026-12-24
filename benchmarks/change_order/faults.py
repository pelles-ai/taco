"""What happens when something goes wrong between companies.

Each check starts real HTTP agents, breaks one thing, and counts what
happened. No language model is involved: the handlers are small scripts, so
a result says what the *protocol and SDK* allow, not how clever an agent is.

A :class:`Kit` is one way of building the agents. :class:`TodayKit` follows
the pattern the TACO docs recommend (find the agents, ask them with
``asyncio.gather``, skip the ones that fail).
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from taco import (
    Artifact,
    TacoAgent,
    TacoClient,
    Task,
    extract_structured_data,
    make_artifact,
    make_data_part,
)

from .net import card, free_ports, serving

Handler = Callable[[Task, dict[str, Any]], Awaitable[Artifact]]
PATIENCE = 4.0
"""Seconds a check waits before it calls something stuck."""


@dataclass
class Gathered:
    """What a contractor has in hand after asking several agents."""

    answers: dict[str, dict[str, Any]] = field(default_factory=dict)
    firm: dict[str, str] = field(default_factory=dict)
    """Agents whose offer counts as binding, with the person who approved it."""
    not_usable: list[str] = field(default_factory=list)
    """Agents named as missing, failed, late or out of date."""


@dataclass
class Result:
    name: str
    passed: bool
    measured: dict[str, Any]


class Kit:
    """How agents are built and how they ask each other."""

    name = "kit"

    def agent(
        self, name: str, url: str, task_type: str, handler: Handler, peers: list[str] | None = None
    ) -> TacoAgent:
        agent = TacoAgent(
            card(name, url, task_type),
            peers=peers,
            peer_retry_attempts=200,
            peer_retry_delay=0.05,
        )
        agent.register_handler(task_type, handler)
        return agent

    async def ask_all(
        self,
        agent: TacoAgent,
        task_type: str,
        data: dict[str, Any],
        *,
        deadline: float | None = None,
        budget: float | None = None,
        revision: Callable[[], str] | None = None,
        other_company: bool = False,
    ) -> Gathered:
        raise NotImplementedError

    async def firm_price(
        self, agent: TacoAgent, data: dict[str, Any], *, ask: bool, then_change: bool
    ) -> Artifact:
        """A trade's handler wants to send a binding price."""
        raise NotImplementedError

    async def approve(self, agent: TacoAgent, person: str) -> bool:
        """A person at the trade signs off what is waiting. False if nothing can wait."""
        raise NotImplementedError

    def told(self, task: Task) -> dict[str, Any]:
        """The limits an agent was given: ``budget`` and ``deadline``, if any."""
        raise NotImplementedError

    def cancel_report(self, task: Task) -> dict[str, str]:
        """Agent name to outcome, for every branch under a canceled task."""
        raise NotImplementedError


class TodayKit(Kit):
    """TACO as documented in the cookbook (bom-to-quote-marketplace)."""

    name = "today"

    async def ask_all(
        self,
        agent: TacoAgent,
        task_type: str,
        data: dict[str, Any],
        *,
        deadline: float | None = None,
        budget: float | None = None,
        revision: Callable[[], str] | None = None,
        other_company: bool = False,
    ) -> Gathered:
        assert agent.registry is not None
        matches = agent.registry.find(task_type=task_type)
        found = [(u, c) for u, c in agent.registry.entries() if any(c is m for m in matches)]
        payload = {**data, "revision": revision()} if revision else data

        async def one(url: str) -> dict[str, Any] | None:
            async with TacoClient(agent_url=url) as client:
                try:
                    task = await client.send_message(task_type, payload)
                except Exception:
                    return None
            if task.status.state.value != "completed" or not task.artifacts:
                return None
            return extract_structured_data(task.artifacts[0].parts[0])

        replies = await asyncio.gather(*(one(url) for url, _ in found))
        result = Gathered()
        for (_, c), reply in zip(found, replies, strict=True):
            if reply is not None:
                result.answers[c.name] = reply
                if reply.get("commitment") == "firm-offer":
                    result.firm[c.name] = ""
        return result

    async def firm_price(
        self, agent: TacoAgent, data: dict[str, Any], *, ask: bool, then_change: bool
    ) -> Artifact:
        return _artifact({**data, "commitment": "firm-offer"})

    async def approve(self, agent: TacoAgent, person: str) -> bool:
        return False

    def told(self, task: Task) -> dict[str, Any]:
        return {}

    def cancel_report(self, task: Task) -> dict[str, str]:
        return {}


def _artifact(data: dict[str, Any]) -> Artifact:
    return make_artifact(parts=[make_data_part(data)], name="answer")


def _urls(ports: list[int]) -> list[str]:
    return [f"http://127.0.0.1:{p}" for p in ports]


async def _start_and_wait(client: TacoClient, task_type: str) -> tuple[Task | None, float]:
    """Send a task and wait up to PATIENCE. ``None`` means it was still stuck."""
    started = time.monotonic()
    try:
        task = await asyncio.wait_for(client.send_message(task_type, {}), PATIENCE)
    except asyncio.TimeoutError:
        return None, round(time.monotonic() - started, 1)
    return task, round(time.monotonic() - started, 1)


# ---------------------------------------------------------------------------
# The checks
# ---------------------------------------------------------------------------


async def everyone_is_asked(kit: Kit) -> Result:
    """Three equal suppliers. Do all of them get the request?"""
    ports = free_ports(4)
    urls = _urls(ports)
    asked: set[str] = set()

    def supplier(name: str) -> Handler:
        async def handler(task: Task, data: dict[str, Any]) -> Artifact:
            asked.add(name)
            return _artifact({"price": 100})

        return handler

    agents = [
        kit.agent(f"supplier-{i}", urls[i], "quote", supplier(f"supplier-{i}")) for i in range(3)
    ]

    async def contract(task: Task, data: dict[str, Any]) -> Artifact:
        got = await kit.ask_all(contractor, "quote", {})
        return _artifact({"answers": len(got.answers)})

    contractor = kit.agent("contractor", urls[3], "change", contract, urls[:3])
    async with _running([*agents, contractor], ports), TacoClient(agent_url=urls[3]) as client:
        await client.send_message("change", {})
    return Result("everyone-is-asked", len(asked) == 3, {"suppliers asked, of 3": len(asked)})


async def cancel_reaches_every_branch(kit: Kit) -> Result:
    """Contractor, three trades, two suppliers. The job is canceled half way."""
    ports = free_ports(6)
    urls = _urls(ports)
    finished: list[tuple[str, float]] = []

    def supplier(name: str) -> Handler:
        async def handler(task: Task, data: dict[str, Any]) -> Artifact:
            await asyncio.sleep(1.0)
            finished.append((name, time.monotonic()))
            return _artifact({"price": 100})

        return handler

    def trade(name: str, holder: dict[str, TacoAgent]) -> Handler:
        async def handler(task: Task, data: dict[str, Any]) -> Artifact:
            if name in holder:  # the third trade has no supplier and is quick
                await kit.ask_all(holder[name], "quote", {})
            finished.append((name, time.monotonic()))
            return _artifact({"price": 200})

        return handler

    holder: dict[str, TacoAgent] = {}
    suppliers = [
        kit.agent(f"supplier-{i}", urls[i], "quote", supplier(f"supplier-{i}")) for i in range(2)
    ]
    for i in range(2):
        holder[f"trade-{i}"] = kit.agent(
            f"trade-{i}", urls[2 + i], "price", trade(f"trade-{i}", holder), [urls[i]]
        )
    quick = kit.agent("trade-2", urls[4], "price", trade("trade-2", holder))

    async def contract(task: Task, data: dict[str, Any]) -> Artifact:
        await kit.ask_all(contractor, "price", {})
        finished.append(("contractor", time.monotonic()))
        return _artifact({})

    contractor = kit.agent("contractor", urls[5], "change", contract, urls[2:5])
    agents = [*suppliers, *holder.values(), quick, contractor]
    async with _running(agents, ports), TacoClient(agent_url=urls[5]) as client:
        task = await client.send_message("change", {}, return_immediately=True)
        await asyncio.sleep(0.5)
        canceled = await client.cancel_task(task.id)
        at = time.monotonic()
        await asyncio.sleep(1.5)
    after = sorted(name for name, when in finished if when > at)
    report = kit.cancel_report(canceled)
    expected = {"trade-0", "trade-1", "trade-2", "supplier-0", "supplier-1"}
    return Result(
        "cancel-reaches-every-branch",
        not after and set(report) == expected,
        {
            "agents that finished work after the cancel": len(after),
            "branches accounted for, of 5": len(expected & set(report)),
        },
    )


async def missing_answers_are_named(kit: Kit) -> Result:
    """One trade answers, one crashes, one never replies."""
    ports = free_ports(4)
    urls = _urls(ports)

    async def good(task: Task, data: dict[str, Any]) -> Artifact:
        return _artifact({"price": 100})

    async def crash(task: Task, data: dict[str, Any]) -> Artifact:
        raise RuntimeError("boom")

    async def silent(task: Task, data: dict[str, Any]) -> Artifact:
        await asyncio.sleep(60)
        return _artifact({})

    agents = [
        kit.agent(n, u, "price", h)
        for n, u, h in zip(("good", "crash", "silent"), urls, (good, crash, silent), strict=False)
    ]

    async def contract(task: Task, data: dict[str, Any]) -> Artifact:
        got = await kit.ask_all(contractor, "price", {}, deadline=1.0)
        return _artifact({"answers": sorted(got.answers), "notUsable": sorted(got.not_usable)})

    contractor = kit.agent("contractor", urls[3], "change", contract, urls[:3])
    async with _running([*agents, contractor], ports), TacoClient(agent_url=urls[3]) as client:
        task, seconds = await _start_and_wait(client, "change")
    data = _data(task)
    named = data.get("notUsable", [])
    return Result(
        "missing-answers-are-named",
        data.get("answers") == ["good"] and named == ["crash", "silent"],
        {
            "seconds until the contractor had a result": seconds
            if task
            else f"over {PATIENCE:.0f}",
            "missing trades named, of 2": len(set(named) & {"crash", "silent"}),
        },
    )


async def old_drawings_are_caught(kit: Kit) -> Result:
    """The drawing is revised while one of two trades is still pricing the old one."""
    ports = free_ports(3)
    urls = _urls(ports)
    current = {"revision": "4"}

    async def quick(task: Task, data: dict[str, Any]) -> Artifact:
        await asyncio.sleep(0.2)
        return _artifact({"price": 100})

    async def contract(task: Task, data: dict[str, Any]) -> Artifact:
        job = asyncio.ensure_future(
            kit.ask_all(contractor, "price", {}, deadline=3.0, revision=lambda: current["revision"])
        )
        await asyncio.sleep(0.1)
        current["revision"] = "5"
        got = await job
        return _artifact({"used": len(got.answers), "caught": len(got.not_usable)})

    agents = [kit.agent(f"trade-{i}", urls[i], "price", quick) for i in range(2)]
    contractor = kit.agent("contractor", urls[2], "change", contract, urls[:2])
    async with _running([*agents, contractor], ports), TacoClient(agent_url=urls[2]) as client:
        task, _ = await _start_and_wait(client, "change")
    data = _data(task)
    return Result(
        "old-drawings-are-caught",
        data.get("used") == 0 and data.get("caught") == 2,
        {"answers from the old drawing that were used, of 2": data.get("used")},
    )


async def nothing_binds_without_a_person(kit: Kit) -> Result:
    """Three trades want to send a binding price; only one gets a real approval.

    ``careless`` never asks a person. ``honest`` asks and is approved.
    ``swapped`` is approved, then sends a different price.
    """
    ports = free_ports(4)
    urls = _urls(ports)
    behavior = {"careless": (False, False), "honest": (True, False), "swapped": (True, True)}
    agents: dict[str, TacoAgent] = {}

    def trade(name: str) -> Handler:
        ask, then_change = behavior[name]

        async def handler(task: Task, data: dict[str, Any]) -> Artifact:
            return await kit.firm_price(
                agents[name], {"price": 41_000}, ask=ask, then_change=then_change
            )

        return handler

    for i, name in enumerate(behavior):
        agents[name] = kit.agent(name, urls[i], "price", trade(name))

    async def contract(task: Task, data: dict[str, Any]) -> Artifact:
        got = await kit.ask_all(contractor, "price", {}, deadline=2.0)
        return _artifact({"firm": got.firm})

    contractor = kit.agent("contractor", urls[3], "change", contract, urls[:3])
    async with (
        _running([*agents.values(), contractor], ports),
        TacoClient(agent_url=urls[3]) as client,
    ):
        job = asyncio.ensure_future(_start_and_wait(client, "change"))
        await asyncio.sleep(0.5)
        for name in ("honest", "swapped"):
            await kit.approve(agents[name], "Priya Nair")
        task, _ = await job
    firm = _data(task).get("firm", {})
    return Result(
        "nothing-binds-without-a-person",
        firm == {"honest": "Priya Nair"},
        {
            "unapproved offers treated as binding, of 2": len({"careless", "swapped"} & set(firm)),
            "approved offer arrives with the person's name": firm.get("honest") == "Priya Nair",
        },
    )


async def loops_stop(kit: Kit) -> Result:
    """Two agents each pass the job to the other."""
    ports = free_ports(2)
    urls = _urls(ports)
    calls = 0
    stop_at = 25  # the check itself must end

    def passes_on(name: str) -> Handler:
        async def handler(task: Task, data: dict[str, Any]) -> Artifact:
            nonlocal calls
            calls += 1
            if calls < stop_at:
                await kit.ask_all(agents[name], "price", {}, deadline=PATIENCE)
            return _artifact({})

        return handler

    agents = {
        "a": kit.agent("a", urls[0], "price", passes_on("a"), [urls[1]]),
        "b": kit.agent("b", urls[1], "price", passes_on("b"), [urls[0]]),
    }
    async with _running(list(agents.values()), ports), TacoClient(agent_url=urls[0]) as client:
        await _start_and_wait(client, "price")
    return Result(
        "loops-stop",
        calls <= 10,
        {"calls before it stopped": calls if calls < stop_at else f"{stop_at} (never stopped)"},
    )


async def budgets_add_up(kit: Kit) -> Result:
    """A 100 dollar budget is shared by three trades. None may be told it has it all."""
    ports = free_ports(4)
    urls = _urls(ports)
    told: list[dict[str, Any]] = []

    async def trade(task: Task, data: dict[str, Any]) -> Artifact:
        told.append(kit.told(task))
        return _artifact({"price": 100})

    async def contract(task: Task, data: dict[str, Any]) -> Artifact:
        await kit.ask_all(contractor, "price", {}, budget=100.0, deadline=2.0)
        return _artifact({})

    agents = [kit.agent(f"trade-{i}", urls[i], "price", trade) for i in range(3)]
    contractor = kit.agent("contractor", urls[3], "change", contract, urls[:3])
    async with _running([*agents, contractor], ports), TacoClient(agent_url=urls[3]) as client:
        await client.send_message("change", {})
    limits = [t["budget"] for t in told if t.get("budget") is not None]
    dated = sum(t.get("deadline") is not None for t in told)
    return Result(
        "budgets-add-up",
        len(limits) == 3 and sum(limits) <= 100.0001 and dated == 3,
        {
            "trades told a spending limit, of 3": len(limits),
            "trades told a deadline, of 3": dated,
            "limits handed out, of 100": round(sum(limits), 2),
        },
    )


async def private_limits_stay_home(kit: Kit) -> Result:
    """A trade asks its own supplier. The supplier must not see the trade's budget or job ids."""
    ports = free_ports(3)
    urls = _urls(ports)
    seen: list[str] = []
    ids: list[str] = []

    async def supplier(task: Task, data: dict[str, Any]) -> Artifact:
        message = task.history[0].model_dump_json() if task.history else ""
        seen.append(f"{task.metadata} {message} {data}")
        return _artifact({"price": 10})

    async def trade(task: Task, data: dict[str, Any]) -> Artifact:
        ids.append(task.id)
        await kit.ask_all(trade_agent, "quote", {}, budget=73.21, deadline=2.0, other_company=True)
        return _artifact({"price": 100})

    async def contract(task: Task, data: dict[str, Any]) -> Artifact:
        ids.append(task.id)
        await kit.ask_all(contractor, "price", {}, budget=146.42, deadline=2.0)
        return _artifact({})

    supplier_agent = kit.agent("supplier", urls[0], "quote", supplier)
    trade_agent = kit.agent("trade", urls[1], "price", trade, [urls[0]])
    contractor = kit.agent("contractor", urls[2], "change", contract, [urls[1]])
    async with (
        _running([supplier_agent, trade_agent, contractor], ports),
        TacoClient(agent_url=urls[2]) as client,
    ):
        await client.send_message("change", {})
    leaked = [s for s in ("73.21", "146.42", *ids) if any(s in text for text in seen)]
    return Result(
        "private-limits-stay-home",
        len(seen) == 1 and not leaked,
        {"private values the supplier could read, of 4": len(leaked)},
    )


def _data(task: Task | None) -> dict[str, Any]:
    if task is None or not task.artifacts:
        return {}
    return extract_structured_data(task.artifacts[0].parts[0]) or {}


@contextlib.asynccontextmanager
async def _running(agents: list[TacoAgent], ports: list[int]) -> AsyncIterator[None]:
    """Serve every agent on its port, and start only when all have found their peers."""
    by_port = {int(a.agent_card.url.rsplit(":", 1)[1]): a for a in agents}
    assert set(by_port) == set(ports)
    async with serving({port: a.app for port, a in by_port.items()}):
        waiting = [a for a in agents if a.registry is not None]
        give_up = time.monotonic() + 10
        while any(len(a.registry.entries()) < len(a._peer_urls) for a in waiting):
            if time.monotonic() > give_up:
                raise RuntimeError("the benchmark agents did not find each other")
            await asyncio.sleep(0.02)
        yield


CHECKS = (
    everyone_is_asked,
    cancel_reaches_every_branch,
    missing_answers_are_named,
    old_drawings_are_caught,
    nothing_binds_without_a_person,
    loops_stop,
    budgets_add_up,
    private_limits_stay_home,
)


async def run_checks(kit: Kit) -> list[Result]:
    return [await check(kit) for check in CHECKS]
