"""Ask several agents again and again until their answers fit together.

What one trade answers can change what another has to be asked. A larger unit
needs more power, the new feeder heats a room, and that room needs a drain.
:meth:`taco.TacoAgent.coordinate` runs those rounds in code: it asks everyone
whose question changed, all at once, and stops when no question changes.

The loop knows nothing about construction. The caller says what to ask, as a
plain function of the answers so far (ADR-0012)::

    def questions(answers: list[Reply]) -> list[Ask]:
        if not any(reply.data.get("needsPower") for reply in answers):
            return [Ask(mechanical, "change-order-analysis", change)]
        return [
            Ask(mechanical, "change-order-analysis", change),
            Ask(electrical, "change-order-analysis", {**change, "newLoad": True}),
        ]

    result = await agent.coordinate(questions, hop="subcontracted", deadline=600)

A list of who does what can be wrong. :class:`taco.SharedWork` can stand in for
the function: it asks everyone about work that nobody takes (ADR-0016).

The guide "Jobs across companies" has a full example.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Literal

from pydantic_core import to_jsonable_python

from .shared_work import OpenNeed, SharedWork, _Sharing
from .swarm import (
    DEFAULT_MAX_DEPTH,
    Ask,
    Basis,
    Deadline,
    Hop,
    JobLimitError,
    Peer,
    Reply,
    _ask_id,
    _hash,
    _seconds_left,
    as_deadline,
    current_job,
    fan_out,
)

if TYPE_CHECKING:
    from .agent import TacoAgent

logger = logging.getLogger("taco.coordination")

DEFAULT_MAX_ROUNDS = 10

Questions = Callable[[list[Reply]], Sequence[Ask]]
"""Every question that should stand, given the usable answers so far."""

Check = Callable[[Reply], Any]
"""Raises when an answer cannot be used."""

Stopped = Literal["settled", "in-circles", "out-of-rounds", "out-of-time", "out-of-budget"]


@dataclass
class Coordination:
    """How a :meth:`~taco.TacoAgent.coordinate` ended."""

    replies: list[Reply]
    """The last reply to every question that still stood at the end."""
    stopped: Stopped
    """``settled``: no question was left to ask. Anything else means the
    answers do not fit together yet."""
    rounds: int
    requests: int
    """How many requests were sent in all rounds together."""
    missing_peers: list[str] = field(default_factory=list)
    """Addresses in ``peers=`` that had never answered when this started. What
    those agents do is not known, so nobody could decide to ask them."""
    open_needs: list[OpenNeed] = field(default_factory=list)
    """Work that nobody takes, or that more than one agent takes. Only known
    when the questions came from a :class:`~taco.SharedWork`."""
    no_answer: list[Peer] = field(default_factory=list)
    """Agents that were asked about work nobody took, and gave no usable answer.
    Somebody else took it, so the result can be complete without them. But they
    may have wanted the same work, or be affected in another way."""

    @property
    def answers(self) -> list[Reply]:
        """Usable answers to questions that did not change afterwards."""
        return [r for r in self.replies if r.state == "answered"]

    @property
    def not_usable(self) -> list[Reply]:
        """Who is missing or outdated, and why."""
        return [r for r in self.replies if r.state != "answered"]

    @property
    def complete(self) -> bool:
        """The answers fit together and nobody who was asked is missing.

        False when nobody was asked. With a :class:`~taco.SharedWork`, also
        false while :attr:`open_needs` lists anything, but true without the
        agents in :attr:`no_answer`. With a function of your
        own it says nothing about agents that were never asked. Look at
        :attr:`missing_peers` too.
        """
        return (
            self.stopped == "settled"
            and bool(self.replies)
            and not self.not_usable
            and not self.open_needs
        )


_CUT_OFF = ("late", "waiting-for-approval")

_Key = tuple[str, str]  # the agent's address and the task type


@dataclass
class _Asked:
    """One question that was sent, and what came back."""

    question: str
    last: Reply
    usable: Reply | None
    ask_id: str


def _by_key(asks: Sequence[Ask]) -> dict[_Key, Ask]:
    if inspect.iscoroutine(asks):
        asks.close()
        raise TypeError("questions() must be a plain function, not an async one")
    asks = list(asks)
    found = {(ask.peer.url, ask.task_type): ask for ask in asks}
    if len(found) != len(asks):
        raise ValueError("questions() returned two asks of the same type for one agent")
    return found


def _checked(reply: Reply, check: Check | None) -> Reply:
    """Another company wrote the answer, so checking it may fail in any way."""
    if check is None or reply.state != "answered":
        return reply
    try:
        check(reply)
    except Exception as exc:
        reason = f"its answer did not pass the check: {type(exc).__name__}: {exc}"
        return replace(reply, state="failed", reason=reason)
    return reply


def _both(sharing: _Sharing, check: Check | None) -> Check:
    def checks(reply: Reply) -> None:
        sharing.check(reply)
        if check is not None:
            check(reply)

    return checks


async def coordinate(
    agent: TacoAgent,
    questions: Questions | SharedWork,
    *,
    check: Check | None = None,
    deadline: float | Deadline | None = None,
    round_deadline: float | None = None,
    max_rounds: int = DEFAULT_MAX_ROUNDS,
    basis: Basis | None = None,
    hop: Hop = "delegated",
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> Coordination:
    """See :meth:`taco.TacoAgent.coordinate`."""
    # One reference for all rounds, so an agent can see that they belong together.
    job_ref = uuid.uuid4().hex[:16]
    how, complete, missing = "failed", False, agent.missing_peers
    open_needs = 0
    sharing: _Sharing | None = None
    if isinstance(questions, SharedWork):
        questions = sharing = questions._start()
        check = _both(sharing, check)
    try:
        result = await _rounds(
            agent,
            questions,
            job_ref,
            missing,
            check=check,
            deadline=deadline,
            round_deadline=round_deadline,
            max_rounds=max_rounds,
            basis=basis,
            hop=hop,
            max_depth=max_depth,
        )
        if sharing:
            result.open_needs = sharing.open_needs(result.answers)
            open_needs = len(result.open_needs)
            result.no_answer = sharing.no_answer(result.replies)
        how, complete = result.stopped, result.complete
        return result
    except asyncio.CancelledError:
        how = "canceled"
        raise
    finally:
        agent._note_job(
            "ended",
            run=job_ref,
            how=how,
            complete=complete,
            missing=missing,
            open_needs=open_needs,
        )


async def _rounds(
    agent: TacoAgent,
    questions: Questions,
    job_ref: str,
    missing: list[str],
    *,
    check: Check | None,
    deadline: float | Deadline | None,
    round_deadline: float | None,
    max_rounds: int,
    basis: Basis | None,
    hop: Hop,
    max_depth: int,
) -> Coordination:
    if max_rounds < 1:
        raise ValueError("max_rounds must be at least 1")
    if round_deadline is not None and not round_deadline > 0:
        raise ValueError("deadlines are in seconds from now and must be positive")
    total = None if deadline is None else as_deadline(deadline)
    read_basis = basis if callable(basis) else lambda: basis or {}
    job = current_job()

    def seconds_left() -> float | None:
        limits = [_seconds_left(job.deadline) if job else None]
        limits.append(None if total is None else total.seconds_left)
        return min((s for s in limits if s is not None), default=None)

    asked: dict[_Key, _Asked] = {}
    seen: set[frozenset[tuple[_Key, str]]] = set()
    revisions: dict[str, str] | None = None
    rounds = requests = 0
    detail = ""

    while True:
        asks = _by_key(questions([a.usable for a in asked.values() if a.usable]))
        current = dict(read_basis())
        if current != revisions:  # a new drawing: the same questions are new again
            seen.clear()
            first_time, revisions = revisions is None, current
            if isinstance(questions, _Sharing) and not first_time:
                # Old answers must not keep work alive that nobody needs any more.
                questions.start_over()
                asked = {key: replace(a, usable=None) for key, a in asked.items()}
                continue
        wanted = {key: _hash([to_jsonable_python(ask.data), current]) for key, ask in asks.items()}
        # A question that no longer stands takes its answer with it. The others
        # may have been built from that answer, so work them out again. This
        # ends: every time, fewer answers are left.
        withdrawn = asked.keys() - asks.keys()
        if withdrawn:
            for key in withdrawn:
                agent._note_job("withdrawn", ask=asked[key].ask_id)
            asked = {key: a for key, a in asked.items() if key not in withdrawn}
            continue
        todo = [key for key in asks if key not in asked or asked[key].question != wanted[key]]
        state = frozenset(wanted.items())
        left = seconds_left()
        stopped: Stopped
        out_of_time = left is not None and left <= 0
        if not todo:
            cut_off = any(a.last.state in _CUT_OFF for a in asked.values())
            stopped = "out-of-time" if out_of_time and cut_off else "settled"
            break
        if state in seen:
            stopped = "in-circles"
            break
        if rounds == max_rounds:
            stopped = "out-of-rounds"
            break
        if out_of_time:
            stopped = "out-of-time"
            break
        try:
            got = await fan_out(
                agent,
                [asks[key] for key in todo],
                deadline=total,
                round_deadline=round_deadline,
                basis=read_basis,
                hop=hop,
                max_depth=max_depth,
                job_ref=job_ref,
                round_number=rounds + 1,
            )
        except JobLimitError as exc:
            if rounds == 0:  # nothing to lose: the caller made a mistake
                raise
            logger.warning("Stopped after round %d: %s", rounds, exc)
            stopped, detail = "out-of-budget", f": {exc}"
            break
        seen.add(state)
        rounds += 1
        requests += len(todo)
        for n, (key, raw) in enumerate(zip(todo, got.replies, strict=True)):
            reply = _checked(raw, check)
            ask_id = _ask_id(job_ref, rounds, n)
            if reply.state != raw.state:
                agent._note_job("replied", ask=ask_id, state=reply.state, reason=reply.reason)
            before = asked.get(key)
            usable = reply if reply.state == "answered" else before.usable if before else None
            asked[key] = _Asked(wanted[key], reply, usable, ask_id)
        # questions() sees the answers in the order it asked, in every round.
        asked = {key: asked[key] for key in asks}
        logger.debug("Round %d: asked %d, %d usable", rounds, len(todo), len(got.answers))

    replies = []
    for key, ask in asks.items():
        known = asked.get(key)
        if known is None:
            replies.append(
                Reply(ask, "not-asked", reason=f"stopped before that: {stopped}{detail}")
            )
        elif key in todo and known.last.state == "answered":
            reason = f"its question or a revision changed later, then: {stopped}{detail}"
            replies.append(replace(known.last, state="out-of-date", reason=reason))
            agent._note_job("replied", ask=known.ask_id, state="out-of-date", reason=reason)
        else:
            replies.append(known.last)
    if not replies:
        logger.warning("Nobody was asked, so the result is not complete")
    return Coordination(replies, stopped, rounds, requests, missing)
