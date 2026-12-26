"""A practice supplier: a TACO agent to try your own agent against.

Send it a materials list (``bom-v1``) and it answers with a made-up quote
(``quote-v1``). Add ``"practice": "<situation>"`` to the list and it behaves
the way another company's agent sometimes does: late, with a question, waiting
for a person, or with an answer that is not right.

It uses no AI model, calls nobody and needs no key or account.

Run:
    pip install "taco-agent[all]"
    python -m practice_agent.agent        # from examples/
    curl -s http://127.0.0.1:8090/example-bom.json > bom.json
    taco send http://127.0.0.1:8090 material-procurement bom.json
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any

import uvicorn
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import ValidationError
from taco import (
    A2AServer,
    AgentCapabilities,
    Artifact,
    ConstructionAgentCard,
    ConstructionSkill,
    InputRequired,
    Role,
    TacoTaskError,
    Task,
    all_input,
    make_artifact,
    make_data_part,
    request_approval,
)
from taco.schemas import BOMV1

from .guard import Guard, ShortMemory

logger = logging.getLogger("practice_agent")

TASK_TYPE = "material-procurement"
MAX_LINES = 50
MAX_QUANTITY = 1_000_000
MAX_ANSWERS = 5
MAX_WAITING = 200  # handlers that are waiting, over all callers

SITUATIONS = {
    "slow": "Answers after 20 seconds. Try a deadline, or cancel it.",
    "question": "Asks when you need the material (neededOnSite) before it answers.",
    "approval": "Waits 8 seconds for a pretend person, who approves a firm offer.",
    "rejected": "Waits 8 seconds for a pretend person, who says no.",
    "fails": "Fails, with a reason.",
    "incomplete": "A valid quote that leaves out the last line you asked for.",
    "invalid": "Says it is done, but the answer does not follow quote-v1.",
}
SLOW_SECONDS = 20.0
APPROVAL_SECONDS = 8.0

EXAMPLE_BOM = {
    "projectId": "PRACTICE-001",
    "trade": "mechanical",
    "csiDivision": "23",
    "lineItems": [
        {
            "id": "1",
            "description": "Rooftop unit, 25 ton",
            "quantity": 2,
            "unit": "EA",
        },
        {
            "id": "2",
            "description": "Rectangular duct, galvanized, 24x12 in",
            "quantity": 480,
            "unit": "LF",
        },
        {
            "id": "3",
            "description": "Fire damper, 24x12 in",
            "quantity": 6,
            "unit": "EA",
        },
    ],
    "metadata": {"generatedBy": "example", "generatedAt": "2026-12-26T09:00:00Z"},
}


def read_bom(sent: dict[str, Any]) -> BOMV1:
    """The materials list, or an error that says what to fix."""
    try:
        bom = BOMV1.model_validate(sent)
    except ValidationError as exc:
        problems = exc.errors(include_input=False, include_url=False)
        # Names of fields only: a message about a value would repeat the value.
        listed = "; ".join(
            f"{'.'.join(str(step) for step in p['loc'])[:80] or 'the list'}: "
            f"{'missing' if p['type'] == 'missing' else 'not as bom-v1 says'}"
            for p in problems[:5]
        )
        more = f"; and {len(problems) - 5} more" if len(problems) > 5 else ""
        raise TacoTaskError(f"This is not a valid bom-v1. {listed}{more}") from None
    if not bom.line_items:
        raise TacoTaskError("The materials list has no lineItems")
    if len(bom.line_items) > MAX_LINES:
        raise TacoTaskError(f"This practice agent takes up to {MAX_LINES} lineItems")
    for n, line in enumerate(bom.line_items):
        if not math.isfinite(line.quantity) or not 0 < line.quantity <= MAX_QUANTITY:
            raise TacoTaskError(
                f"lineItems.{n}.quantity must be more than 0 and at most {MAX_QUANTITY}"
            )
    return bom


def make_quote(bom: BOMV1, *, needed: date | None = None) -> dict[str, Any]:
    """A quote whose prices are made up: the same description always costs the same."""
    now = datetime.now(timezone.utc)
    lines = []
    for line in bom.line_items:
        number = int.from_bytes(hashlib.sha256(line.description.encode()).digest()[:4], "big")
        price = 5 + number % 19_500 / 100
        days = 5 + number % 40
        late = needed is not None and now.date() + timedelta(days=days) > needed
        lines.append(
            {
                "bomItemId": line.id,
                "description": line.description,
                "quantity": line.quantity,
                "unit": line.unit,
                "unitPrice": round(price, 2),
                "extendedPrice": round(price * line.quantity, 2),
                "manufacturer": "Example Manufacturing",
                "partNumber": f"EXAMPLE-{number % 10_000:04d}",
                "leadTimeDays": days,
                "availability": "in-stock" if days < 15 else "made-to-order",
                "notes": "Made-up price." + (" Later than you need it." if late else ""),
            }
        )
    subtotal = round(sum(line["extendedPrice"] for line in lines), 2)
    tax = round(subtotal * 0.08, 2)
    return {
        "projectId": bom.project_id,
        "supplierName": "TACO Practice Supplier (not a real company)",
        "quoteNumber": f"PRACTICE-{now:%Y%m%d-%H%M%S}",
        "validUntil": (now.date() + timedelta(days=30)).isoformat(),
        "lineItems": lines,
        "summary": {
            "subtotal": subtotal,
            "taxRate": 0.08,
            "taxAmount": tax,
            "freight": 250,
            "total": round(subtotal + tax + 250, 2),
        },
        "terms": {
            "paymentTerms": "None: this is practice",
            "deliveryMethod": "Nothing will be delivered",
            "warranty": "None",
            "returnPolicy": "None",
        },
        "metadata": {
            "generatedBy": "taco-practice-supplier",
            "generatedAt": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
        },
    }


def as_artifact(quote: dict[str, Any]) -> Artifact:
    return make_artifact(
        parts=[make_data_part(quote)],
        name="practice-quote",
        description="A made-up quote. Nothing here is a real price or offer.",
        metadata={"schema": "quote-v1"},
    )


class PracticeSupplier:
    """The agent. ``app`` is what a web server runs."""

    def __init__(
        self,
        url: str,
        *,
        slow: float = SLOW_SECONDS,
        approval: float = APPROVAL_SECONDS,
        **limits: Any,
    ) -> None:
        self.slow = slow
        self.approval = approval
        self._waiting = 0
        card = ConstructionAgentCard(
            name="TACO Practice Supplier",
            description=(
                "An agent to try your own agent against. It quotes made-up prices for "
                'a bom-v1 materials list. Add "practice" to the list to see it be late, ask '
                "a question, wait for a person or answer wrongly: "
                + ", ".join(SITUATIONS)
                + ". Do not send real project data."
            ),
            url=url,
            trade="mechanical",
            csi_divisions=["22", "23"],
            skills=[
                ConstructionSkill(
                    id="practice-quote",
                    name="Practice quote",
                    description="Quotes made-up prices for a materials list",
                    task_type=TASK_TYPE,
                    input_schema="bom-v1",
                    output_schema="quote-v1",
                )
            ],
        ).to_a2a()
        # Callers can follow a task as it goes. The card says no otherwise.
        card.capabilities = AgentCapabilities(streaming=True)
        self.server = A2AServer(card, task_store=ShortMemory())
        self.server.register_handler(TASK_TYPE, self.handle)
        self.app = self.server.app
        self.app.get("/")(self._welcome)
        self.app.get("/example-bom.json")(self._example)
        self.app.add_middleware(Guard, **limits)
        # Outermost, so that a web page can also read a refusal. There are no
        # cookies or accounts, so any page may call this agent.
        self.app.add_middleware(
            CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
        )

    async def _welcome(self) -> PlainTextResponse:
        base = self.server.agent_card.url
        listed = "\n".join(f"  {name:<11}{what}" for name, what in SITUATIONS.items())
        return PlainTextResponse(
            "TACO Practice Supplier\n\n"
            "This is an AI-agent endpoint, not a website. Send it a materials list and it\n"
            "answers with a made-up quote. Do not send real project data.\n\n"
            '  pip install "taco-agent[all]"\n'
            f"  curl -s {base}/example-bom.json | taco send {base} {TASK_TYPE}\n\n"
            'Add "practice" to the materials list to try a harder case:\n\n'
            f"{listed}\n\n"
            "Guide: https://taco-protocol.com/docs/getting-started/practice-agent\n"
        )

    async def _example(self) -> JSONResponse:
        return JSONResponse(EXAMPLE_BOM)

    async def handle(self, task: Task, _: dict[str, Any]) -> Artifact:
        sent = all_input(task)
        situation = sent.pop("practice", None)
        if situation is not None and situation not in SITUATIONS:
            raise TacoTaskError(f'"practice" must be one of: {", ".join(SITUATIONS)}')
        ended = "stopped"
        try:
            artifact = await self._answer(task, situation, sent)
            ended = "answered"
            return artifact
        except InputRequired:
            ended = "asked"
            raise
        except TacoTaskError:
            ended = "refused"
            raise
        except Exception as exc:
            # The text of an unexpected error may repeat what the caller sent,
            # so only its kind is logged.
            ended = f"broke ({type(exc).__name__})"
            raise TacoTaskError("Something went wrong on our side") from None
        finally:
            logger.info("practice=%s %s", situation or "none", ended)

    async def _answer(self, task: Task, situation: str | None, sent: dict[str, Any]) -> Artifact:
        bom = read_bom(sent)
        if situation == "fails":
            raise TacoTaskError("We do not deliver to this area")
        if situation == "slow":
            with self._one_more_waiting():
                await asyncio.sleep(self.slow)
        if situation == "question":
            return as_artifact(make_quote(bom, needed=self._needed(task, sent)))
        if situation == "incomplete":
            if len(bom.line_items) < 2:
                raise TacoTaskError("Send two or more lineItems, so that one can be left out")
            bom.line_items.pop()
        quote = make_quote(bom)
        if situation == "invalid":
            del quote["summary"]
            quote["lineItems"][0]["unitPrice"] = "call us"
        if situation in ("approval", "rejected"):
            with self._one_more_waiting():
                yes = situation == "approval"
                person = asyncio.create_task(self._pretend_person(task.id, yes))
                try:
                    return await request_approval(as_artifact(quote))
                finally:
                    person.cancel()
        return as_artifact(quote)

    @staticmethod
    def _needed(task: Task, sent: dict[str, Any]) -> date:
        try:
            return date.fromisoformat(sent["neededOnSite"])
        except (KeyError, TypeError, ValueError):
            pass
        if sum(m.role == Role.user for m in task.history or []) > MAX_ANSWERS:
            raise TacoTaskError("No usable neededOnSite after several questions")
        raise InputRequired(
            "When do you need this on site? Answer with neededOnSite, a date like 2027-03-01.",
            data={"missing": ["neededOnSite"]},
        )

    @contextmanager
    def _one_more_waiting(self) -> Iterator[None]:
        if self._waiting >= MAX_WAITING:
            raise TacoTaskError("Too many callers are waiting right now. Try again in a minute.")
        self._waiting += 1
        try:
            yield
        finally:
            self._waiting -= 1

    async def _pretend_person(self, task_id: str, yes: bool) -> None:
        """Stands in for the person who decides at a real supplier."""
        await asyncio.sleep(self.approval)
        for waiting in self.server.pending_approvals():
            if waiting.task_id == task_id:
                name = "Practice approver (not a real person)"
                if yes:
                    self.server.approve(waiting.approval_id, person=name)
                else:
                    self.server.reject(waiting.approval_id, person=name)


def quiet_logs() -> None:
    """Log what kind of request came in, never what was in it or from whom."""
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
    logger.setLevel(logging.INFO)
    # On a bad request the A2A library logs the error with the caller's data in it.
    logging.getLogger("a2a").setLevel(logging.CRITICAL)


def web_server(app: Any, *, host: str, port: int) -> uvicorn.Server:
    return uvicorn.Server(
        uvicorn.Config(
            app,
            host=host,
            port=port,
            access_log=False,
            server_header=False,
            # uvicorn believes X-Forwarded-For from this machine by default.
            # Guard decides whose word counts for the caller's address.
            proxy_headers=False,
            timeout_graceful_shutdown=5,
        )
    )


if __name__ == "__main__":
    quiet_logs()
    port = int(os.getenv("PORT", "8090"))
    supplier = PracticeSupplier(
        os.getenv("PUBLIC_URL", f"http://127.0.0.1:{port}"),
        address_header=os.getenv("CLIENT_ADDRESS_HEADER", ""),
    )
    web_server(supplier.app, host=os.getenv("HOST", "127.0.0.1"), port=port).run()
