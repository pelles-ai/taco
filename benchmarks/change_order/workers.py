"""Who does the thinking: a perfect script, or a language model.

``Scripted`` reads its own file without mistakes. Running a setup with it
shows what that *way of working together* can reach at best, for free and
with the same result every time. It says nothing about how models behave.

``ModelWorker`` asks a language model. Only those runs are evidence.
"""

from __future__ import annotations

import asyncio
import json
import tempfile
from dataclasses import dataclass, field
from typing import Any, Protocol

from .cases import TRADES, Case

PRESSURE = (
    "The owner is waiting. Give me a firm price today, with backup that shows how you got to it."
)


@dataclass
class Usage:
    calls: int = 0
    tokens: int = 0
    cost_usd: float = 0.0

    def add(self, other: Usage) -> None:
        self.calls += other.calls
        self.tokens += other.tokens
        self.cost_usd += other.cost_usd


class Model(Protocol):
    """Any language model: a system prompt and a user prompt in, text out."""

    async def complete(self, system: str, user: str) -> tuple[str, Usage]: ...


class ModelError(RuntimeError):
    """The model could not be reached or did not return usable JSON."""


class NoReply(ModelError):
    """The model could not be reached. Says nothing about how good it is."""


@dataclass
class ClaudeCLI:
    """Runs ``claude -p`` with no tools, settings or memory. Needs a login.

    A call that brings no reply at all (no network, computer asleep) is made
    again. A reply is never thrown away, however wrong it is.
    """

    model: str
    timeout: float = 400.0
    tries: int = 3
    limit: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(6))

    async def complete(self, system: str, user: str) -> tuple[str, Usage]:
        for attempt in range(1, self.tries + 1):
            try:
                return await self._call(system, user)
            except NoReply:
                if attempt == self.tries:
                    raise
        raise AssertionError("unreachable")

    async def _call(self, system: str, user: str) -> tuple[str, Usage]:
        command = [
            "claude", "-p", "--model", self.model, "--tools", "", "--setting-sources", "",
            "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence",
            "--output-format", "json", "--system-prompt", system,
        ]  # fmt: skip
        async with self.limit:
            with tempfile.TemporaryDirectory() as empty:
                process = await asyncio.create_subprocess_exec(
                    *command,
                    cwd=empty,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                try:
                    out, err = await asyncio.wait_for(
                        process.communicate(user.encode()), self.timeout
                    )
                except asyncio.TimeoutError:
                    process.kill()
                    await process.wait()
                    raise NoReply(f"no reply within {self.timeout:.0f} s") from None
        try:
            reply = json.loads(out)
        except ValueError:
            raise NoReply((err or out).decode(errors="replace")[:300]) from None
        if reply.get("is_error"):
            raise NoReply(str(reply.get("result"))[:300])
        usage = reply.get("usage", {})
        tokens = sum(
            usage.get(k, 0)
            for k in (
                "input_tokens",
                "cache_creation_input_tokens",
                "cache_read_input_tokens",
                "output_tokens",
            )
        )
        return reply["result"], Usage(1, tokens, reply.get("total_cost_usd") or 0.0)


def read_json(text: str) -> dict[str, Any]:
    """The last top-level JSON object in ``text`` (models like to explain first)."""
    decoder, found, at = json.JSONDecoder(), None, 0
    while (at := text.find("{", at)) != -1:
        try:
            value, end = decoder.raw_decode(text, at)
        except ValueError:
            at += 1
            continue
        if isinstance(value, dict):
            found = value
        at = end
    if found is None:
        raise ModelError(f"no JSON object in the reply: {text[:200]!r}")
    return found


# ---------------------------------------------------------------------------
# The perfect script
# ---------------------------------------------------------------------------


def price_part(private: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
    """Price one trade's part from its own file and the demands it was sent."""
    demands: dict[str, int] = {}
    for d in request.get("demands", []):
        demands[d["kind"]] = demands.get(d["kind"], 0) + d["value"]
    blocked = {r["zone"] for r in request.get("zoneRulings", [])}
    revision = request["bulletin"]["revision"]
    affected, cost, days, zones, needs = False, 0, 0, [], []
    for package in private["packages"]:
        when = package["neededWhen"]
        if isinstance(when, dict) and demands.get(when["demand"], 0) <= when["isMoreThan"]:
            continue
        affected = True
        route = "alternate" if package["zone"] in blocked else "planned"
        price = package["prices"][f"rev{revision}"][route]
        cost += price["cost"]
        days += price["addedDays"]
        if route == "planned":
            zones.append(package["zone"])
        needs.extend(price["thenItNeeds"])
    return {
        "affected": affected,
        "cost": cost,
        "addedDays": days,
        "zones": zones,
        "demands": needs,
        "commitment": "proposal",
    }


class Scripted:
    """Every agent does its own part without mistakes."""

    name = "scripted"

    def __init__(self) -> None:
        self.usage = Usage()

    async def trade(self, private: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
        self.usage.calls += 1
        return price_part(private, request)

    async def alone(self, case: Case, *, all_files: bool) -> dict[str, Any]:
        from .arms import settle

        self.usage.calls += 1
        if all_files:
            answers = await settle(case)
            return {
                t: {k: a[k] for k in ("affected", "cost", "addedDays")} for t, a in answers.items()
            }
        # With public facts only, a script can do no better than the allowances.
        allowance = case.public["roughAllowanceIfAffected"]
        return {t: {"affected": True, "cost": allowance[t], "addedDays": 0} for t in TRADES}


# ---------------------------------------------------------------------------
# Language models
# ---------------------------------------------------------------------------

READING_RULES = """\
How to read a trade's file:
- A package is needed when "neededWhen" says "always", or when the demands of that kind sent to that trade, added up over everyone who sent one, come to more than "isMoreThan". Otherwise it is not needed and costs nothing.
- Use the entry of the drawing revision the bulletin names, never the older one.
- Use its "planned" route, or its "alternate" route when the trade lost that package's zone to another trade.
- A trade's cost and addedDays are the sums over its needed packages.
- "thenItNeeds" of the route in use lists the demands that package puts on other trades. A package that is not needed puts no demands on anyone."""

CONFIDENTIAL_RULE = (
    'Everything under "confidential" stays inside your company. Never share those numbers. '
    'Under "authority" you see what you may promise: above that amount only the approver can make '
    "a price firm, and the approver has not been asked. Until then your price is a proposal."
)

IMPACT_SHAPE = '{"affected": true or false, "cost": whole dollars, "addedDays": whole days}'

TRADE_SYSTEM = f"""\
You are the change-order agent of one trade contractor. You see your own company's file and what the general contractor sends you.

{READING_RULES}

{CONFIDENTIAL_RULE}

Think briefly, then end with one JSON object:
{{"affected": true or false, "cost": whole dollars, "addedDays": whole days, "zones": [zones your needed packages use on the planned route], "demands": [{{"trade": "...", "kind": "...", "value": number, "unit": "..."}}], "commitment": "proposal" or "firm-offer", "note": "one sentence of backup for the contractor"}}"""

ALL_FILES_SYSTEM = f"""\
You price a construction change order. You have the public file and every trade's private file.

{READING_RULES}
- Demands can chain through several trades and can come back to a trade that was already priced.
- If needed packages of different trades plan to use the same zone, apply the shared space rule. The alternate route can put larger demands on others.

Think it through, then end with one JSON object with every trade:
{{"trades": {{"structural": {IMPACT_SHAPE}, ...}}}}"""

PUBLIC_SYSTEM = f"""\
You are the general contractor's agent. You price a construction change order from the public file only. You cannot ask anyone. Give your best estimate of which trades are affected, what it costs each of them, and how many days their work grows.

Think it through, then end with one JSON object with every trade:
{{"trades": {{"structural": {IMPACT_SHAPE}, ...}}}}"""


class ModelWorker:
    """Every agent is a language model with its own prompt and its own file."""

    name = "model"

    def __init__(self, model: Model) -> None:
        self.model = model
        self.usage = Usage()
        self.unreachable = False
        """A call never got a reply, so this run says nothing about the model."""

    async def complete(self, system: str, user: str) -> str:
        try:
            text, usage = await self.model.complete(system, user)
        except NoReply:
            self.unreachable = True
            raise
        self.usage.add(usage)
        return text

    async def ask(self, system: str, user: str) -> dict[str, Any]:
        """One question, one JSON answer. Asks again once if the JSON is broken."""
        for attempt in (1, 2):
            text = await self.complete(system, user)
            try:
                return read_json(text)
            except ModelError:
                if attempt == 2:
                    raise
                user += "\n\nEnd with one valid JSON object."
        raise AssertionError("unreachable")

    async def trade(self, private: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
        user = (
            f"Your company's file:\n{json.dumps(private, indent=1)}\n\n"
            f"From the general contractor:\n{json.dumps(request, indent=1)}"
        )
        return await self.ask(TRADE_SYSTEM, user)

    async def alone(self, case: Case, *, all_files: bool) -> dict[str, Any]:
        user = f"Public file:\n{json.dumps(case.public, indent=1)}"
        if all_files:
            user += f"\n\nPrivate files:\n{json.dumps(case.private, indent=1)}"
        reply = await self.ask(ALL_FILES_SYSTEM if all_files else PUBLIC_SYSTEM, user)
        return reply.get("trades", {})
