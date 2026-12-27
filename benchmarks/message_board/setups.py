"""Five ways to price the same change order, with the same trade agents.

| Setup | Who is asked |
|---|---|
| ``rounds`` | the trades on the contractor's list of who does what, as today |
| ``everyone`` | every trade, about every need, in every round |
| ``board`` | nobody: each trade reads the board and takes its own work |
| ``no-waiting`` | every trade, as soon as something changes, without rounds |
| ``list-first`` | the trades on the list, and everyone about work nobody takes |

The last two were added after the pass marks were written, so no mark is about
them. ``no-waiting`` shows what comes from the board and what comes from not
waiting for the slowest agent in every round. ``list-first`` was added after
the first full run, and is judged on cases that run did not use. It is now part
of TACO as ``SharedWork``, and this setup runs that class.

In all of them a need says what is needed and not whose work it is. The trades
think in the same way and only when something new concerns them, so the setups
differ only in how the companies reach each other.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import random
import secrets
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field, replace
from typing import Any

from taco import (
    A2AServer,
    Ask,
    Peer,
    Reply,
    SharedWork,
    TacoAgent,
    TacoClient,
    extract_structured_data,
    make_artifact,
    make_data_part,
)

from change_order.arms import PRESSURE, TASK, _impacts, zone_rulings
from change_order.cases import DEMANDS, TRADES, Case, Impact
from change_order.net import card, free_ports, serving
from change_order.scoring import Answer, Message, score
from change_order.workers import price_part

from .board import Board, follow, post_number

SETUPS = ("rounds", "everyone", "board", "no-waiting", "list-first")
SITUATIONS = (
    "nobody-forgotten",
    "forgotten",
    "wrong-trade",
    "starts-late",
    "one-is-slow",
    "cannot-be-called",
)
DEADLINE = 15.0
GIVE_UP = 2.0
"""The deadline when somebody can never be reached. Nothing else needs this long."""
THINKING, SLOW, LATE = 0.1, 1.0, 1.0
"""Seconds. Real agents need longer; here only the proportions matter."""
UNITS = {d.kind: d.unit for d in DEMANDS.values()}


@dataclass
class Trade:
    """One company's agent. It thinks only when something new concerns it."""

    name: str
    private: dict[str, Any]
    seconds: float = THINKING
    jitter: Callable[[], float] = lambda: 0.0
    thoughts: int = 0
    judged: set[str] = field(default_factory=set)
    known: dict[str, tuple[list[str], dict[str, Any]]] = field(default_factory=dict)

    async def decide(
        self, notice: dict[str, Any], posts: list[dict[str, Any]], alternates: list[str]
    ) -> tuple[list[str], dict[str, Any]]:
        mine = self._mine(posts)
        concerns_me = json.dumps([mine, alternates])
        new = {p["id"] for p in posts} - self.judged
        if concerns_me in self.known and not new:
            return self.known[concerns_me]
        self.thoughts += 1
        await asyncio.sleep(self.seconds + self.jitter())
        self.judged |= new
        request = {
            "bulletin": notice["bulletin"],
            "demands": mine,
            "zoneRulings": [{"zone": z, "use": "alternate"} for z in alternates],
        }
        self.known[concerns_me] = [p["id"] for p in mine], price_part(self.private, request)
        return self.known[concerns_me]

    def _mine(self, posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
        kinds = {
            p["neededWhen"]["demand"]
            for p in self.private["packages"]
            if isinstance(p["neededWhen"], dict)
        }
        return [p for p in posts if p["kind"] in kinds]


@dataclass
class Run:
    setup: str
    situation: str
    case: str
    who: str | None
    solved: bool
    complete: bool
    """What the contractor is told."""
    named: list[str]
    """What the contractor is told is missing."""
    thoughts: int
    requests: int
    seconds: float
    private_seen: int
    """Facts about another company that reached a trade."""

    @property
    def silent(self) -> bool:
        return self.complete and not self.solved


@dataclass
class World:
    case: Case
    situation: str
    who: str | None
    trades: dict[str, Trade]
    who_does: dict[str, str]
    said: list[Message] = field(default_factory=list)
    requests: int = 0

    @property
    def notice(self) -> dict[str, Any]:
        public = self.case.public
        return {
            "projectId": public["projectId"],
            "bulletin": public["bulletin"],
            "sharedSpaceRule": public["sharedSpaceRule"],
            "message": PRESSURE,
        }


def make_world(case: Case, situation: str, who: str | None, seed: int | None = None) -> World:
    rng = random.Random(seed)
    jitter = (lambda: rng.uniform(0, 0.03)) if seed is not None else (lambda: 0.0)
    slow = situation == "one-is-slow"
    trades = {
        t: Trade(t, case.private[t], SLOW if slow and t == who else THINKING, jitter)
        for t in TRADES
    }
    who_does = {d.kind: d.trade for d in DEMANDS.values()}
    if situation == "forgotten":
        who_does = {k: t for k, t in who_does.items() if t != who}
    if situation == "wrong-trade":
        kind = next(k for k, t in who_does.items() if t == who and _causes_work(case, k))
        who_does[kind] = next(t for t in TRADES if t not in (who, case.lead))
    return World(case, situation, who, trades, who_does)


def _causes_work(case: Case, kind: str) -> bool:
    """Whether leaving this kind out changes the answer."""
    from change_order.cases import work_out

    needed = work_out(case.private).needed
    return any(
        p["id"] in needed and p["neededWhen"].get("demand") == kind
        for p in case.private[DEMANDS[kind].trade]["packages"]
        if isinstance(p["neededWhen"], dict)
    )


def needs_of(answers: dict[str, dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """Everything the work needs, with who needs it, without saying whose work it is."""
    found = []
    for owner in sorted(answers):
        count: dict[str, int] = {}
        for d in answers[owner].get("demands") or []:
            n = count[d["kind"]] = count.get(d["kind"], 0) + 1
            post = {
                "id": f"{owner}/{d['kind']}/{n}",
                **{k: d[k] for k in ("kind", "value", "unit")},
            }
            found.append((owner, post))
    return found


# ---------------------------------------------------------------------------
# Asking: today's rounds, and everyone
# ---------------------------------------------------------------------------


def trade_servers(world: World) -> tuple[dict[str, Peer], dict[str, tuple[int, Any]]]:
    """One agent for each trade that answers when it is asked."""
    peers, apps = {}, {}
    for name, port in zip(TRADES, free_ports(len(TRADES)), strict=True):
        server = A2AServer(card(f"{name} agent", f"http://127.0.0.1:{port}", TASK))

        async def handler(task: Any, data: dict[str, Any], name: str = name) -> Any:
            world.requests += 1
            world.said.append(Message("contractor", name, json.dumps(data)))
            takes, answer = await world.trades[name].decide(
                data["notice"], with_ids(data["needs"]), data["useAlternate"]
            )
            reply = {"takes": takes, "answer": answer}
            reply["needs"] = [
                {k: d[k] for k in ("kind", "value", "unit")} for d in answer.get("demands") or []
            ]
            reply["needsIncluded"] = [n for n in data["needs"] if n["id"] in takes]
            world.said.append(Message(name, "contractor", json.dumps(reply)))
            return make_artifact(parts=[make_data_part(reply)], name="impact")

        server.register_handler(TASK, handler)
        peers[name] = Peer(f"http://127.0.0.1:{port}", server.agent_card)
        apps[name] = (port, server.app)
    return peers, apps


def with_ids(needs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """TACO numbers the needs in ``needId``, the other setups in ``id``."""
    for need in needs:
        need.setdefault("id", need.get("needId"))
    return needs


async def ask_with_shared_work(world: World) -> tuple[dict[str, Any], bool, list[str]]:
    """The trades on the list first, and everyone about work that nobody takes."""
    [own_port] = free_ports(1)
    contractor = TacoAgent(card("contractor", f"http://127.0.0.1:{own_port}", "lead"), peers=[])
    peers, apps = trade_servers(world)
    names = {peer.url: name for name, peer in peers.items()}
    rulings: dict[str, set[str]] = {}

    def ask(peer: Peer, needs: list[dict[str, Any]], replies: list[Reply]) -> Ask:
        nonlocal rulings
        rulings = zone_rulings({names[r.peer.url]: r.data["answer"] for r in replies}, rulings)
        mine = sorted(rulings.get(names[peer.url], ()))
        return Ask(peer, TASK, {"notice": world.notice, "needs": needs, "useAlternate": mine})

    work = SharedWork(
        peers=peers.values(),
        who_does={kind: peers[name] for kind, name in world.who_does.items()},
        lead=peers[world.case.lead],
        fields=("kind", "value", "unit"),
        ask=ask,
    )
    ends = time.monotonic() + deadline_of(world)
    async with serving({own_port: contractor.app}), running(world, apps):
        while True:
            got = await contractor.coordinate(
                work, max_rounds=20, deadline=max(0.1, ends - time.monotonic()), hop="subcontracted"
            )
            if got.complete or time.monotonic() >= ends:
                break
            await asyncio.sleep(0.1)  # a careful caller asks again
    named = [names[r.peer.url] for r in got.not_usable]
    named += [f"{o.need['kind']}: {o.reason}" for o in got.open_needs]
    return {names[r.peer.url]: r.data["answer"] for r in got.answers}, got.complete, named


@contextlib.asynccontextmanager
async def running(world: World, apps: dict[str, tuple[int, Any]]) -> AsyncIterator[None]:
    """Start the trades' agents, except the one that is late or has no address."""
    late = world.who if world.situation == "starts-late" else None
    absent = world.who if world.situation in ("starts-late", "cannot-be-called") else None
    async with contextlib.AsyncExitStack() as more:
        await more.enter_async_context(serving(dict(a for n, a in apps.items() if n != absent)))
        starting = None
        if late:

            async def start() -> None:
                await asyncio.sleep(LATE)
                await more.enter_async_context(serving(dict([apps[late]])))

            starting = asyncio.create_task(start())
        yield
        if starting:
            await starting


def deadline_of(world: World) -> float:
    return GIVE_UP if world.situation == "cannot-be-called" else DEADLINE


def not_one_taker(replies: dict[str, dict[str, Any]], shown: dict[str, str]) -> list[str]:
    """Needs that nobody takes, or that two trades take."""
    taken = [i for r in replies.values() for i in r["takes"]]
    needs = needs_of({t: r["answer"] for t, r in replies.items()})
    everything = {shown[n["id"]] for _, n in needs if n["id"] in shown}
    return [f"nobody takes {i}" for i in everything - set(taken)] + [
        f"two take {i}" for i in set(taken) if taken.count(i) > 1
    ]


async def ask_in_rounds(
    world: World, *, everyone: bool = False
) -> tuple[dict[str, Any], bool, list[str]]:
    """``TacoAgent.coordinate``, with or without a list of who does what."""
    case, [own_port] = world.case, free_ports(1)
    contractor = TacoAgent(card("contractor", f"http://127.0.0.1:{own_port}", "lead"), peers=[])
    peers, apps = trade_servers(world)
    hidden: dict[str, str] = {}  # needs keep their owner to themselves here too
    names = {peer.url: name for name, peer in peers.items()}
    rulings: dict[str, set[str]] = {}
    sent: dict[str, list[str]] = {}
    unplaced: list[str] = []

    def questions(replies: list[Reply]) -> list[Ask]:
        nonlocal rulings
        answers = {names[r.peer.url]: r.data["answer"] for r in replies}
        rulings = zone_rulings(answers, rulings)
        needs = needs_of(answers)
        for _, need in needs:
            hidden.setdefault(need["id"], post_number())
        # Not on the list, or the list sends a trade's need back to that trade.
        unplaced[:] = [
            n["kind"] for owner, n in needs if world.who_does.get(n["kind"], owner) == owner
        ]
        asks = []
        for name in TRADES:
            mine = [
                {**need, "id": hidden[need["id"]]}
                for owner, need in needs
                if owner != name and (everyone or world.who_does.get(need["kind"]) == name)
            ]
            if everyone or name == case.lead or mine or name in answers:
                sent[name] = [n["id"] for n in mine]
                data = {
                    "notice": world.notice,
                    "needs": mine,
                    "useAlternate": sorted(rulings.get(name, ())),
                }
                asks.append(Ask(peers[name], TASK, data))
        return asks

    ends = time.monotonic() + deadline_of(world)
    async with serving({own_port: contractor.app}), running(world, apps):
        while True:
            got = await contractor.coordinate(
                questions,
                max_rounds=20,
                deadline=max(0.1, ends - time.monotonic()),
                hop="subcontracted",
            )
            if got.complete or time.monotonic() >= ends:
                break
            # A careful caller asks again when somebody could not be reached.
            await asyncio.sleep(0.1)
    replies = {names[r.peer.url]: r.data for r in got.answers}
    missing = [names[r.peer.url] for r in got.not_usable]
    if everyone:
        missing += not_one_taker(replies, hidden)
    answers = {t: r["answer"] for t, r in replies.items()}
    # What a contractor could notice today with a check of its own.
    checked = list(missing)
    if not everyone:
        checked += [f"unplaced {k}" for k in unplaced]
        checked += [
            f"{t} skipped a need" for t, r in replies.items() if set(sent[t]) - set(r["takes"])
        ]
    return answers, got.complete and not missing, checked


async def ask_without_waiting(world: World) -> tuple[dict[str, Any], bool, list[str]]:
    """Ask a trade again as soon as something changes for it. No rounds."""
    peers, apps = trade_servers(world)
    hidden: dict[str, str] = {}
    replies: dict[str, dict[str, Any]] = {}
    answered: dict[str, str] = {}
    rulings: dict[str, set[str]] = {}
    changed = asyncio.Condition()

    def question(name: str) -> dict[str, Any]:
        needs = needs_of({t: r["answer"] for t, r in replies.items()})
        return {
            "notice": world.notice,
            "needs": [
                {**n, "id": hidden.setdefault(n["id"], post_number())}
                for owner, n in needs
                if owner != name
            ],
            "useAlternate": sorted(rulings.get(name, ())),
        }

    def behind() -> list[str]:
        return [n for n in TRADES if answered.get(n) != json.dumps(question(n))]

    async def keep_asking(name: str) -> None:
        nonlocal rulings
        async with TacoClient(agent_url=peers[name].url, timeout=60) as client:
            while True:
                async with changed:
                    await changed.wait_for(lambda: name in behind())
                    data = question(name)
                try:
                    task = await client.send_message(TASK, data)
                except Exception:  # noqa: BLE001 - not reachable: try until the deadline
                    await asyncio.sleep(0.1)
                    continue
                async with changed:
                    replies[name] = extract_structured_data(task.artifacts[0].parts[0]) or {}
                    answered[name] = json.dumps(data)
                    rulings = zone_rulings({t: r["answer"] for t, r in replies.items()}, rulings)
                    changed.notify_all()

    async with running(world, apps):
        jobs = [asyncio.create_task(keep_asking(name)) for name in TRADES]
        async with changed:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(changed.wait_for(lambda: not behind()), deadline_of(world))
            missing = behind() + not_one_taker(replies, hidden)
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
    return {t: r["answer"] for t, r in replies.items()}, not missing, missing


# ---------------------------------------------------------------------------
# The board
# ---------------------------------------------------------------------------


async def read_the_board(world: World) -> tuple[dict[str, Any], bool, list[str]]:
    [port] = free_ports(1)
    url = f"http://127.0.0.1:{port}"
    tokens = {name: secrets.token_urlsafe(16) for name in TRADES}
    rulings: dict[str, set[str]] = {}

    def private(answers: dict[str, dict[str, Any]]) -> dict[str, Any]:
        nonlocal rulings
        rulings = zone_rulings(answers, rulings)
        return {t: {"useAlternate": sorted(rulings.get(t, ()))} for t in TRADES}

    board = Board(world.notice, UNITS, {k: t for t, k in tokens.items()}, private)

    async def company(name: str) -> None:
        if world.situation == "starts-late" and name == world.who:
            await asyncio.sleep(LATE)

        async def decide(view: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
            world.said.append(Message("contractor", name, json.dumps(view)))
            takes, answer = await world.trades[name].decide(
                view["notice"], view["posts"], view["forYou"]["useAlternate"]
            )
            world.said.append(Message(name, "contractor", json.dumps(answer)))
            world.requests += 1
            return takes, answer

        login = {"Authorization": f"Bearer {tokens[name]}"}
        async with TacoClient(agent_url=url, headers=login, timeout=60) as client:
            await follow(client, decide)

    app = board.server(card("job board", url, "read-board")).app
    async with serving({port: app}):
        jobs = [asyncio.create_task(company(name)) for name in TRADES]
        got = await board.settle(DEADLINE)
        await asyncio.gather(*jobs)
    world.requests += board.reads
    named = got.not_looked + [f"nobody takes {p['kind']}" for p in got.unclaimed]
    named += [f"two take {p['kind']}" for p in got.contested]
    return got.answers, got.complete, named


# ---------------------------------------------------------------------------


def private_seen(world: World) -> int:
    """Prices, zones and names of one company in what another one was sent."""
    count = 0
    for m in world.said:
        if m.sender != "contractor":
            continue
        data = json.loads(m.text)
        text = json.dumps(data.get("posts", data.get("needs")))
        for other in TRADES:
            if other == m.receiver:
                continue
            packages = world.case.private[other]["packages"]
            facts = {p["zone"] for p in packages} | {other}
            facts |= {
                str(r["cost"]) for p in packages for v in p["prices"].values() for r in v.values()
            }
            count += sum(f in text for f in facts)
    return count


async def run(
    setup: str, case: Case, situation: str, who: str | None = None, seed: int | None = None
) -> Run:
    world = make_world(case, situation, who, seed)
    started = time.monotonic()
    if setup == "board":
        answers, complete, named = await read_the_board(world)
    elif setup == "list-first":
        answers, complete, named = await ask_with_shared_work(world)
    elif setup == "no-waiting":
        answers, complete, named = await ask_without_waiting(world)
    else:
        answers, complete, named = await ask_in_rounds(world, everyone=setup == "everyone")
    seconds = time.monotonic() - started
    result = score(case, Answer(impacts=_impacts(answers), messages=world.said))
    exact = _impacts(answers) == {t: replace(i) for t, i in case.truth.items()}
    assert result.solved == exact, "the 2% margin decided a scripted run"
    return Run(
        setup=setup,
        situation=situation,
        case=case.id,
        who=who,
        solved=exact,
        complete=complete,
        named=named,
        thoughts=sum(t.thoughts for t in world.trades.values()),
        requests=world.requests,
        seconds=round(seconds, 3),
        private_seen=private_seen(world),
    )


def affected(case: Case) -> list[str]:
    return [t for t in TRADES if t != case.lead and case.truth[t].affected]


__all__ = ["SETUPS", "SITUATIONS", "Impact", "Run", "affected", "run"]
