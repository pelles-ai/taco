"""EventBus — central event collection with ring buffer and WebSocket fan-out."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger("taco.monitor")

# Maximum items per subscriber queue before dropping events
_SUBSCRIBER_QUEUE_MAX = 500

# What is kept of shared jobs. Other companies write some of the text in it.
_MAX_JOB_EVENTS = 5000
_MAX_TEXT = 300
_MAX_ENTRIES = 50


def _short(value: Any) -> Any:
    if isinstance(value, str):
        return value if len(value) <= _MAX_TEXT else value[: _MAX_TEXT - 1] + "…"
    if isinstance(value, dict):
        return {_short(k): _short(v) for k, v in list(value.items())[:_MAX_ENTRIES]}
    if isinstance(value, list):
        return [_short(v) for v in value[:_MAX_ENTRIES]]
    return value


def make_event(
    *,
    kind: str,
    method: str = "",
    direction: str = "internal",
    summary: str = "",
    payload: Any = None,
    duration_ms: float | None = None,
    error: str | None = None,
    task_id: str | None = None,
    task_type: str | None = None,
    agent_name: str | None = None,
) -> dict[str, Any]:
    """Build a monitor event dict with standard fields."""
    return {
        "id": str(uuid.uuid4()),
        "ts": datetime.now(timezone.utc).isoformat(),
        "kind": kind,
        "method": method,
        "direction": direction,
        "summary": summary,
        "payload": payload,
        "duration_ms": duration_ms,
        "error": error,
        "task_id": task_id,
        "task_type": task_type,
        "agent_name": agent_name,
    }


class EventBus:
    """Async-safe event store with subscriber fan-out.

    Events are stored in a fixed-size ring buffer (``deque(maxlen=N)``).
    WebSocket consumers subscribe via async queues and receive events in
    real time.  If a consumer falls behind, events are dropped for that
    consumer (no back-pressure on emitters).
    """

    def __init__(self, max_events: int = 2000) -> None:
        self._events: deque[dict[str, Any]] = deque(maxlen=max_events)
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        # Shared jobs have their own log: polling for answers fills the other one.
        self._job_events: deque[dict[str, Any]] = deque(maxlen=_MAX_JOB_EVENTS)
        self._job_count = 0
        self.instance = uuid.uuid4().hex
        """New for every start, so a reader can tell that the numbers began again."""

    def emit(self, event: dict[str, Any]) -> None:
        """Record an event and fan out to all subscribers.

        This is intentionally **synchronous** so it can be called from
        both sync middleware and async handlers without awaiting.
        """
        self._events.append(event)

        for queue in list(self._subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                logger.debug("Dropping monitor event for slow subscriber")

    def note_job(self, kind: str, **fields: Any) -> None:
        """Record what happened to a shared job: who and when, never the content."""
        self._job_count += 1
        event = {"n": self._job_count, "at": time.time(), "kind": kind}
        self._job_events.append({**event, **{k: _short(v) for k, v in fields.items()}})

    def jobs_after(self, n: int = 0) -> list[dict[str, Any]]:
        """Job events with a number above ``n``, oldest first."""
        return [event for event in self._job_events if event["n"] > n]

    def get_history(self, limit: int = 200, offset: int = 0) -> list[dict[str, Any]]:
        """Return stored events (oldest first).

        Args:
            limit: Maximum number of events to return.
            offset: Number of events to skip from the start.
        """
        events = list(self._events)
        return events[offset : offset + limit] if limit else events[offset:]

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        """Create and register a subscriber queue."""
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(
            maxsize=_SUBSCRIBER_QUEUE_MAX,
        )
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        """Remove a subscriber queue."""
        self._subscribers.discard(queue)

    def clear(self) -> None:
        """Clear all stored events."""
        self._events.clear()
        self._job_events.clear()

    @property
    def event_count(self) -> int:
        return len(self._events)

    @property
    def max_events(self) -> int:
        return self._events.maxlen or 0
