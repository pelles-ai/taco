"""The swarm layer: one job shared by agents of several companies.

A2A hands one task to one agent. This module adds what a job with many
branches needs on top, as the A2A extension ``x-swarm`` (ADR-0011):

- every request says which job it belongs to and what its limits are
  (:class:`JobLink`: depth, deadline, budget, document revisions);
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
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import TYPE_CHECKING, Any, Literal

from pydantic import AwareDatetime, Field, ValidationError

from ._compat import extract_structured_data, restore_integers
from .errors import TacoTaskError
from .types import (
    A2ABaseModel,
    AgentCapabilities,
    AgentCard,
    AgentExtension,
    Artifact,
    Task,
    TaskState,
    get_construction_ext,
)

if TYPE_CHECKING:
    from .agent import TacoAgent
    from .client import TacoClient

logger = logging.getLogger("taco.swarm")

SWARM_EXTENSION_URI = "https://taco.construction/extensions/x-swarm/v1"
"""Names the extension, and is the metadata key its data travels under."""

DEFAULT_MAX_DEPTH = 5
HIGHEST_MAX_DEPTH = 32
Hop = Literal["delegated", "subcontracted"]

_TERMINAL = {TaskState.completed, TaskState.canceled, TaskState.failed, TaskState.rejected}
_POLL_FIRST, _POLL_MAX = 0.05, 2.0
_POLL_FAILURES = 5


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


def _hash(value: Any) -> str:
    text = json.dumps(
        restore_integers(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return "sha256:" + hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def content_hash(artifact: Artifact) -> str:
    """A fingerprint of what an artifact says: its parts, in order.

    Both companies get the same value, whichever A2A version carried it. The
    name, the description, the ids and the metadata are not part of it. (The
    answering server checks separately that those did not change after a
    person approved them.)
    """
    parts = []
    for part in artifact.parts:
        raw = part.root.model_dump(mode="json", by_alias=True, exclude_none=True)
        raw.pop("metadata", None)
        parts.append(raw)
    return _hash(parts)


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
    except ValidationError:
        return None
    return approval if approval.content_hash == content_hash(artifact) else None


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
    if not any(e.uri == SWARM_EXTENSION_URI for e in existing):
        card.capabilities.extensions = [
            *existing,
            AgentExtension(
                uri=SWARM_EXTENSION_URI,
                description="Job limits, tree cancel, approvals and sources across agents",
                required=False,
            ),
        ]
    return card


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
    finished: bool = False
    abandoned: bool = False


@dataclass(eq=False)
class _Outgoing:
    """A request on its way. Its task id is not known yet."""

    peer: Peer
    abandoned: bool = False
    """Nobody waits any more: cancel the task as soon as its id is known."""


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
        """Hand the answer to the waiting handler, from any thread."""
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
        for outgoing in self.sending.values():
            outgoing.abandoned = True
        for child in self.children:
            if not child.finished:
                self.cancel_later(child)

    def cancel_later(self, child: _Child) -> None:
        """Cancel one branch without making anyone wait for it."""
        if child.abandoned:
            return
        child.abandoned = True

        async def cancel() -> None:
            report = await self.cancel_child(child, time.monotonic() + _cancel_timeout(self.link))
            if report.outcome == "could-not-stop":
                logger.warning("Could not stop %s: %s", child.peer.name, report.detail)

        job = asyncio.ensure_future(cancel())
        _background.add(job)  # asyncio only keeps weak references
        job.add_done_callback(_background.discard)

    async def cancel_child(self, child: _Child, end: float) -> BranchReport:
        """Cancel one branch, by ``end`` on the monotonic clock."""
        name = child.peer.name
        if child.finished:
            return BranchReport(agent=name, outcome="already-finished", all_stopped=True)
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

    ``None`` outside a handler, or when the caller sent no job.
    """
    scope = _scope.get()
    return scope.link if scope else None


async def request_approval(
    artifact: Artifact,
    *,
    commitment: Commitment | str = Commitment.firm_offer,
    reason: str | None = None,
) -> Artifact:
    """Wait until a person at this company approves ``artifact``, then return it.

    Call it inside a handler and return the result. The task shows the caller
    ``auth-required`` meanwhile: A2A's state for "someone on this side has to
    act; the task goes on by itself afterwards". The person's own tool lists
    what waits with ``agent.pending_approvals()`` and answers with
    ``agent.approve(...)`` or ``agent.reject(...)``. No A2A message can approve
    anything, so another company's agent cannot either.

    What waits is kept in memory: it is lost when the process restarts.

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
    scope.pending = pending
    try:
        await scope.emit(TaskState.auth_required, "Waiting for a person to approve this answer")
        approval = await pending._decision
        await scope.emit(TaskState.working, "Approved")
    finally:
        scope.pending = None
    scope.approvals[approval.content_hash] = (level, approval, shown)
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
class FanOutResult:
    """Every reply, sorted into the ones to use and the ones not to."""

    replies: list[Reply]
    needed: int

    @property
    def answers(self) -> list[Reply]:
        return [r for r in self.replies if r.state == "answered"]

    @property
    def not_usable(self) -> list[Reply]:
        """Who is missing and why. Agents that were not needed do not count."""
        return [r for r in self.replies if r.state not in ("answered", "not-needed")]

    @property
    def complete(self) -> bool:
        return len(self.answers) >= self.needed


Basis = Mapping[str, str] | Callable[[], Mapping[str, str]]


async def fan_out(
    agent: TacoAgent,
    asks: Sequence[Ask],
    *,
    need: int | None = None,
    deadline: float | None = None,
    basis: Basis | None = None,
    hop: Hop = "delegated",
    max_depth: int = DEFAULT_MAX_DEPTH,
    job_ref: str | None = None,
) -> FanOutResult:
    """See :meth:`taco.TacoAgent.fan_out`.

    ``job_ref`` keeps one reference over several rounds of the same job.
    """
    if need is not None and not 1 <= need <= len(asks):
        raise ValueError(f"need must be between 1 and {len(asks)}, not {need}")
    needed = len(asks) if need is None else need
    if deadline is not None and deadline <= 0:
        raise ValueError("deadline is in seconds from now and must be positive")
    scope = _scope.get() or TaskScope(agent=agent.agent_card.name)
    read_basis = basis if callable(basis) else lambda: basis or {}
    links = _links(scope, asks, deadline, dict(read_basis()), hop, max_depth, job_ref)
    wait = _seconds_left(links[0].deadline) if links else None
    if wait == 0:  # do not start work nobody can use
        late = [Reply(ask, "late", reason="the deadline had already passed") for ask in asks]
        return FanOutResult(late, needed)
    started: list[_Child | _Outgoing] = []
    waiting: set[int] = set()

    def judge(reply: Reply, sent: JobLink) -> Reply:
        # "out-of-date" is looked at again: the drawing may have changed back.
        if reply.state not in ("answered", "out-of-date") or reply.artifact is None:
            return reply
        if reply.commitment.binding and reply.approval is None:
            reply.state = "not-approved"
            reply.reason = f"marked {reply.commitment.value} without an approval of this content"
            return reply
        used = {**sent.basis, **(reply.source.basis if reply.source else {})}
        needed_now = {**sent.basis, **read_basis()}  # also what our own caller asked for
        old = {k: v for k, v in needed_now.items() if used.get(k, v) != v}
        if old:
            reply.state = "out-of-date"
            reply.reason = ", ".join(f"{k}: used {used[k]}, now {v}" for k, v in old.items())
        else:
            reply.state, reply.reason = "answered", None
        return reply

    jobs: dict[asyncio.Task[Reply], tuple[Ask, JobLink]] = {
        asyncio.ensure_future(_ask_one(agent, scope, ask, link, started, waiting)): (
            ask,
            link,
        )
        for ask, link in zip(asks, links, strict=True)
    }
    order = list(jobs)
    replies: dict[asyncio.Task[Reply], Reply] = {}
    end = None if wait is None else time.monotonic() + wait
    try:
        open_jobs = set(order)
        while open_jobs:
            left = None if end is None else max(0.0, end - time.monotonic())
            done, open_jobs = await asyncio.wait(
                open_jobs, timeout=left, return_when=asyncio.FIRST_COMPLETED
            )
            if not done:
                break  # the deadline
            for job in done:
                replies[job] = judge(job.result(), jobs[job][1])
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
        _abandon(scope, started)
    except BaseException:  # canceled, or the caller's revision check failed
        for job in order:
            job.cancel()
        await asyncio.gather(*order, return_exceptions=True)
        if not scope.canceling:  # a canceled task's server does this itself
            _abandon(scope, started)
        raise
    # A revision may have changed while the last answers came in.
    for job, reply in replies.items():
        judge(reply, jobs[job][1])
    return FanOutResult([replies[job] for job in order], needed)


def _answered(replies: Mapping[Any, Reply]) -> int:
    return sum(r.state == "answered" for r in replies.values())


def _links(
    scope: TaskScope,
    asks: Sequence[Ask],
    deadline: float | None,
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
    ends = [above.deadline] if above and above.deadline else []
    if deadline is not None:
        ends.append(datetime.now(timezone.utc) + timedelta(seconds=deadline))
    _spend(scope, asks)
    delegated = hop == "delegated"
    root = (above.root_task_id if above else None) or scope.task_id
    # Within one company's limits the reference stays the same. A
    # subcontractor gets a new one that says nothing about ours.
    kept = above.job_ref if above and delegated else None
    reference = kept or job_ref or _hash([scope.task_id, id(scope), time.time_ns()])[7:23]
    return [
        JobLink(
            hop=hop,
            job_ref=reference,
            depth=depth,
            max_depth=top,
            deadline=min(ends) if ends else None,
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


async def _ask_one(
    agent: TacoAgent,
    scope: TaskScope,
    ask: Ask,
    link: JobLink,
    started: list[_Child | _Outgoing],
    waiting: set[int],
) -> Reply:
    """Send one request and wait for its task to end."""
    import httpx  # comes with the client extra

    from .client import EXTENSION_HEADERS

    client = agent._get_or_create_client(ask.peer.url)
    outgoing = _Outgoing(ask.peer)
    started.append(outgoing)
    announced = {**(ask.headers or {}), EXTENSION_HEADERS[0]: SWARM_EXTENSION_URI}

    async def send() -> tuple[Task, _Child]:
        try:
            task = await client.send_message(
                ask.task_type,
                ask.data,
                return_immediately=True,
                headers=announced,
                metadata=_write(None, job=_dump(link)),
            )
        except httpx.TransportError as exc:
            if not isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)):
                scope.unconfirmed.append(outgoing)
            raise
        child = _Child(ask.peer, client, task.id, ask.headers)
        child.finished = task.status.state in _TERMINAL
        scope.children.append(child)
        started.append(child)
        if outgoing.abandoned and not child.finished:
            scope.cancel_later(child)
        return task, child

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

    pause, failures = _POLL_FIRST, 0
    while task.status.state not in _TERMINAL:
        if task.status.state == TaskState.input_required:
            return Reply(ask, "failed", reason="asked for more input", task=task)
        if task.status.state == TaskState.auth_required:
            waiting.add(id(ask))
        else:
            waiting.discard(id(ask))
        await asyncio.sleep(pause)
        pause = min(pause * 1.5, _POLL_MAX)
        try:
            task = await client.get_task(child.task_id, headers=ask.headers)
            failures = 0
        except Exception as exc:
            failures += 1
            if failures >= _POLL_FAILURES:
                return Reply(ask, "failed", reason=f"lost contact: {type(exc).__name__}")
    child.finished = True
    if task.status.state != TaskState.completed:
        said = task.status.message
        words = " ".join(p.root.text for p in said.parts if hasattr(p.root, "text")) if said else ""
        return Reply(ask, "failed", reason=words or task.status.state.value, task=task)
    if not task.artifacts:
        return Reply(ask, "failed", reason="finished without an answer", task=task)
    return Reply(ask, "answered", task=task)


_background: set[asyncio.Task[None]] = set()


def _abandon(scope: TaskScope, started: Sequence[_Child | _Outgoing]) -> None:
    """Cancel what one fan-out started and nobody waits for any more.

    In the background: an agent that does not answer must not hold up a
    result that is ready.
    """
    for item in started:
        if isinstance(item, _Outgoing):
            item.abandoned = True
        elif not item.finished:
            scope.cancel_later(item)


# ---------------------------------------------------------------------------
# Time
# ---------------------------------------------------------------------------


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
