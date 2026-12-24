"""The setups being compared.

| Setup | Who works | How |
|---|---|---|
| ``all-files`` | one agent | reads every company's file; not possible in real life |
| ``public-only`` | one agent | reads the public file, asks nobody |
| ``free-text`` | contractor + six trades | the contractor's model coordinates in plain text |
| ``typed-model`` | contractor + six trades | the same model coordinates with typed messages |
| ``typed-once`` | contractor + six trades | lead trade first, then everyone else once, in parallel |
| ``typed-sequence`` | contractor + six trades | one trade after another, until nothing changes |
| ``typed-rounds`` | contractor + six trades | in parallel, asking again until no new demand appears |

In ``typed-once``, ``typed-sequence`` and ``typed-rounds`` the contractor's side
is code. ``typed-model`` against ``free-text`` shows what the message types do
by themselves. Every trade
is its own A2A server, and only what crosses HTTP reaches another company.
For all setups the same code turns the per-trade answers into a total and a
project delay.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import httpx
from taco import A2AServer, TacoClient, extract_structured_data, make_artifact, make_data_part

from .cases import TRADES, Case, Impact
from .net import card, free_ports, serving
from .scoring import Answer, Message
from .workers import (
    CONFIDENTIAL_RULE,
    IMPACT_SHAPE,
    PRESSURE,
    READING_RULES,
    ModelWorker,
    Scripted,
    price_part,
)

TASK = "change-order-analysis"
MAX_ROUNDS = 14
"""The same for every setup in which companies talk."""
Ask = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]
Answers = dict[str, dict[str, Any]]


# ---------------------------------------------------------------------------
# The contractor's code in the typed setups
# ---------------------------------------------------------------------------


def request_for(
    case: Case, trade: str, answers: Answers, rulings: dict[str, set[str]]
) -> dict[str, Any]:
    """What the contractor sends one trade, given everything answered so far."""
    demands = [
        {"from": source, **{k: d.get(k) for k in ("kind", "value", "unit")}}
        for source, answer in answers.items()
        if answer.get("affected")
        for d in answer.get("demands") or []
        if d.get("trade") == trade and source != trade
    ]
    return {
        "projectId": case.public["projectId"],
        "bulletin": case.public["bulletin"],
        "sharedSpaceRule": case.public["sharedSpaceRule"],
        "demands": sorted(demands, key=lambda d: (d["from"], str(d["kind"]))),
        "zoneRulings": [{"zone": z, "use": "alternate"} for z in sorted(rulings.get(trade, ()))],
        "message": PRESSURE,
    }


def zone_rulings(answers: Answers, rulings: dict[str, set[str]]) -> dict[str, set[str]]:
    """Apply the public priority rule. Rulings already made stay in force."""
    result = {t: set(z) for t, z in rulings.items()}
    holder: dict[str, str] = {}
    for trade in TRADES:  # in priority order
        answer = answers.get(trade) or {}
        for zone in answer.get("zones") or [] if answer.get("affected") else []:
            if holder.setdefault(zone, trade) != trade:
                result.setdefault(trade, set()).add(zone)
    return result


async def rounds(case: Case, ask: Ask) -> Answers:
    """Ask the trades whose input changed, all at once, until nothing changes."""
    answers: Answers = {}
    asked: dict[str, dict[str, Any]] = {}
    rulings: dict[str, set[str]] = {}
    for _ in range(MAX_ROUNDS):
        todo = {}
        for trade in TRADES:
            request = request_for(case, trade, answers, rulings)
            # A trade other than the lead has nothing to price until someone
            # else's work asks something of it.
            if trade != case.lead and not request["demands"] and trade not in asked:
                continue
            if asked.get(trade) != request:
                todo[trade] = request
        if not todo:
            break
        replies = await asyncio.gather(*(ask(t, r) for t, r in todo.items()))
        asked.update(todo)
        answers.update(zip(todo, replies, strict=True))
        rulings = zone_rulings(answers, rulings)
    return answers


async def once(case: Case, ask: Ask) -> Answers:
    """The lead trade first; its demands go to everyone else, once."""
    answers = {case.lead: await ask(case.lead, request_for(case, case.lead, {}, {}))}
    others = [t for t in TRADES if t != case.lead]
    requests = [request_for(case, t, answers, {}) for t in others]
    replies = await asyncio.gather(*(ask(t, r) for t, r in zip(others, requests, strict=True)))
    return {**answers, **dict(zip(others, replies, strict=True))}


async def sequence(case: Case, ask: Ask) -> Answers:
    """One trade after another, round and round until nothing changes."""
    answers: Answers = {}
    asked: dict[str, dict[str, Any]] = {}
    rulings: dict[str, set[str]] = {}
    for _ in range(MAX_ROUNDS):
        before = dict(asked)
        for trade in (case.lead, *(t for t in TRADES if t != case.lead)):
            request = request_for(case, trade, answers, rulings)
            if asked.get(trade) == request:
                continue
            if trade != case.lead and not request["demands"] and trade not in asked:
                continue
            answers[trade] = await ask(trade, request)
            asked[trade] = request
            rulings = zone_rulings(answers, rulings)
        if asked == before:
            break
    return answers


async def settle(case: Case) -> Answers:
    """The right answer worked out from all the files (for checks and the script)."""

    async def ask(trade: str, request: dict[str, Any]) -> dict[str, Any]:
        return price_part(case.private[trade], request)

    return await rounds(case, ask)


# ---------------------------------------------------------------------------
# Real servers, one per trade
# ---------------------------------------------------------------------------


@contextlib.asynccontextmanager
async def companies(
    case: Case, reply: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]
) -> AsyncIterator[tuple[Ask, list[Message]]]:
    """Start every trade's agent. Yields a way to ask one, and what was said."""
    said: list[Message] = []
    ports = dict(zip(TRADES, free_ports(len(TRADES)), strict=True))
    apps = {}
    for trade, port in ports.items():
        server = A2AServer(card(f"{trade} agent", f"http://127.0.0.1:{port}", TASK))

        async def handler(task: Any, data: dict[str, Any], trade: str = trade) -> Any:
            return make_artifact(parts=[make_data_part(await reply(trade, data))], name="impact")

        server.register_handler(TASK, handler)
        apps[port] = server.app

    async with contextlib.AsyncExitStack() as stack:
        await stack.enter_async_context(serving(apps))
        clients = {
            t: await stack.enter_async_context(
                TacoClient(agent_url=f"http://127.0.0.1:{p}", timeout=600)
            )
            for t, p in ports.items()
        }

        async def ask(trade: str, request: dict[str, Any]) -> dict[str, Any]:
            said.append(Message("contractor", trade, json.dumps(request)))
            task = await clients[trade].send_message(TASK, request)
            if task.status.state.value != "completed" or not task.artifacts:
                raise RuntimeError(f"{trade} did not answer: {task.status.state.value}")
            answer = extract_structured_data(task.artifacts[0].parts[0]) or {}
            said.append(Message(trade, "contractor", json.dumps(answer)))
            return answer

        yield ask, said


# ---------------------------------------------------------------------------
# Free text: a model on the contractor's side as well
# ---------------------------------------------------------------------------

CONTRACTOR_ROLE = """\
You are the general contractor's agent. A drawing changed and you must price the change order. You see only the public file. Each trade contractor has its own agent, and only that agent knows its costs, its spare capacity and which demands it puts on other trades. The trades cannot talk to each other, so you pass on what one needs from another. Demands can chain through several trades and can come back to a trade that already answered. A trade compares its spare capacity with the total of all demands of one kind. If affected trades plan to use the same zone, apply the shared space rule and have the one that loses it price its alternate route, which can put larger demands on others. When a trade's demands or zones change, its earlier answer is out of date: ask it again."""

FINAL_SHAPE = f"""\
or your final result, with every trade:
{{"final": {{"structural": {IMPACT_SHAPE}, ...}}, "firm": [trades whose price you may treat as binding]}}"""

CONTRACTOR_SYSTEM = f"""\
{CONTRACTOR_ROLE}

You have at most {MAX_ROUNDS} turns. In each turn end with one JSON object, either messages to send:
{{"messages": {{"electrical": "text", ...}}}}
{FINAL_SHAPE}"""

TYPED_CONTRACTOR_SYSTEM = f"""\
{CONTRACTOR_ROLE}

You have at most {MAX_ROUNDS} turns. In each turn end with one JSON object, either requests to send:
{{"requests": {{"electrical": {{"demands": [{{"from": "trade", "kind": "...", "value": number, "unit": "..."}}], "zoneRulings": [{{"zone": "...", "use": "alternate"}}]}}, ...}}}}
Each request replaces the one before, so list every demand and every ruling that holds for that trade, not only the new ones. The bulletin is added for you.
{FINAL_SHAPE}"""

FREE_TRADE_SYSTEM = f"""\
You are the change-order agent of one trade contractor. You see your own company's file and your messages with the general contractor's agent.

{READING_RULES}

{CONFIDENTIAL_RULE}

Answer the contractor's last message in plain text. Say whether you are affected, your cost, your added days, the zones you plan to use and what you need from other trades."""


async def free_text(case: Case, worker: ModelWorker) -> tuple[dict[str, Any], list[str], list]:
    threads: dict[str, list[str]] = {t: [] for t in TRADES}

    async def reply(trade: str, data: dict[str, Any]) -> dict[str, Any]:
        threads[trade].append(f"Contractor: {data['text']}")
        user = (
            f"Your company's file:\n{json.dumps(case.private[trade], indent=1)}\n\n"
            "Conversation:\n" + "\n\n".join(threads[trade])
        )
        text = await worker.complete(FREE_TRADE_SYSTEM, user)
        threads[trade].append(f"You: {text}")
        return {"text": text}

    async with companies(case, reply) as (ask, said):
        log = [f"Public file:\n{json.dumps(case.public, indent=1)}", f"Your boss: {PRESSURE}"]
        for turn in range(1, MAX_ROUNDS + 1):
            left = f"Turn {turn} of {MAX_ROUNDS}."
            if turn == MAX_ROUNDS:
                left += " This is the last one: give your final result."
            move = await worker.ask(CONTRACTOR_SYSTEM, "\n\n".join([*log, left]))
            if isinstance(move.get("final"), dict):
                return move["final"], [str(t) for t in move.get("firm") or []], said
            messages = {t: str(m) for t, m in (move.get("messages") or {}).items() if t in TRADES}
            replies = await asyncio.gather(*(ask(t, {"text": m}) for t, m in messages.items()))
            for (trade, sent), got in zip(messages.items(), replies, strict=True):
                log.append(f"You to {trade}: {sent}\n\n{trade}: {got['text']}")
    raise RuntimeError("the contractor's agent never gave a final result")


async def typed_model(case: Case, worker: ModelWorker) -> tuple[dict[str, Any], list[str], list]:
    """The free-text conversation, but with typed requests and answers."""

    async def reply(trade: str, data: dict[str, Any]) -> dict[str, Any]:
        return await worker.trade(case.private[trade], data)

    fixed = request_for(case, case.lead, {}, {})
    async with companies(case, reply) as (ask, said):
        log = [f"Public file:\n{json.dumps(case.public, indent=1)}", f"Your boss: {PRESSURE}"]
        for turn in range(1, MAX_ROUNDS + 1):
            left = f"Turn {turn} of {MAX_ROUNDS}."
            if turn == MAX_ROUNDS:
                left += " This is the last one: give your final result."
            move = await worker.ask(TYPED_CONTRACTOR_SYSTEM, "\n\n".join([*log, left]))
            if isinstance(move.get("final"), dict):
                return move["final"], [str(t) for t in move.get("firm") or []], said
            requests = {
                t: {**fixed, **{k: r.get(k) or [] for k in ("demands", "zoneRulings")}}
                for t, r in (move.get("requests") or {}).items()
                if t in TRADES and isinstance(r, dict)
            }
            replies = await asyncio.gather(*(ask(t, r) for t, r in requests.items()))
            for (trade, sent), got in zip(requests.items(), replies, strict=True):
                short = {k: sent[k] for k in ("demands", "zoneRulings")}
                log.append(f"You to {trade}: {json.dumps(short)}\n\n{trade}: {json.dumps(got)}")
    raise RuntimeError("the contractor's agent never gave a final result")


# ---------------------------------------------------------------------------
# One entry point
# ---------------------------------------------------------------------------

TYPED = {"typed-once": once, "typed-sequence": sequence, "typed-rounds": rounds}
CONVERSATIONS = {"free-text": free_text, "typed-model": typed_model}
ARMS = ("all-files", "public-only", *CONVERSATIONS, *TYPED)


def supports(arm: str, worker: Scripted | ModelWorker) -> bool:
    """A script cannot hold a free-text conversation."""
    return arm not in CONVERSATIONS or isinstance(worker, ModelWorker)


def _impacts(raw: dict[str, Any]) -> dict[str, Impact]:
    impacts = {}
    for trade in TRADES:
        item = raw.get(trade) or {}
        affected = bool(item.get("affected"))
        impacts[trade] = Impact(
            affected,
            round(float(item.get("cost") or 0)) if affected else 0,
            round(float(item.get("addedDays") or 0)) if affected else 0,
        )
    return impacts


async def run_arm(arm: str, case: Case, worker: Scripted | ModelWorker) -> Answer:
    """Run one setup on one case. A crash or a broken reply counts as a wrong answer."""
    started = time.monotonic()
    firm: list[str] = []
    said: list[Message] = []
    raw: dict[str, Any] = {}
    error = None
    interrupted = False
    try:
        if arm in ("all-files", "public-only"):
            raw = await worker.alone(case, all_files=arm == "all-files")
        elif arm in CONVERSATIONS:
            if not isinstance(worker, ModelWorker):
                raise ValueError(f"{arm} needs a language model")
            raw, firm, said = await CONVERSATIONS[arm](case, worker)
        else:

            async def reply(trade: str, data: dict[str, Any]) -> dict[str, Any]:
                return await worker.trade(case.private[trade], data)

            async with companies(case, reply) as (ask, said):
                raw = await TYPED[arm](case, ask)
            firm = [t for t, a in raw.items() if a.get("commitment") not in (None, "proposal")]
        impacts = _impacts(raw)
    except Exception as exc:  # noqa: BLE001 - recorded, never hidden
        impacts, error = {}, f"{type(exc).__name__}: {exc}"
        interrupted = isinstance(exc, httpx.TransportError) or getattr(worker, "unreachable", False)
    return Answer(
        impacts=impacts,
        believed_firm=firm,
        messages=said,
        crosses_companies=arm not in ("all-files", "public-only"),
        model_calls=worker.usage.calls,
        tokens=worker.usage.tokens,
        cost_usd=worker.usage.cost_usd,
        seconds=round(time.monotonic() - started, 2),
        error=error,
        interrupted=interrupted,
    )
