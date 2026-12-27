"""Whose move is it? The two fields of the draft ADR-0014, for both sides.

The SDK does not have this yet. :func:`say` and :func:`listen` reach into its
internals, which the SDK would do itself if the draft is accepted. The wire
format is in :func:`write` and :func:`read`, and they need nothing but JSON.
"""

import uuid
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from taco import SWARM_EXTENSION_URI, TacoAgent
from taco.server import _enqueue
from taco.types import Message, Role, TaskState, TaskStatus, TaskStatusUpdateEvent

ANOTHER_COMPANY, YOU = "another-company", "you"

# What A2A's own states already say.
_BY_STATE = {"input-required": "you", "auth-required": "a person there"}
_BY_FIELD = {ANOTHER_COMPANY: "another company", YOU: "you"}
_OVER = {"completed", "failed", "canceled", "rejected"}


@dataclass(frozen=True)
class Ball:
    """Who has to act next, and when that company expects to answer."""

    who: str
    expected_by: datetime | None = None

    def __str__(self) -> str:
        when = f", expects to answer by {self.expected_by:%H:%M:%S}" if self.expected_by else ""
        return f"waiting for {self.who}{when}"


def write(expected_by: datetime | None = None, waiting_for: str | None = None) -> dict[str, Any]:
    """The metadata of a status message."""
    said: dict[str, Any] = {}
    if waiting_for is not None:
        said["waitingFor"] = waiting_for
    if expected_by is not None:
        if expected_by.tzinfo is None:
            raise ValueError("expected_by needs a time zone")
        said["expectedBy"] = expected_by.astimezone(timezone.utc).isoformat()
    return {SWARM_EXTENSION_URI: said}


def read(state: str, metadata: dict[str, Any] | None, now: datetime) -> Ball | None:
    """Who has to act, or None when the task is over. Never raises.

    Another company wrote this, so whatever is not understood is left out.
    """
    if state in _OVER:
        return None
    said = (metadata or {}).get(SWARM_EXTENSION_URI)
    said = said if isinstance(said, dict) else {}
    waiting_for = said.get("waitingFor")
    named = _BY_FIELD.get(waiting_for, "them") if isinstance(waiting_for, str) else "them"
    who = _BY_STATE.get(state, named)
    try:
        expected_by = datetime.fromisoformat(said["expectedBy"].replace("Z", "+00:00"))
        # Past: it was wrong, so it says nothing any more. Years ahead: a mistake.
        if not now < expected_by < now + timedelta(days=366):
            expected_by = None
    except (KeyError, AttributeError, TypeError, ValueError, OverflowError):
        expected_by = None
    return Ball(who, expected_by)


# --- what the SDK would do itself -------------------------------------------

_task: ContextVar[Any] = ContextVar("task")


def may_say(agent: TacoAgent, *, times: bool = True, waits: bool = True) -> TacoAgent:
    """The owner's two switches: without this, :func:`say` does nothing."""
    executor = agent._server._executor
    run = executor.execute

    async def execute(context: Any, queue: Any) -> None:
        _task.set((context, queue, times, waits))
        await run(context, queue)

    executor.execute = execute
    return agent


async def say(expected_by: datetime | None = None, waiting_for: str | None = None) -> None:
    """Tell the caller, from inside a handler. It holds until the next status."""
    if (task := _task.get(None)) is None:
        return
    context, queue, times, waits = task
    message = Message(
        role=Role.agent,
        parts=[],
        message_id=str(uuid.uuid4()),
        metadata=write(expected_by if times else None, waiting_for if waits else None),
    )
    status = TaskStatus(state=TaskState.working, message=message)
    await _enqueue(
        queue,
        TaskStatusUpdateEvent(
            task_id=context.task_id, context_id=context.context_id, status=status, final=False
        ),
    )


def listen(client: Any, heard: Callable[[Ball], None]) -> None:
    """Call ``heard`` with what this peer says while ``fan_out`` waits for it."""
    get_task = client.get_task

    async def watched(*args: Any, **kwargs: Any) -> Any:
        task = await get_task(*args, **kwargs)
        message = task.status.message
        now = datetime.now(timezone.utc)
        ball = read(task.status.state.value, message.metadata if message else None, now)
        if ball:
            heard(ball)
        return task

    client.get_task = watched
