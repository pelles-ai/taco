"""TACO Agent Monitor — opt-in live tracing UI for A2A communications.

Usage::

    # Option 1: via A2AServer constructor
    server = A2AServer(agent_card, enable_monitor=True)

    # Option 2: explicit
    from taco.monitor import enable_monitor
    enable_monitor(server=server)
    # Monitor UI is now at /monitor on the server's port
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any

from ._event_bus import EventBus, make_event
from ._server import MonitorServer

if TYPE_CHECKING:
    from ..client import TacoClient
    from ..registry import AgentRegistry
    from ..server import A2AServer

logger = logging.getLogger("taco.monitor")

__all__ = ["EventBus", "MonitorServer", "enable_monitor", "get_event_bus"]

# ---------------------------------------------------------------------------
# Singleton event bus
# ---------------------------------------------------------------------------

_default_bus: EventBus | None = None


def get_event_bus(max_events: int = 2000) -> EventBus:
    """Get or create the process-wide EventBus.

    Used only for clients and registries instrumented without a server.
    Each monitored :class:`A2AServer` has its own bus (``server.monitor_event_bus``),
    so two agents in one process never show each other's traffic.
    """
    global _default_bus
    if _default_bus is None:
        _default_bus = EventBus(max_events=max_events)
    elif _default_bus.max_events != max_events:
        logger.warning(
            "EventBus already created with max_events=%d, ignoring requested %d",
            _default_bus.max_events,
            max_events,
        )
    return _default_bus


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def enable_monitor(
    *,
    server: A2AServer | None = None,
    client: TacoClient | None = None,
    registry: AgentRegistry | None = None,
    agent_name: str | None = None,
    max_events: int = 2000,
    auth_token: str | None = None,
) -> None:
    """Enable the Agent Monitor for the given server/client/registry.

    Instruments the provided objects so their A2A traffic appears in the
    monitor UI, and mounts the monitor routes onto the server's app at
    ``/monitor``.

    The monitor shows every request and response payload. Set
    ``auth_token`` before exposing the agent's port beyond your machine;
    the UI is then opened as ``/monitor/#token=<token>``.

    With a ``server``, events go to that server's own bus
    (``server.monitor_event_bus``), and a ``client`` or ``registry`` passed
    alongside reports into it too. Without one they use the process-wide bus
    from :func:`get_event_bus`.
    """
    if server is not None:
        bus = getattr(server, "monitor_event_bus", None) or EventBus(max_events=max_events)
        server.monitor_event_bus = bus
    else:
        bus = get_event_bus(max_events)

    if server is not None:
        _instrument_server(server, bus)
        if agent_name is None:
            agent_name = server.agent_card.name

    if client is not None:
        _instrument_client(client, bus)

    if registry is not None:
        _instrument_registry(registry, bus)

    if server is not None:
        monitor = MonitorServer(
            bus,
            agent_name=agent_name or "TACO Agent",
            auth_token=auth_token,
        )
        monitor.mount_on(server.app)


# ---------------------------------------------------------------------------
# Server instrumentation
# ---------------------------------------------------------------------------


def _instrument_server(server: A2AServer, bus: EventBus) -> None:
    """Add monitoring middleware and executor wrapper to an A2AServer."""
    _add_server_middleware(server, bus)
    _wrap_executor(server, bus)


def _add_server_middleware(server: A2AServer, bus: EventBus) -> None:
    """Add ASGI middleware that traces incoming JSON-RPC requests.

    Written as plain ASGI rather than ``BaseHTTPMiddleware``: the response is
    passed through message by message, so ``message/stream`` SSE responses
    reach the caller as they are produced. Only non-streaming bodies are
    copied for the trace.
    """
    agent_name = server.agent_card.name

    class _MonitorMiddleware:
        def __init__(self, app: Any) -> None:
            self.app = app

        async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
            # Only trace JSON-RPC POST to /
            if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] != "/":
                await self.app(scope, receive, send)
                return

            # Read the whole request body, then replay it to the app.
            received: list[Any] = []
            body_parts: list[bytes] = []
            while True:
                message = await receive()
                received.append(message)
                if message["type"] != "http.request":
                    break
                body_parts.append(message.get("body", b""))
                if not message.get("more_body", False):
                    break

            async def replay_receive() -> Any:
                if received:
                    return received.pop(0)
                return await receive()

            try:
                payload = json.loads(b"".join(body_parts))
            except ValueError:
                payload = None
            if not isinstance(payload, dict):
                await self.app(scope, replay_receive, send)
                return

            method = str(payload.get("method", "unknown"))
            params = payload.get("params", {})
            task_type = None
            if isinstance(params, dict):
                metadata = params.get("metadata")
                if isinstance(metadata, dict):
                    task_type = metadata.get("taskType")

            label = task_type or method
            bus.emit(
                make_event(
                    kind="incoming_request",
                    method=method,
                    direction="in",
                    summary=f"Received {label} request",
                    payload=params if isinstance(params, dict) else None,
                    task_id=params.get("id") if isinstance(params, dict) else None,
                    task_type=task_type,
                    agent_name=agent_name,
                )
            )

            start = time.monotonic()
            is_stream = False
            body_chunks: list[bytes] = []
            stream_events = 0
            last_stream_data: bytes | None = None
            line_buffer = b""

            async def traced_send(message: Any) -> None:
                nonlocal is_stream, stream_events, last_stream_data, line_buffer
                if message["type"] == "http.response.start":
                    for key, value in message.get("headers", []):
                        if key.lower() == b"content-type":
                            is_stream = value.lower().startswith(b"text/event-stream")
                elif message["type"] == "http.response.body":
                    chunk = message.get("body", b"")
                    if is_stream:
                        # Count SSE events without holding the stream back.
                        lines = (line_buffer + chunk).split(b"\n")
                        line_buffer = lines.pop()
                        for line in lines:
                            if line.startswith(b"data:"):
                                stream_events += 1
                                last_stream_data = line[len(b"data:") :].strip()
                    else:
                        body_chunks.append(chunk)
                await send(message)

            try:
                await self.app(scope, replay_receive, traced_send)
            finally:
                duration_ms = (time.monotonic() - start) * 1000
                raw = last_stream_data if is_stream else b"".join(body_chunks)
                resp_data: Any = None
                error: str | None = None
                try:
                    resp_data = json.loads(raw) if raw else None
                except ValueError:
                    resp_data = None
                if isinstance(resp_data, dict) and resp_data.get("error"):
                    err_obj = resp_data["error"]
                    error = (
                        err_obj.get("message", "Unknown error")
                        if isinstance(err_obj, dict)
                        else str(err_obj)
                    )
                summary = (
                    f"Streamed {label} response ({stream_events} events)"
                    if is_stream
                    else f"Sent {label} response"
                )
                bus.emit(
                    make_event(
                        kind="incoming_response",
                        method=method,
                        direction="in",
                        summary=summary,
                        payload=resp_data,
                        duration_ms=round(duration_ms, 1),
                        error=error,
                        task_type=task_type,
                        agent_name=agent_name,
                    )
                )

    server.app.add_middleware(_MonitorMiddleware)


class _OutcomeQueue:
    """Event-queue proxy that records how the task ended.

    The executor reports handler errors as a ``failed`` status event rather
    than raising, so the monitor reads the outcome off the queue.
    """

    def __init__(self, inner: Any, on_state: Any = None) -> None:
        self._inner = inner
        self._on_state = on_state
        self.state: int | None = None
        self.message: str | None = None

    async def enqueue_event(self, event: Any) -> None:
        from a2a.types.a2a_pb2 import TaskStatusUpdateEvent

        if isinstance(event, TaskStatusUpdateEvent):
            self.state = event.status.state
            texts = [p.text for p in event.status.message.parts if p.text]
            self.message = " ".join(texts) or None
            if self._on_state is not None:
                self._on_state(event.status.state)
        await self._inner.enqueue_event(event)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def _wrap_executor(server: A2AServer, bus: EventBus) -> None:
    """Wrap the executor's execute method to trace handler execution."""
    from a2a.types.a2a_pb2 import TaskState

    executor = server._executor
    original_execute = executor.execute
    agent_name = server.agent_card.name

    async def monitored_execute(context: Any, event_queue: Any) -> None:
        metadata = context.metadata or {}
        task_type = metadata.get("taskType", "unknown")
        task_id = context.task_id or "unknown"

        bus.emit(
            make_event(
                kind="handler_start",
                method=task_type,
                direction="internal",
                summary=f"Processing {task_type}",
                task_id=task_id,
                task_type=task_type,
                agent_name=agent_name,
            )
        )

        start = time.monotonic()
        on_state = _note_received(bus, metadata, task_id, task_type)
        outcome: Any = _OutcomeQueue(event_queue, on_state)  # duck-types EventQueue
        try:
            await original_execute(context, outcome)
            duration_ms = (time.monotonic() - start) * 1000
            if outcome.state == TaskState.TASK_STATE_FAILED:
                bus.emit(
                    make_event(
                        kind="handler_error",
                        method=task_type,
                        direction="internal",
                        summary=f"Failed processing {task_type}",
                        duration_ms=round(duration_ms, 1),
                        error=outcome.message,
                        task_id=task_id,
                        task_type=task_type,
                        agent_name=agent_name,
                    )
                )
                return
            verb = "Canceled" if outcome.state == TaskState.TASK_STATE_CANCELED else "Completed"
            bus.emit(
                make_event(
                    kind="handler_end",
                    method=task_type,
                    direction="internal",
                    summary=f"{verb} {task_type}",
                    duration_ms=round(duration_ms, 1),
                    task_id=task_id,
                    task_type=task_type,
                    agent_name=agent_name,
                )
            )
        except Exception as exc:
            duration_ms = (time.monotonic() - start) * 1000
            bus.emit(
                make_event(
                    kind="handler_error",
                    method=task_type,
                    direction="internal",
                    summary=f"Failed processing {task_type}: {exc}",
                    duration_ms=round(duration_ms, 1),
                    error=str(exc),
                    task_id=task_id,
                    task_type=task_type,
                    agent_name=agent_name,
                )
            )
            raise

    original_cancel = executor.cancel

    async def monitored_cancel(context: Any, event_queue: Any) -> None:
        await original_cancel(context, event_queue)
        bus.note_job("task", task=context.task_id, state="canceled")

    original_more_time = executor.give_more_time

    def monitored_more_time(task_id: str, deadline: datetime) -> datetime:
        in_force = original_more_time(task_id, deadline)
        bus.note_job("more-time", task=task_id, deadline=in_force.timestamp())
        return in_force

    executor.give_more_time = monitored_more_time  # type: ignore[method-assign]
    executor.execute = monitored_execute  # type: ignore[assignment]
    executor.cancel = monitored_cancel  # type: ignore[assignment]


def _note_received(bus: EventBus, metadata: Any, task_id: str, task_type: Any) -> Any:
    """Record a request that belongs to a shared job. Returns a way to note its states."""
    from a2a.types.a2a_pb2 import TaskState

    from ..errors import TacoTaskError
    from ..swarm import read_job_link

    try:
        link = read_job_link(metadata)
    except TacoTaskError:  # the server refuses it
        link = None
    if link is None:
        return None
    bus.note_job(
        "received",
        task=task_id,
        task_type=str(task_type),
        job_ref=link.job_ref,
        hop=link.hop,
        depth=link.depth,
        deadline=link.deadline.timestamp() if link.deadline else None,
        basis=link.basis,
    )

    def on_state(state: int) -> None:
        name = TaskState.Name(state).removeprefix("TASK_STATE_")
        bus.note_job("task", task=task_id, state=name.lower().replace("_", "-"))

    return on_state


# ---------------------------------------------------------------------------
# Client instrumentation
# ---------------------------------------------------------------------------


def _instrument_client(client: TacoClient, bus: EventBus) -> None:
    """Wrap TacoClient methods to trace outgoing RPC calls."""
    original_rpc = client._rpc_call
    original_discover = client.discover
    agent_url = client.agent_url

    async def monitored_rpc_call(
        method: str,
        params: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        task_type = None
        if isinstance(params, dict):
            task_type = (params.get("metadata") or {}).get("taskType")

        label = task_type or method
        bus.emit(
            make_event(
                kind="outgoing_request",
                method=method,
                direction="out",
                summary=f"Calling peer with {label}",
                payload=params,
                task_type=task_type,
            )
        )

        start = time.monotonic()
        try:
            result = await original_rpc(method, params, **kwargs)
            duration_ms = (time.monotonic() - start) * 1000
            bus.emit(
                make_event(
                    kind="outgoing_response",
                    method=method,
                    direction="out",
                    summary=f"Got reply for {label}",
                    payload=result,
                    duration_ms=round(duration_ms, 1),
                    task_type=task_type,
                )
            )
            return result
        except Exception as exc:
            duration_ms = (time.monotonic() - start) * 1000
            bus.emit(
                make_event(
                    kind="outgoing_response",
                    method=method,
                    direction="out",
                    summary=f"Peer call failed for {label}: {exc}",
                    duration_ms=round(duration_ms, 1),
                    error=str(exc),
                    task_type=task_type,
                )
            )
            raise

    async def monitored_discover() -> Any:
        bus.emit(
            make_event(
                kind="discovery",
                method="discover",
                direction="out",
                summary=f"Looking up agent at {agent_url}",
            )
        )

        start = time.monotonic()
        try:
            card = await original_discover()
            duration_ms = (time.monotonic() - start) * 1000
            bus.emit(
                make_event(
                    kind="discovery",
                    method="discover",
                    direction="out",
                    summary=f"Found agent: {card.name}",
                    payload=card.model_dump(by_alias=True, exclude_none=True),
                    duration_ms=round(duration_ms, 1),
                )
            )
            return card
        except Exception as exc:
            duration_ms = (time.monotonic() - start) * 1000
            bus.emit(
                make_event(
                    kind="discovery",
                    method="discover",
                    direction="out",
                    summary=f"Discovery failed for {agent_url}: {exc}",
                    duration_ms=round(duration_ms, 1),
                    error=str(exc),
                )
            )
            raise

    client._rpc_call = monitored_rpc_call  # type: ignore[assignment]
    client.discover = monitored_discover  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Registry instrumentation
# ---------------------------------------------------------------------------


def _instrument_registry(registry: AgentRegistry, bus: EventBus) -> None:
    """Wrap AgentRegistry.register to trace agent discovery."""
    original_register = registry.register

    async def monitored_register(agent_url: str) -> Any:
        bus.emit(
            make_event(
                kind="discovery",
                method="register",
                direction="out",
                summary=f"Discovering peer at {agent_url}",
            )
        )

        start = time.monotonic()
        try:
            card = await original_register(agent_url)
            duration_ms = (time.monotonic() - start) * 1000
            bus.emit(
                make_event(
                    kind="discovery",
                    method="register",
                    direction="out",
                    summary=f"Peer discovered: {card.name} at {agent_url}",
                    payload=card.model_dump(by_alias=True, exclude_none=True),
                    duration_ms=round(duration_ms, 1),
                    agent_name=card.name,
                )
            )
            return card
        except Exception as exc:
            duration_ms = (time.monotonic() - start) * 1000
            bus.emit(
                make_event(
                    kind="discovery",
                    method="register",
                    direction="out",
                    summary=f"Peer discovery failed: {agent_url}",
                    duration_ms=round(duration_ms, 1),
                    error=str(exc),
                )
            )
            raise

    registry.register = monitored_register  # type: ignore[assignment]
