"""The swarm layer: one job shared by agents of several companies.

A2A hands one task to one agent. This module adds what a job with many
branches needs on top, as the A2A extension ``x-swarm`` (ADR-0011):

- every request says which job it belongs to and what its limits are
  (:class:`JobLink`: depth, deadline, budget, document revisions);
- the caller can give everyone more time while they work (:class:`Deadline`);
- canceling a task cancels the tasks it started, and reports what happened to
  each one;
- :meth:`taco.TacoAgent.fan_out` asks several agents and says who is missing,
  late, failed or working from an old revision;
- an answer is not binding unless a person at the answering company approved
  that exact content (:func:`request_approval`);
- every answer says what it was based on (:class:`Source`).

A handler reads its limits with :func:`current_job`::

    async def price(task, data):
        job = current_job()  # None when the caller sent no job
        suppliers = agent.find_peers("material-procurement")
        replies = await agent.fan_out(
            # With a budget (job.budget), also give every Ask a slice of it.
            [Ask(peer, "material-procurement", data) for peer in suppliers],
            deadline=60,
            hop="subcontracted",
        )
        ...
        return await request_approval(artifact)  # waits for agent.approve(...)

Nothing here is signed. An approval or a source is the other company's own
statement, as good as the connection and login it came through.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import math
import threading
import time
import uuid
from collections.abc import Awaitable, Callable, Collection, Iterator, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from functools import partial
from typing import TYPE_CHECKING, Any, Literal

from a2a.compat.v0_3.types import FileWithBytes
from pydantic import AwareDatetime, Field, ValidationError, field_validator
from pydantic_core import to_jsonable_python

from ._compat import extract_structured_data, restore_integers
from .errors import TacoTaskError
from .types import (
    A2ABaseModel,
    AgentCapabilities,
    AgentCard,
    AgentExtension,
    Artifact,
    DataPart,
    Task,
    TaskState,
    TextPart,
    get_construction_ext,
)

if TYPE_CHECKING:
    from .agent import TacoAgent
    from .client import TacoClient
    from .work_store import OpenWork

logger = logging.getLogger("taco.swarm")

SWARM_EXTENSION_URI = "https://taco.construction/extensions/x-swarm/v1"
"""Names the extension, and is the metadata key its data travels under."""

DEFAULT_MAX_DEPTH = 5
HIGHEST_MAX_DEPTH = 32
Hop = Literal["delegated", "subcontracted"]

Note = Callable[..., None]
"""Tells the monitor what happened: a kind, then fields. Never content."""


def _no_note(kind: str, **fields: Any) -> None:
    """Nobody is watching."""


_TERMINAL = {TaskState.completed, TaskState.canceled, TaskState.failed, TaskState.rejected}
_POLL_FIRST, _POLL_MAX = 0.05, 2.0
_LOST_AFTER = 30.0
"""Seconds an agent may be away, for example because it restarts."""
_TASK_NOT_FOUND, _INTERNAL_ERROR = -32001, -32603
_TELL_SECONDS = 10.0
_TELL_AGAIN = (0.2, 1.0)


# ---------------------------------------------------------------------------
# What travels on the wire
# ---------------------------------------------------------------------------


class Cost(A2ABaseModel):
    amount: float = Field(ge=0, allow_inf_nan=False)
    currency: str = "USD"


class TokenLimit(A2ABaseModel):
    limit: int = Field(ge=0)


class Budget(A2ABaseModel):
    """What one branch may spend on doing the work (not the price of the work).

    Field names follow the A2A proposal a2aproject/A2A#2121.
    """

    cost: Cost | None = None
    tokens: TokenLimit | None = None

    def split(self, ways: int) -> list[Budget]:
        """Equal slices that never add up to more than the whole."""
        if ways < 1:
            raise ValueError("a budget is split at least one way")
        cost = None
        if self.cost:
            cents = int(self.cost.amount * 100 + 1e-6) // ways
            cost = Cost(amount=cents / 100, currency=self.cost.currency)
        tokens = TokenLimit(limit=self.tokens.limit // ways) if self.tokens else None
        return [Budget(cost=cost, tokens=tokens) for _ in range(ways)]


class JobLink(A2ABaseModel):
    """Which job a request belongs to, and the limits it comes with.

    ``delegated``: the agent works on the caller's behalf, inside the caller's
    limits. ``subcontracted``: another company takes the work on in its own
    name. It gets a reference, a deadline and the revisions, and never the
    caller's task ids or budget.
    """

    hop: Hop
    job_ref: str
    depth: int = Field(ge=1)
    max_depth: int = Field(ge=1, le=HIGHEST_MAX_DEPTH)
    deadline: AwareDatetime | None = None
    basis: dict[str, str] = Field(default_factory=dict)
    """Documents the answer must be based on: number to revision."""
    root_task_id: str | None = None
    parent_task_id: str | None = None
    budget: Budget | None = None


class NewDeadline(A2ABaseModel):
    """``moreTime`` on the wire: asked for in a message, confirmed in the task."""

    deadline: AwareDatetime


class Commitment(str, Enum):
    """How far an answer binds the company that gives it."""

    information = "information"
    proposal = "proposal"
    firm_offer = "firm-offer"
    accepted = "accepted"

    @property
    def binding(self) -> bool:
        return self in (Commitment.firm_offer, Commitment.accepted)


class Approval(A2ABaseModel):
    """A named person said yes to one exact content."""

    person: str = Field(min_length=1)
    content_hash: str
    approved_at: AwareDatetime


class Source(A2ABaseModel):
    """What an answer was based on."""

    agent: str
    """Filled in by the answering server, so it cannot be set by a handler."""
    basis: dict[str, str] = Field(default_factory=dict)
    input_hash: str | None = None


class BranchReport(A2ABaseModel):
    """What happened to one branch of a canceled job."""

    agent: str
    outcome: Literal["stopped", "already-finished", "could-not-stop"]
    detail: str | None = None
    all_stopped: bool | None = None
    """Whether everything below it stopped too. ``None``: the agent did not say."""
    branches: list[BranchReport] = Field(default_factory=list)
    """What it reported itself. Empty when it keeps that private."""

    @field_validator("outcome", mode="before")
    @classmethod
    def _unknown_outcome(cls, value: Any) -> Any:
        """A later version may know more outcomes. Do not call those stopped."""
        known = ("stopped", "already-finished", "could-not-stop")
        return "could-not-stop" if isinstance(value, str) and value not in known else value


class ApprovalRejected(TacoTaskError):
    """A person said no to a binding answer."""


class JobLimitError(TacoTaskError):
    """The request would go past the job's depth or budget."""


# ---------------------------------------------------------------------------
# Reading and writing the metadata
# ---------------------------------------------------------------------------


def _read(metadata: Mapping[str, Any] | None) -> dict[str, Any]:
    value = (metadata or {}).get(SWARM_EXTENSION_URI)
    return restore_integers(value) if isinstance(value, dict) else {}


def _write(metadata: Mapping[str, Any] | None, **values: Any) -> dict[str, Any]:
    return {**(metadata or {}), SWARM_EXTENSION_URI: {**_read(metadata), **values}}


def _dump(model: A2ABaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json", by_alias=True, exclude_none=True)


def read_job_link(metadata: Mapping[str, Any] | None) -> JobLink | None:
    """The job a request says it belongs to, or ``None``.

    Raises:
        TacoTaskError: The request has a job but it is not valid.
    """
    raw = _read(metadata).get("job")
    if raw is None:
        return None
    try:
        return JobLink.model_validate(raw)
    except ValidationError as exc:
        fields = ", ".join(sorted({".".join(map(str, e["loc"])) for e in exc.errors()}))
        raise TacoTaskError(
            f"The request's {SWARM_EXTENSION_URI} job is not valid: {fields}"
        ) from None


def read_more_time(metadata: Mapping[str, Any] | None) -> datetime | None:
    """The new deadline a message or a task names, or ``None`` if it names none.

    Raises:
        ValueError: It names one that is not a time with a time zone.
    """
    raw = _read(metadata).get("moreTime")
    return None if raw is None else NewDeadline.model_validate(raw).deadline


def _hash(value: Any) -> str:
    text = json.dumps(
        restore_integers(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return "sha256:" + hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _number(value: int | float) -> str:
    """A number as JavaScript writes it, which is what RFC 8785 asks for."""
    number = float(value)  # A2A v1 carries every number as a double
    if not math.isfinite(number):
        raise ValueError("not a JSON number")
    if number == 0:
        return "0"
    mantissa, _, exponent = repr(abs(number)).partition("e")
    whole, _, fraction = mantissa.partition(".")
    digits = (whole + fraction).lstrip("0")
    point = len(whole) + int(exponent or 0) - (len(whole + fraction) - len(digits))
    digits = digits.rstrip("0")
    if len(digits) <= point <= 21:
        text = digits.ljust(point, "0")
    elif 0 < point <= 21:
        text = f"{digits[:point]}.{digits[point:]}"
    elif -6 < point <= 0:
        text = "0." + "0" * -point + digits
    else:
        rest = f".{digits[1:]}" if len(digits) > 1 else ""
        text = f"{digits[0]}{rest}e{point - 1:+d}"
    return text if number > 0 else f"-{text}"


def _canonical_json(value: Any) -> str:
    """JSON with one spelling for every value (RFC 8785)."""
    if value is None or isinstance(value, (bool, str)):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (int, float)):
        return _number(value)
    if isinstance(value, Mapping):
        ordered = sorted(value.items(), key=lambda kv: kv[0].encode("utf-16-be", "surrogatepass"))
        pairs = (f"{_canonical_json(str(k))}:{_canonical_json(v)}" for k, v in ordered)
        return "{" + ",".join(pairs) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(map(_canonical_json, value)) + "]"
    raise ValueError(f"not JSON: {type(value).__name__}")


def _wire_hash(value: Any) -> str:
    """A hash that other companies' software has to be able to repeat."""
    text = _canonical_json(value).encode("utf-8", "surrogatepass")
    return "sha256:" + hashlib.sha256(text).hexdigest()


def _input_hash(data: Any) -> str | None:
    """The hash of a request's input, or ``None`` if it has none.

    The caller wrote the input, so a value that cannot be hashed (such as an
    enormous number) must not stop the task.
    """
    with contextlib.suppress(ValueError, OverflowError, RecursionError):
        return _wire_hash(data)
    return None


def _hashed_parts(artifact: Artifact) -> list[dict[str, Any]]:
    """What the content hash covers: the parts as A2A v1 writes them."""
    parts: list[dict[str, Any]] = []
    for part in artifact.parts:
        root = part.root
        if isinstance(root, TextPart):
            parts.append({"text": root.text})
        elif isinstance(root, DataPart):
            parts.append({"data": root.data})
        else:
            file = root.file
            content = {"raw": file.bytes} if isinstance(file, FileWithBytes) else {"url": file.uri}
            named = {"filename": file.name, "mediaType": file.mime_type}
            parts.append({**content, **{k: v for k, v in named.items() if v}})
    return parts


def content_hash(artifact: Artifact) -> str:
    """A fingerprint of what an artifact says: its parts, in order.

    Both companies get the same value, whichever A2A version carried it and
    whatever language they use: the guide describes the format and gives an
    example. The name, the description, the ids and the metadata are not part
    of it. (The answering server checks separately that those did not change
    after a person approved them.)

    Raises:
        ValueError: The content has no JSON form, for example because a number
            is not finite.
    """
    try:
        return _wire_hash(_hashed_parts(artifact))
    except (OverflowError, RecursionError) as exc:
        raise ValueError(f"this content cannot be hashed: {exc}") from None


def _shown(artifact: Artifact) -> str:
    """Everything a person could have read, not only what the hash covers."""
    raw = artifact.model_dump(mode="json", by_alias=True, exclude_none=True)
    raw.pop("artifactId", None)
    return _hash(raw)


def with_commitment(artifact: Artifact, commitment: Commitment | str) -> Artifact:
    """Say how binding an answer is.

    A binding one (``firm-offer``, ``accepted``) also needs an approval. Use
    :func:`request_approval` for those: the server refuses to send them
    without one.
    """
    level = Commitment(commitment)
    return artifact.model_copy(
        update={"metadata": _write(artifact.metadata, commitment=level.value)}
    )


def with_basis(artifact: Artifact, basis: Mapping[str, str]) -> Artifact:
    """Say which document revisions an answer was really based on.

    Only needed when they differ from the request, for example when the agent
    still holds an older drawing: ``with_basis(artifact, {"M-201": "3"})``.
    """
    return artifact.model_copy(
        update={"metadata": _write(artifact.metadata, source={"basis": dict(basis)})}
    )


def get_commitment(artifact: Artifact) -> Commitment:
    """How binding an answer says it is. ``information`` when it does not say."""
    try:
        return Commitment(_read(artifact.metadata).get("commitment", "information"))
    except ValueError:
        return Commitment.information


def get_approval(artifact: Artifact) -> Approval | None:
    """The approval on an answer, if there is one for exactly this content."""
    try:
        approval = Approval.model_validate(_read(artifact.metadata).get("approval"))
        return approval if approval.content_hash == content_hash(artifact) else None
    except ValueError:  # pydantic's ValidationError is one too
        return None


def get_source(artifact: Artifact) -> Source | None:
    """What an answer says it was based on."""
    try:
        return Source.model_validate(_read(artifact.metadata).get("source"))
    except ValidationError:
        return None


def get_cancel_report(task: Task) -> list[BranchReport] | None:
    """What happened to each branch of a canceled task. ``None`` if it does not say."""
    raw = _read(task.metadata).get("cancelReport")
    if not isinstance(raw, list):
        return None
    with contextlib.suppress(ValidationError):
        return [BranchReport.model_validate(r) for r in raw]
    return None


def get_all_stopped(task: Task) -> bool | None:
    """Whether everything a canceled task had started stopped too.

    ``None``: the agent does not know or does not say.
    """
    value = _read(task.metadata).get("allStopped")
    return value if isinstance(value, bool) else None


def declare_swarm_extension(card: AgentCard) -> AgentCard:
    """List ``x-swarm`` in the card's extensions. Safe to call twice."""
    if card.capabilities is None:
        card.capabilities = AgentCapabilities(streaming=False)
    existing = card.capabilities.extensions or []
    ours = next((e for e in existing if e.uri == SWARM_EXTENSION_URI), None)
    if ours is None:
        ours = AgentExtension(
            uri=SWARM_EXTENSION_URI,
            description="Job limits, tree cancel, approvals and sources across agents",
            required=False,
        )
        card.capabilities.extensions = [*existing, ours]
    ours.params = {**(ours.params or {}), "moreTime": True}
    return card


def _takes_more_time(card: AgentCard) -> bool:
    """Whether an agent knows ``moreTime``. Another one could start the work again."""
    extensions = (card.capabilities.extensions if card.capabilities else None) or []
    return any(
        e.uri == SWARM_EXTENSION_URI and (e.params or {}).get("moreTime") is True
        for e in extensions
    )


# ---------------------------------------------------------------------------
# The state of one running task
# ---------------------------------------------------------------------------


@dataclass
class _Child:
    """A task this task started at another agent."""

    peer: Peer
    client: TacoClient
    task_id: str
    headers: dict[str, str] | None
    task_type: str
    deadline: datetime | None = None
    """The last one it was told, or is being told right now."""
    known: datetime | None = None
    """The last one it confirmed."""
    telling: asyncio.Task[MoreTime | None] | None = None
    finished: bool = False
    abandoned: bool = False
    note: Note = _no_note
    question: str | None = None
    """Asked before a restart, and not asked for again yet."""


@dataclass(eq=False)
class _Outgoing:
    """A request on its way. Its task id is not known yet."""

    peer: Peer
    client: TacoClient
    abandoned: bool = False
    """Nobody waits any more: cancel the task as soon as its id is known."""
    note: Note = _no_note


_deciding = threading.Lock()


@dataclass
class PendingApproval:
    """An answer waiting for a person."""

    approval_id: str
    """New for every request, so a decision can only apply to what was shown."""
    task_id: str
    artifact: Artifact
    commitment: Commitment
    content_hash: str
    reason: str | None = None
    _decision: asyncio.Future[Approval] = field(repr=False, kw_only=True)
    decided: bool = False

    def _decide(self, result: Approval | ApprovalRejected) -> None:
        """Hand the answer to the waiting handler, from any thread.

        Raises:
            KeyError: Somebody else decided first.
        """
        with _deciding:
            if self.decided:
                raise KeyError(f"approval {self.approval_id} was already decided")
            self.decided = True

        def settle() -> None:
            if self._decision.done():  # canceled in the meantime
                return
            if isinstance(result, Approval):
                self._decision.set_result(result)
            else:
                self._decision.set_exception(result)

        self._decision.get_loop().call_soon_threadsafe(settle)


@dataclass
class TaskScope:
    """Everything the swarm layer knows about one running task."""

    agent: str
    task_id: str | None = None
    link: JobLink | None = None
    input_hash: str | None = None
    emit: Callable[[TaskState, str], Awaitable[None]] | None = None
    children: list[_Child] = field(default_factory=list)
    sending: dict[asyncio.Task[Any], _Outgoing] = field(default_factory=dict)
    unconfirmed: list[_Outgoing] = field(default_factory=list)
    """Requests that may have arrived although the connection broke."""
    approvals: dict[str, tuple[Commitment, Approval, str]] = field(default_factory=dict)
    pending: PendingApproval | None = None
    spent: Budget = field(default_factory=Budget)
    canceling: bool = False
    streaming: bool = False
    share_cancel_report: bool = False
    clocks: list[_Clock] = field(default_factory=list)
    """One for each ``fan_out`` this task is waiting for."""
    paused: bool = False
    """The server is stopping and goes on with this later: cancel nothing."""
    final: str | None = None
    """The answer a person was asked about, if nothing else comes after it."""
    work: OpenWork | None = None
    save_work: Callable[[OpenWork], Awaitable[None]] | None = None

    @property
    def approved(self) -> bool:
        """A person decided about the final answer, and it has not gone out yet."""
        if self.final is None:
            return False
        return self.pending.decided if self.pending else bool(self.approvals)

    async def keep(self) -> None:
        """Write down what this task would need after a restart."""
        if self.work is not None and self.save_work is not None:
            ended = {(c.peer.url, c.task_id) for c in self.children if c.finished}
            for asked in self.work.asked:
                asked.finished = asked.finished or (asked.url, asked.task_id) in ended
            await self.save_work(self.work)

    async def keep_asked(self, child: _Child, question: str | None) -> None:
        if self.work is None:
            return
        from .work_store import AskedAgent

        self.work.asked.append(
            AskedAgent(
                url=child.peer.url,
                name=child.peer.name,
                task_id=child.task_id,
                task_type=child.task_type,
                question=question,
                deadline=child.deadline,
            )
        )
        await self.keep()

    def asked_before(self, question: str | None) -> _Child | None:
        """The task that already has this question since before a restart."""
        if question is None:
            return None
        found = next((c for c in self.children if c.question == question), None)
        if found is not None:
            found.question = None  # each one answers one question
        return found

    def more_time(self, deadline: datetime) -> None:
        """The caller waits longer, so the agents below may take longer too."""
        if self.link is None or self.link.deadline is None or deadline <= self.link.deadline:
            return
        # Changed in place: a handler that kept current_job() sees it as well.
        self.link.deadline = deadline
        for clock in self.clocks:
            clock.move()

    async def cancel_children(self) -> list[BranchReport]:
        """Cancel the tasks this one started, all at once, and say how each went."""
        # A request on its way has no task id yet. Wait for it, or that
        # branch would be started and never canceled.
        end = time.monotonic() + _cancel_timeout(self.link)
        if self.sending:
            await asyncio.wait(set(self.sending), timeout=_cancel_timeout(self.link) / 2)
        lost = [(o, "it may have started") for o in self.unconfirmed]
        for outgoing in self.sending.values():
            outgoing.abandoned = True
            lost.append((outgoing, "it had not confirmed the request yet"))
        for outgoing, detail in lost:
            outgoing.note("stopped", outcome="could-not-stop", detail=detail)
        reports = await asyncio.gather(*(self.cancel_child(c, end) for c in self.children))
        return [
            *reports,
            *(
                BranchReport(agent=o.peer.name, outcome="could-not-stop", detail=detail)
                for o, detail in lost
            ),
        ]

    def abandon(self) -> None:
        """Nobody needs the open branches any more. Cancel them in the background."""
        self.give_up([*self.sending.values(), *self.children])

    def give_up(self, branches: Sequence[_Child | _Outgoing]) -> None:
        """Cancel these branches without making anyone wait for it."""
        for sending, outgoing in self.sending.items():
            if outgoing in branches:
                outgoing.abandoned = True
                _in_background(sending, outgoing.client)
        for branch in branches:
            if isinstance(branch, _Child) and not branch.finished:
                self.cancel_later(branch)

    def cancel_later(self, child: _Child) -> None:
        """Cancel one branch without making anyone wait for it."""
        if child.abandoned:
            return
        child.abandoned = True

        async def cancel() -> None:
            report = await self.cancel_child(child, time.monotonic() + _cancel_timeout(self.link))
            if report.outcome == "could-not-stop":
                logger.warning("Could not stop %s: %s", child.peer.name, report.detail)

        _in_background(asyncio.ensure_future(cancel()), child.client)

    async def cancel_child(self, child: _Child, end: float) -> BranchReport:
        """Cancel one branch, by ``end`` on the monotonic clock."""
        if child.finished:
            name = child.peer.name
            return BranchReport(agent=name, outcome="already-finished", all_stopped=True)
        report = await self._stop_child(child, end)
        child.note(
            "stopped",
            outcome=report.outcome,
            detail=report.detail,
            all_stopped=report.all_stopped,
        )
        return report

    async def _stop_child(self, child: _Child, end: float) -> BranchReport:
        name = child.peer.name
        from .client import RpcError

        async def stop() -> Task:
            try:
                return await child.client.cancel_task(child.task_id, headers=child.headers)
            except RpcError:  # most often: it is finishing at this moment
                for _ in range(10):
                    task = await child.client.get_task(child.task_id, headers=child.headers)
                    if task.status.state in _TERMINAL:
                        break
                    await asyncio.sleep(_POLL_FIRST)
                return task

        try:
            task = await asyncio.wait_for(stop(), max(0.0, end - time.monotonic()))
        except asyncio.TimeoutError:
            return BranchReport(agent=name, outcome="could-not-stop", detail="no answer in time")
        except Exception as exc:
            return BranchReport(agent=name, outcome="could-not-stop", detail=type(exc).__name__)
        state = task.status.state
        if state not in _TERMINAL:
            return BranchReport(agent=name, outcome="could-not-stop", detail=f"still {state.value}")
        child.finished = True
        if state != TaskState.canceled:
            return BranchReport(
                agent=name, outcome="already-finished", detail=state.value, all_stopped=True
            )
        return BranchReport(
            agent=name,
            outcome="stopped",
            all_stopped=get_all_stopped(task),
            branches=get_cancel_report(task) or [],
        )

    def cancel_metadata(self, report: list[BranchReport]) -> dict[str, Any]:
        """What the caller is told."""
        done = all(r.outcome != "could-not-stop" and r.all_stopped is not False for r in report)
        unknown = any(r.outcome == "stopped" and r.all_stopped is None for r in report)
        values: dict[str, Any] = {} if done and unknown else {"allStopped": done}
        # The owner decides, not the caller: "delegated" is only a claim.
        if self.share_cancel_report and (self.link is None or self.link.hop == "delegated"):
            values["cancelReport"] = [_dump(r) for r in report]
        return _write(None, **values)

    def finish(self, artifact: Artifact | dict[str, Any]) -> Artifact:
        """Check and complete an answer before it leaves this company.

        Raises:
            TacoTaskError: It claims to be binding without an approval of
                exactly this content.
        """
        if not isinstance(artifact, Artifact):  # a handler may return plain JSON
            artifact = Artifact.model_validate(artifact)
        if self.final is not None and _shown(artifact) != self.final:
            raise RuntimeError(
                "request_approval(final=True) was given one answer and the handler returned another"
            )
        commitment = get_commitment(artifact)
        approval = None
        if commitment.binding:
            level, approval, shown = self.approvals.get(content_hash(artifact), (None, None, ""))
            if approval is None or level != commitment or shown != _shown(artifact):
                raise TacoTaskError(
                    f"This answer is marked {commitment.value}, but no person approved this content"
                )
        own = _read(artifact.metadata)
        # An approval or a named source came with somebody else's answer (or
        # was made up). Passing it on would show a supplier to the caller.
        own.pop("approval", None)
        said = own.pop("source", None)
        if not isinstance(said, dict) or "agent" in said:
            said = None
        if approval is not None:
            own["approval"] = _dump(approval)
        if self.link is not None or said is not None:
            basis = {**(self.link.basis if self.link else {}), **((said or {}).get("basis") or {})}
            own["source"] = _dump(Source(agent=self.agent, basis=basis, input_hash=self.input_hash))
        metadata = {k: v for k, v in (artifact.metadata or {}).items() if k != SWARM_EXTENSION_URI}
        if own:
            metadata[SWARM_EXTENSION_URI] = own
        return artifact.model_copy(update={"metadata": metadata or None})


_scope: ContextVar[TaskScope | None] = ContextVar("taco_task_scope", default=None)


def enter_scope(scope: TaskScope) -> None:
    """Make ``scope`` the current task's (each handler runs in its own context)."""
    _scope.set(scope)


def current_job() -> JobLink | None:
    """The job and limits the current handler works under.

    ``None`` outside a handler, or when the caller sent no job. Its
    ``deadline`` moves when the caller gives more time, so look at it again
    instead of keeping a copy.
    """
    scope = _scope.get()
    return scope.link if scope else None


async def request_approval(
    artifact: Artifact,
    *,
    commitment: Commitment | str = Commitment.firm_offer,
    reason: str | None = None,
    final: bool = False,
) -> Artifact:
    """Wait until a person at this company approves ``artifact``, then return it.

    Call it inside a handler and return the result. The task shows the caller
    ``auth-required`` meanwhile: A2A's state for "someone on this side has to
    act; the task goes on by itself afterwards". The person's own tool lists
    what waits with ``agent.pending_approvals()`` and answers with
    ``agent.approve(...)`` or ``agent.reject(...)``. No A2A message can approve
    anything, so another company's agent cannot either.

    Args:
        artifact: The answer the person decides about.
        commitment: How binding it becomes.
        reason: Why somebody has to look at it.
        final: This is the task's answer, and the handler does nothing after
            this call but return it. With a ``work_store`` it then keeps
            waiting when the server restarts. Once it is approved it goes out
            as it was shown, without running the handler again.

    Raises:
        ApprovalRejected: The person said no. The task fails with that message.
        RuntimeError: Called outside a handler, or in a streaming handler:
            its parts have already gone out when the person decides.
    """
    scope = _scope.get()
    if scope is None or scope.task_id is None or scope.emit is None:
        raise RuntimeError("request_approval() only works inside a task handler")
    if scope.streaming:
        raise RuntimeError("request_approval() does not work in a streaming handler")
    if scope.pending is not None:
        raise RuntimeError("this task already waits for an approval")
    level = Commitment(commitment)
    artifact = with_commitment(artifact, level)
    shown = _shown(artifact)
    pending = PendingApproval(
        approval_id=uuid.uuid4().hex,
        task_id=scope.task_id,
        artifact=artifact.model_copy(deep=True),
        commitment=level,
        content_hash=content_hash(artifact),
        reason=reason,
        _decision=asyncio.get_running_loop().create_future(),
    )
    try:
        if final:
            scope.final = shown
            # Asked before a restart, and not asked for again: nobody will.
            scope.give_up([c for c in scope.children if c.question is not None])
            if scope.work is not None:
                from .work_store import WaitingAnswer

                scope.work.waiting = WaitingAnswer(
                    approval_id=pending.approval_id,
                    artifact=pending.artifact,
                    commitment=level,
                    reason=reason,
                )
                await scope.keep()
        scope.pending = pending
        await scope.emit(TaskState.auth_required, "Waiting for a person to approve this answer")
        approval = await pending._decision
        await scope.emit(TaskState.working, "Approved")
    except BaseException:
        # Rejected, or the handler does not wait any longer. If it goes on,
        # this answer must not come back after a restart.
        if final and not (scope.paused or scope.canceling):
            scope.final = None
            if scope.work is not None:
                scope.work.waiting = None
                await scope.keep()
        raise
    finally:
        scope.pending = None
    scope.approvals[approval.content_hash] = (level, approval, shown)
    return artifact


async def wait_again(scope: TaskScope) -> Artifact:
    """Go on waiting for a person after a restart, for the same approval id."""
    assert scope.work and scope.work.waiting and scope.task_id and scope.emit
    waiting = scope.work.waiting
    artifact, shown = waiting.artifact, _shown(waiting.artifact)
    scope.final = shown
    scope.give_up(scope.children)  # the answer is finished: nobody needs the rest
    scope.pending = PendingApproval(
        approval_id=waiting.approval_id,
        task_id=scope.task_id,
        artifact=artifact.model_copy(deep=True),
        commitment=waiting.commitment,
        content_hash=content_hash(artifact),
        reason=waiting.reason,
        _decision=asyncio.get_running_loop().create_future(),
    )
    try:
        approval = await scope.pending._decision
        await scope.emit(TaskState.working, "Approved")
    finally:
        scope.pending = None
    scope.approvals[approval.content_hash] = (waiting.commitment, approval, shown)
    return artifact


# ---------------------------------------------------------------------------
# Asking several agents
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Peer:
    """An agent this one can ask, at the address it was found at."""

    url: str
    card: AgentCard

    @property
    def name(self) -> str:
        return self.card.name

    @property
    def trade(self) -> str | None:
        ext = get_construction_ext(self.card)
        return ext.trade if ext else None


@dataclass(frozen=True)
class Ask:
    """One request in a :meth:`~taco.TacoAgent.fan_out`."""

    peer: Peer
    task_type: str
    data: dict[str, Any]
    budget: Budget | None = None
    headers: dict[str, str] | None = field(default=None, repr=False)
    """Sent to this peer only, for example its credentials."""


ReplyState = Literal[
    "answered",
    "failed",
    "late",
    "waiting-for-approval",
    "out-of-date",
    "not-approved",
    "not-needed",
    "not-asked",
]


@dataclass
class Reply:
    """What came back for one :class:`Ask`."""

    ask: Ask
    state: ReplyState
    reason: str | None = None
    task: Task | None = None

    @property
    def peer(self) -> Peer:
        return self.ask.peer

    @property
    def artifact(self) -> Artifact | None:
        return self.task.artifacts[0] if self.task and self.task.artifacts else None

    @property
    def data(self) -> dict[str, Any]:
        """The structured content of the first artifact, or ``{}``."""
        for part in self.artifact.parts if self.artifact else []:
            found = extract_structured_data(part)
            if found is not None:
                return found
        return {}

    @property
    def commitment(self) -> Commitment:
        return get_commitment(self.artifact) if self.artifact else Commitment.information

    @property
    def approval(self) -> Approval | None:
        return get_approval(self.artifact) if self.artifact else None

    @property
    def source(self) -> Source | None:
        return get_source(self.artifact) if self.artifact else None


@dataclass
class MoreTime:
    """Whether one agent knows that it has more time."""

    peer: Peer
    accepted: bool
    deadline: datetime | None
    """The last deadline it is known to work to."""
    detail: str | None = None
    """Why it does not know."""


class Deadline:
    """A deadline you can move later while the agents are working.

    Pass it as ``deadline=`` instead of a number. The seconds count from the
    moment you make it::

        limit = Deadline(60)
        job = asyncio.create_task(agent.fan_out(asks, deadline=limit))
        ...
        for told in await limit.extend(120):
            print(told.peer.name, told.accepted, told.detail)
        result = await job
    """

    def __init__(self, seconds: float) -> None:
        if not seconds > 0:
            raise ValueError("deadline is in seconds from now and must be positive")
        self._at = datetime.now(timezone.utc) + timedelta(seconds=seconds)
        self._ends = time.monotonic() + seconds
        self._clocks: list[_Clock] = []

    @property
    def at(self) -> datetime:
        return self._at

    @property
    def seconds_left(self) -> float:
        return max(0.0, self._ends - time.monotonic())

    async def extend(self, seconds: float) -> list[MoreTime]:
        """Move the deadline later, and tell everyone who is still working.

        No work starts again. Each agent passes the new deadline on to the
        agents it asked itself, unless it set them an earlier one of its own.

        Call it while there is time left. An agent works to the old deadline
        until it hears of the new one. Call it from the event loop that runs
        the job.

        Args:
            seconds: How much later than the deadline is now.

        Returns:
            One entry for each agent that is still working. You wait longer
            for all of them. One that is not ``accepted`` may still stop
            waiting for its own suppliers at the old deadline.

        Raises:
            RuntimeError: The deadline has passed, so late agents are already
                being canceled.
        """
        if not seconds > 0:
            raise ValueError("a deadline can only be moved later")
        if self.seconds_left == 0:
            raise RuntimeError("the deadline has already passed")
        self._at += timedelta(seconds=seconds)
        self._ends += seconds
        moved = [(clock, clock.move()) for clock in self._clocks]  # before anything can wait
        found = await asyncio.gather(*(clock.report(later) for clock, later in moved))
        return [told for each in found for told in each]


class _Clock:
    """When one running ``fan_out`` stops waiting: at the earliest of its limits."""

    def __init__(self, scope: TaskScope, limits: Sequence[Deadline]) -> None:
        self._scope = scope
        self._limits = limits
        self.branches: list[_Child | _Outgoing] = []
        self.at = self._earliest()
        left = _seconds_left(self.at)
        self._ends = None if left is None else time.monotonic() + left

    def _earliest(self) -> datetime | None:
        link = self._scope.link
        ends = [limit.at for limit in self._limits]
        if link and link.deadline:
            ends.append(link.deadline)
        return min(ends, default=None)

    @contextlib.contextmanager
    def running(self) -> Iterator[None]:
        """Follow the limits for as long as the ``fan_out`` waits."""
        lists = [self._scope.clocks, *(limit._clocks for limit in self._limits)]
        for clocks in lists:
            clocks.append(self)
        try:
            yield
        finally:
            for clocks in lists:
                clocks.remove(self)

    @property
    def seconds_left(self) -> float | None:
        return None if self._ends is None else max(0.0, self._ends - time.monotonic())

    def move(self) -> bool:
        """Look at the limits again. False if the earliest one did not move."""
        later = self._earliest()
        if later is None or self.at is None or self._ends is None or later <= self.at:
            return False
        self._ends += (later - self.at).total_seconds()
        self.at = later
        for branch in self.branches:
            if isinstance(branch, _Child):
                self.tell(branch)
        return True

    def tell(self, child: _Child) -> None:
        """Tell an agent its new deadline in the background, if it has an older one."""
        if child.finished or child.abandoned or self.at is None or child.deadline is None:
            return
        if child.deadline >= self.at or (child.telling and not child.telling.done()):
            return  # it knows, or whoever is telling it looks here again

        async def tell() -> MoreTime | None:
            told = None
            while self.at and child.deadline and child.deadline < self.at:
                if child.finished or child.abandoned:
                    break
                child.deadline = self.at
                child.note("more-time", deadline=self.at.timestamp())
                told = await _tell(child, self.at)
            return told

        child.telling = asyncio.ensure_future(tell())
        _in_background(child.telling, child.client)

    async def report(self, moved: bool) -> list[MoreTime]:
        """What the agents that are still working made of the new deadline."""
        on_the_way = {job: o for job, o in self._scope.sending.items() if o in self.branches}
        if moved and on_the_way:  # each gets its task id first, and is told then
            await asyncio.wait(on_the_way, timeout=_TELL_SECONDS)
        found = []
        for job, outgoing in on_the_way.items():
            if not moved or not job.done():
                why = "it had not confirmed the request yet" if moved else _EARLIER_LIMIT
                found.append(MoreTime(outgoing.peer, False, None, why))
        for child in [b for b in self.branches if isinstance(b, _Child)]:
            if child.finished or child.abandoned:
                continue
            if not moved:
                found.append(MoreTime(child.peer, False, child.known, _EARLIER_LIMIT))
            elif child.telling is not None:
                await asyncio.wait({child.telling})  # does not cancel it if we are canceled
                told = child.telling.result()
                if told is not None and not child.abandoned:
                    found.append(told)
        return found


_EARLIER_LIMIT = "an earlier limit of this job did not move"


async def _tell(child: _Child, deadline: datetime) -> MoreTime | None:
    """Tell one agent its new deadline. ``None`` if it has finished meanwhile."""
    from .client import EXTENSION_HEADERS, RpcError, TacoClientError

    async def send() -> Task:
        for pause in (*_TELL_AGAIN, None):
            try:
                return await child.client.send_message(
                    child.task_type,
                    {},
                    task_id=child.task_id,
                    headers={**(child.headers or {}), EXTENSION_HEADERS[0]: SWARM_EXTENSION_URI},
                    metadata=_write(None, moreTime=_dump(NewDeadline(deadline=deadline))),
                )
            except (TacoClientError, ValueError):  # it answered
                raise
            except Exception:  # saying it twice does no harm
                if pause is None:
                    raise
                await asyncio.sleep(pause)
        raise AssertionError("not reached")

    why = None
    if not _takes_more_time(child.peer.card):
        why = "its software does not know how to move a deadline"
    else:
        try:
            task = await asyncio.wait_for(send(), _TELL_SECONDS)
            confirmed = read_more_time(task.metadata)
            if confirmed is None or confirmed < deadline:
                why = "it did not confirm the new deadline"
        except asyncio.TimeoutError:
            why = "no answer in time"
        except RpcError as exc:
            with contextlib.suppress(Exception):
                asking = child.client.get_task(child.task_id, headers=child.headers)
                if (await asyncio.wait_for(asking, _POLL_MAX)).status.state in _TERMINAL:
                    return None
            why = f"it refused: {exc.rpc_message}"
        except Exception as exc:
            why = f"it could not be told: {type(exc).__name__}"
    if why is not None:
        logger.warning("%s does not know that it has more time: %s", child.peer.name, why)
        child.note("more-time", deadline=deadline.timestamp(), detail=why)
        return MoreTime(child.peer, False, child.known, why)
    child.known = max(deadline, child.known or deadline)
    return MoreTime(child.peer, True, child.known)


@dataclass
class FanOutResult:
    """Every reply, sorted into the ones to use and the ones not to."""

    replies: list[Reply]
    needed: int
    missing_peers: list[str] = field(default_factory=list)
    """Addresses in ``peers=`` that had never answered when this started. What
    those agents do is not known, so nobody could decide to ask them."""

    @property
    def answers(self) -> list[Reply]:
        return [r for r in self.replies if r.state == "answered"]

    @property
    def not_usable(self) -> list[Reply]:
        """Who is missing and why. Agents that were not needed do not count."""
        return [r for r in self.replies if r.state not in ("answered", "not-needed")]

    @property
    def complete(self) -> bool:
        """Everyone who was asked answered, or as many as were needed.

        False when nobody was asked. It says nothing about agents that were
        never asked: look at :attr:`missing_peers` too.
        """
        return bool(self.answers) and len(self.answers) >= self.needed


Basis = Mapping[str, str] | Callable[[], Mapping[str, str]]


async def fan_out(
    agent: TacoAgent,
    asks: Sequence[Ask],
    *,
    need: int | None = None,
    deadline: float | Deadline | None = None,
    basis: Basis | None = None,
    hop: Hop = "delegated",
    max_depth: int = DEFAULT_MAX_DEPTH,
    job_ref: str | None = None,
    round_number: int | None = None,
    round_deadline: float | None = None,
) -> FanOutResult:
    """See :meth:`taco.TacoAgent.fan_out`.

    ``job_ref`` keeps one reference over several rounds of the same job, and
    ``round_number`` says which one this is. ``round_deadline`` applies next to
    ``deadline``: the earlier one counts. Whoever runs the rounds tells the
    monitor how they ended.
    """
    if need is not None and not 1 <= need <= len(asks):
        raise ValueError(f"need must be between 1 and {len(asks)}, not {need}")
    needed = len(asks) if need is None else need
    limits = [as_deadline(d) for d in (deadline, round_deadline) if d is not None]
    missing = agent.missing_peers
    if not asks:
        logger.warning("Nobody was asked, so the result is not complete")
    scope = _scope.get() or TaskScope(agent=agent.agent_card.name)
    read_basis = basis if callable(basis) else lambda: basis or {}
    clock = _Clock(scope, limits)
    links = _links(scope, asks, clock.at, dict(read_basis()), hop, max_depth, job_ref)
    run = job_ref or uuid.uuid4().hex[:16]
    notes = [
        _asked(agent, scope, run, round_number or 1, n, ask, link)
        for n, (ask, link) in enumerate(zip(asks, links, strict=True))
    ]

    told: dict[int, ReplyState] = {}

    def tell(n: int, reply: Reply) -> None:
        if told.get(n) != reply.state:
            told[n] = reply.state
            notes[n]("replied", state=reply.state, reason=reply.reason)

    def ended(result: FanOutResult) -> FanOutResult:
        for n, reply in enumerate(result.replies):
            tell(n, reply)
        if round_number is None:
            how = "settled" if result.complete else "not-complete"
            agent._note_job(
                "ended", run=run, how=how, complete=result.complete, missing=result.missing_peers
            )
        return result

    if asks and clock.seconds_left == 0:  # do not start work nobody can use
        late = [Reply(ask, "late", reason="the deadline had already passed") for ask in asks]
        return ended(FanOutResult(late, needed, missing))
    waiting: set[int] = set()

    def judge(reply: Reply, sent: JobLink) -> Reply:
        # "out-of-date" is looked at again: the drawing may have changed back.
        if reply.state not in ("answered", "out-of-date") or reply.artifact is None:
            return reply
        try:  # another company wrote it: one bad answer must not spoil the others
            commitment, approval, source = reply.commitment, reply.approval, reply.source
            unclear = source is None and _read(reply.artifact.metadata).get("source") is not None
            _ = reply.data
        except Exception as exc:
            reply.state = "failed"
            reply.reason = f"its answer could not be read: {type(exc).__name__}"
            return reply
        if unclear:  # it may well be naming an old drawing
            reply.state = "failed"
            reply.reason = "what it was based on could not be read"
            return reply
        if commitment.binding and approval is None:
            reply.state = "not-approved"
            reply.reason = f"marked {commitment.value} without an approval of this content"
            return reply
        used = {**sent.basis, **(source.basis if source else {})}
        needed_now = {**sent.basis, **read_basis()}  # also what our own caller asked for
        old = {k: v for k, v in needed_now.items() if used.get(k, v) != v}
        if old:
            reply.state = "out-of-date"
            reply.reason = ", ".join(f"{k}: used {used[k]}, now {v}" for k, v in old.items())
        else:
            reply.state, reply.reason = "answered", None
        return reply

    jobs: dict[asyncio.Task[Reply], tuple[Ask, JobLink]] = {
        asyncio.ensure_future(_ask_one(agent, scope, ask, link, clock, waiting, note)): (
            ask,
            link,
        )
        for ask, link, note in zip(asks, links, notes, strict=True)
    }
    order = list(jobs)
    replies: dict[asyncio.Task[Reply], Reply] = {}
    try:
        open_jobs = set(order)
        with clock.running():
            while open_jobs:
                done, open_jobs = await asyncio.wait(
                    open_jobs, timeout=clock.seconds_left, return_when=asyncio.FIRST_COMPLETED
                )
                if not done and clock.seconds_left == 0:
                    break  # the deadline, unless it moved meanwhile
                for job in done:
                    reply = replies[job] = judge(job.result(), jobs[job][1])
                    tell(order.index(job), reply)
                if need is not None and _answered(replies) >= needed:
                    break
        enough = need is not None and _answered(replies) >= needed
        for job in open_jobs:
            job.cancel()
        settled = await asyncio.gather(*open_jobs, return_exceptions=True)
        for job, last in zip(open_jobs, settled, strict=True):
            if isinstance(last, Reply):  # it finished at the last moment
                replies[job] = judge(last, jobs[job][1])
                continue
            ask = jobs[job][0]
            state: ReplyState = (
                "not-needed" if enough else "waiting-for-approval" if id(ask) in waiting else "late"
            )
            replies[job] = Reply(
                ask, state, reason=None if enough else "no answer before the deadline"
            )
        scope.give_up(clock.branches)
    except BaseException:  # canceled, or the caller's revision check failed
        for job in order:
            job.cancel()
        await asyncio.gather(*order, return_exceptions=True)
        if round_number is None:
            agent._note_job("ended", run=run, how="canceled", complete=False)
        # A canceled task's server does this itself. After a pause, the work goes on.
        if not (scope.canceling or scope.paused):
            scope.give_up(clock.branches)
        raise
    # A revision may have changed while the last answers came in.
    for job, reply in replies.items():
        judge(reply, jobs[job][1])
    return ended(FanOutResult([replies[job] for job in order], needed, missing))


def _asked(
    agent: TacoAgent, scope: TaskScope, run: str, round_number: int, n: int, ask: Ask, link: JobLink
) -> Note:
    """Tell the monitor about a question. Returns the way to say what became of it."""
    ask_id = _ask_id(run, round_number, n)
    agent._note_job(
        "asked",
        ask=ask_id,
        run=run,
        round=round_number,
        task=scope.task_id,
        job_ref=link.job_ref,
        hop=link.hop,
        depth=link.depth,
        deadline=link.deadline.timestamp() if link.deadline else None,
        basis=link.basis,
        peer=ask.peer.name,
        peer_url=ask.peer.url,
        trade=ask.peer.trade,
        task_type=ask.task_type,
    )
    return partial(agent._note_job, ask=ask_id)


def _ask_id(run: str, round_number: int, n: int) -> str:
    return f"{run}.{round_number}.{n}"


def _answered(replies: Mapping[Any, Reply]) -> int:
    return sum(r.state == "answered" for r in replies.values())


def _links(
    scope: TaskScope,
    asks: Sequence[Ask],
    deadline: datetime | None,
    basis: dict[str, str],
    hop: Hop,
    max_depth: int,
    job_ref: str | None,
) -> list[JobLink]:
    """The job link for each request. Limits only ever get tighter."""
    above = scope.link
    depth = above.depth + 1 if above else 1
    top = min(max_depth, above.max_depth) if above else max_depth
    if depth > top:
        raise JobLimitError(f"This job may be passed on {top} times and already was")
    _spend(scope, asks)
    delegated = hop == "delegated"
    root = (above.root_task_id if above else None) or scope.task_id
    # Within one company's limits the reference stays the same. A
    # subcontractor gets a new one that says nothing about ours.
    kept = above.job_ref if above and delegated else None
    reference = kept or job_ref or uuid.uuid4().hex[:16]
    return [
        JobLink(
            hop=hop,
            job_ref=reference,
            depth=depth,
            max_depth=top,
            deadline=deadline,
            basis={**(above.basis if above else {}), **basis},
            root_task_id=root if delegated else None,
            parent_task_id=scope.task_id if delegated else None,
            budget=ask.budget if delegated else None,
        )
        for ask in asks
    ]


def _spend(scope: TaskScope, asks: Sequence[Ask]) -> None:
    """Take the slices out of this task's own budget, if it was given one."""
    whole = scope.link.budget if scope.link else None
    if whole is None:
        return
    if any(a.budget is None for a in asks):
        raise JobLimitError("This job has a budget: give every Ask its own slice of it")
    slices = [a.budget for a in asks if a.budget]
    cost = (scope.spent.cost.amount if scope.spent.cost else 0.0) + sum(
        s.cost.amount for s in slices if s.cost
    )
    tokens = (scope.spent.tokens.limit if scope.spent.tokens else 0) + sum(
        s.tokens.limit for s in slices if s.tokens
    )
    if whole.cost is not None:
        if any(s.cost is None or s.cost.currency != whole.cost.currency for s in slices):
            raise JobLimitError(f"Every slice needs a cost in {whole.cost.currency}")
        if cost > whole.cost.amount + 1e-9:
            raise JobLimitError("The slices add up to more than this job's budget")
    if whole.tokens is not None:
        if any(s.tokens is None for s in slices):
            raise JobLimitError("Every slice needs a token limit")
        if tokens > whole.tokens.limit:
            raise JobLimitError("The slices add up to more than this job's tokens")
    scope.spent = Budget(
        cost=Cost(amount=cost, currency=whole.cost.currency) if whole.cost else None,
        tokens=TokenLimit(limit=tokens),
    )


def _may_have_arrived(error: Exception) -> bool:
    """Whether the other agent may be working although the request failed."""
    import httpx  # comes with the client extra

    from .client import TacoClientError

    if isinstance(error, httpx.HTTPStatusError):  # a gateway may answer 504 for it
        return error.response.status_code >= 500
    never_sent = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout, TypeError)
    # TacoClientError: the agent itself said that there is no task.
    return not isinstance(error, (*never_sent, TacoClientError))


async def _ask_one(
    agent: TacoAgent,
    scope: TaskScope,
    ask: Ask,
    link: JobLink,
    clock: _Clock,
    waiting: set[int],
    note: Note,
) -> Reply:
    """Send one request and wait for its task to end."""
    from .client import EXTENSION_HEADERS

    client = agent._get_or_create_client(ask.peer.url)
    outgoing = _Outgoing(ask.peer, client, note=note)
    announced = {**(ask.headers or {}), EXTENSION_HEADERS[0]: SWARM_EXTENSION_URI}
    question = _question(ask, link)

    async def send() -> tuple[Task, _Child]:
        try:
            task = await client.send_message(
                ask.task_type,
                ask.data,
                return_immediately=True,
                headers=announced,
                metadata=_write(None, job=_dump(link)),
            )
        except Exception as exc:
            if _may_have_arrived(exc):
                scope.unconfirmed.append(outgoing)
            raise
        note("sent", peer_task=task.id)
        child = _Child(
            *(ask.peer, client, task.id, ask.headers, ask.task_type),
            deadline=link.deadline,
            known=link.deadline,
            note=note,
        )
        child.finished = task.status.state in _TERMINAL
        scope.children.append(child)
        clock.branches.append(child)
        await scope.keep_asked(child, question)
        clock.tell(child)  # the deadline may have moved while the request was on its way
        if outgoing.abandoned and not child.finished:
            scope.cancel_later(child)
        return task, child

    known = await _asked_before(scope, ask, question, clock, note)
    if known is not None:
        task, child = known
    else:
        clock.branches.append(outgoing)
        sending = asyncio.ensure_future(send())
        scope.sending[sending] = outgoing
        sending.add_done_callback(lambda job: scope.sending.pop(job, None))
        # If nobody waits for it any more, its error is not a surprise.
        sending.add_done_callback(lambda job: job.cancelled() or job.exception())
        try:
            # Shielded: if we stop waiting, the request still gets its task id,
            # so the branch can be canceled.
            task, child = await asyncio.shield(sending)
        except Exception as exc:
            return Reply(ask, "failed", reason=f"could not be asked: {type(exc).__name__}: {exc}")

    pause = _POLL_FIRST
    while task.status.state not in _TERMINAL:
        if task.status.state == TaskState.input_required:
            asked = _status_words(task)
            reason = f"asked: {asked}" if asked else "asked for more input"
            return Reply(ask, "failed", reason=reason, task=task)
        needs_person = task.status.state == TaskState.auth_required
        if needs_person != (id(ask) in waiting):
            (waiting.add if needs_person else waiting.discard)(id(ask))
            note("waiting", for_approval=needs_person)
        await asyncio.sleep(pause)
        pause = min(pause * 1.5, _POLL_MAX)
        try:
            task = await _look(child)
        except _Forgotten:
            child.finished = True
            return Reply(ask, "failed", reason="it no longer knows this task")
        except Exception as exc:
            return Reply(ask, "failed", reason=f"lost contact: {type(exc).__name__}")
    child.finished = True
    if task.status.state != TaskState.completed:
        return Reply(
            ask, "failed", reason=_status_words(task) or task.status.state.value, task=task
        )
    if not task.artifacts:
        return Reply(ask, "failed", reason="finished without an answer", task=task)
    return Reply(ask, "answered", task=task)


class _Forgotten(Exception):
    """The other agent does not know the task any more."""


def _refuses(error: Exception) -> bool:
    """Whether an agent said no, so that trying again does not help."""
    import httpx  # comes with the client extra

    from .client import RpcError

    if isinstance(error, RpcError):
        return error.code != _INTERNAL_ERROR  # what a server says while it stops
    if isinstance(error, httpx.HTTPStatusError):
        code = error.response.status_code
        # A host answers 404 for an app that is just being replaced.
        return 400 <= code < 500 and code not in (404, 408, 425, 429)
    return False


async def _look(child: _Child) -> Task:
    """The task as it is now. An agent that restarts is away for a moment."""
    from .client import RpcError

    give_up, pause = time.monotonic() + _LOST_AFTER, _POLL_FIRST
    while True:
        look = child.client.get_task(child.task_id, headers=child.headers)
        try:
            return await asyncio.wait_for(look, max(0.1, give_up - time.monotonic()))
        except Exception as exc:
            if isinstance(exc, RpcError) and exc.code == _TASK_NOT_FOUND:
                raise _Forgotten from None
            if _refuses(exc) or time.monotonic() + pause >= give_up:
                raise
        await asyncio.sleep(pause)
        pause = min(pause * 1.5, _POLL_MAX)


def _question(ask: Ask, link: JobLink) -> str | None:
    """Tells whether two requests ask an agent for the same thing."""
    limits = _dump(link)
    same = [ask.peer.url, ask.task_type, link.hop, link.basis, limits.get("budget")]
    try:
        return _hash([*same, to_jsonable_python(ask.data)])
    except (ValueError, TypeError, RecursionError):
        return None  # sending it will say what is wrong


async def _asked_before(
    scope: TaskScope, ask: Ask, question: str | None, clock: _Clock, note: Note
) -> tuple[Task, _Child] | None:
    """After a restart: the task that already has this question, if it is of use."""
    while (child := scope.asked_before(question)) is not None:
        child.peer, child.headers, child.note = ask.peer, ask.headers, note
        clock.branches.append(child)
        try:
            task = await _look(child)
        except Exception:
            task = None
        state = task.status.state if task else None
        if task and (state == TaskState.completed or state not in _TERMINAL | {_ASKING}):
            note("sent", peer_task=task.id)
            clock.tell(child)
            return task, child
        # It failed, was canceled or is gone. Ask again.
        child.finished = state in _TERMINAL
    return None


_ASKING = TaskState.input_required


def _status_words(task: Task) -> str:
    said = task.status.message
    return " ".join(p.root.text for p in said.parts if hasattr(p.root, "text")) if said else ""


# Cancels nobody waits for, and the client each one uses. An agent that does
# not answer must not hold up a result that is ready.
_background: dict[asyncio.Task[Any], TacoClient] = {}


def _in_background(job: asyncio.Task[Any], client: TacoClient) -> None:
    _background[job] = client  # asyncio only keeps weak references
    job.add_done_callback(lambda done: _background.pop(done, None))


async def finish_background(clients: Collection[TacoClient], timeout: float) -> None:
    """Give the cancels that go through these clients time to arrive."""
    end = time.monotonic() + timeout
    while jobs := [job for job, client in _background.items() if client in clients]:
        left = end - time.monotonic()
        if left <= 0:
            logger.warning("%d requests were not canceled in time", len(jobs))
            return
        await asyncio.wait(jobs, timeout=left)


# ---------------------------------------------------------------------------
# Time
# ---------------------------------------------------------------------------


def as_deadline(value: float | Deadline) -> Deadline:
    return value if isinstance(value, Deadline) else Deadline(value)


def _seconds_left(deadline: datetime | None) -> float | None:
    if deadline is None:
        return None
    return max(0.0, (deadline - datetime.now(timezone.utc)).total_seconds())


def _cancel_timeout(link: JobLink | None) -> float:
    """Seconds to wait for a branch to stop.

    An agent waits longer than the agents below it, so a slow leaf is reported
    by its own parent instead of making every level above give up.
    """
    below = link.max_depth - link.depth if link else DEFAULT_MAX_DEPTH
    return 2.0 * (min(max(0, below), DEFAULT_MAX_DEPTH) + 1)  # the caller chose max_depth
