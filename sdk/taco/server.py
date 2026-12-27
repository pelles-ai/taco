"""Lightweight A2A-compliant server base class.

Each TACO agent creates an A2AServer with an AgentCard and registers
async handlers for TACO task types. The server provides:

- GET  /.well-known/agent-card.json — A2A v0.3+ Agent Card discovery
- GET  /.well-known/agent.json      — Legacy Agent Card path (kept for back-compat)
- POST /                            — JSON-RPC 2.0 dispatch
- GET  /health                      — Health check endpoint

When ``enable_admin=True`` (requires ``admin_auth_token``):

- POST /admin/skills              — dynamic skill registration
- DELETE /admin/skills/{skill_id} — remove a skill
- GET  /admin/skills              — list current skills

Internally wires the A2A SDK v1 server primitives (``LegacyRequestHandler``
plus ``create_jsonrpc_routes``) and exposes the v0.3 wire format via the
``enable_v0_3_compat=True`` flag, so on-the-wire JSON is unchanged from
TACO 0.3.x.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import logging
import math
import re
import time
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine, Iterator
from datetime import datetime, timezone
from typing import Any, cast

from a2a.auth.user import User
from a2a.compat.v0_3 import conversions
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.context import ServerCallContext
from a2a.server.events import EventConsumer, EventQueue
from a2a.server.request_handlers import LegacyRequestHandler
from a2a.server.routes import create_jsonrpc_routes
from a2a.server.tasks import (
    InMemoryPushNotificationConfigStore,
    InMemoryTaskStore,
    PushNotificationConfigStore,
    ResultAggregator,
    TaskManager,
    TaskStore,
)
from a2a.types import a2a_pb2 as pb
from a2a.utils.errors import (
    ContentTypeNotSupportedError,
    InvalidParamsError,
    InvalidRequestError,
    TaskNotCancelableError,
    TaskNotFoundError,
    UnsupportedOperationError,
)
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from google.protobuf.json_format import MessageToDict, ParseDict

from ._compat import (
    extract_structured_data,
    make_artifact,
    make_data_part,
    make_text_part,
    restore_integers,
)
from .agent_card import ConstructionAgentCard
from .auth import (
    AuthContext,
    BearerAuthMiddleware,
    TokenVerifier,
    _set_current_auth,
    _starlette_auth_objects,
    auth_from_call_context,
    is_project_scoped,
    project_scope,
    task_scope,
)
from .errors import InputRequired, TacoTaskError
from .push import TacoPushNotificationSender
from .swarm import (
    SWARM_EXTENSION_URI,
    Approval,
    ApprovalRejected,
    JobLimitError,
    NewDeadline,
    Peer,
    PendingApproval,
    TaskScope,
    _Child,
    _dump,
    _input_hash,
    _write,
    declare_swarm_extension,
    enter_scope,
    read_job_link,
    read_more_time,
    wait_again,
)
from .types import (
    SERVED_PROTOCOL_VERSIONS,
    X_CONSTRUCTION_EXTENSION_URI,
    AgentCapabilities,
    AgentCard,
    AgentSkill,
    Artifact,
    Message,
    Part,
    Role,
    Task,
    TaskArtifactUpdateEvent,
    TaskState,
    TaskStatus,
    TaskStatusUpdateEvent,
    apply_construction_extension_declaration,
    construction_extension_params,
)
from .work_store import OpenWork, WorkStore

logger = logging.getLogger("taco.server")

TaskHandler = Callable[[Task, dict], Coroutine[Any, Any, Artifact]]
StreamingTaskHandler = Callable[[Task, dict], AsyncIterator[Part]]

# JSON-RPC method names (v0.3 compat and v1) that open an SSE stream. The
# a2a-sdk dispatcher records the method on ``ServerCallContext.state``.
_STREAMING_METHODS = frozenset({"message/stream", "SendStreamingMessage"})


def _failure_text(task_type: str, exc: Exception) -> str:
    """The status message a caller sees when a handler raises ``exc``.

    Only :class:`TacoTaskError` messages are passed through. Anything else is
    logged with an error id and reported generically, so exception text
    (connection strings, paths, upstream API errors) never leaves the server.
    """
    if isinstance(exc, TacoTaskError):
        logger.info("Task handler for %s failed: %s", task_type, exc)
        return str(exc)
    error_id = uuid.uuid4().hex[:12]
    logger.error("Task handler for %s failed (error id %s)", task_type, error_id, exc_info=exc)
    return f"Task handler failed for type '{task_type}' (error id {error_id})"


class _WireIntegerMiddleware:
    """Send whole numbers in JSON-RPC responses as JSON integers.

    A2A v1 carries ``DataPart`` payloads as protobuf ``Struct`` values, whose
    numbers are doubles, so the a2a-sdk serialises ``{"count": 120}`` as
    ``{"count": 120.0}``. JSON has a single number type, but many clients
    (and anything reading the payload as a typed record) treat ``120.0`` as a
    float. This rewrites JSON responses and SSE ``data:`` lines on the
    JSON-RPC endpoint with :func:`taco.restore_integers`.
    """

    def __init__(self, app: Any, rpc_path: str = "/") -> None:
        self.app = app
        self.rpc_path = rpc_path

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] != self.rpc_path:
            await self.app(scope, receive, send)
            return

        mode = "passthrough"
        held_start: dict[str, Any] | None = None
        body_parts: list[bytes] = []
        line_buffer = b""

        async def rewriting_send(message: Any) -> None:
            nonlocal mode, held_start, line_buffer
            if message["type"] == "http.response.start":
                content_type = b""
                for key, value in message.get("headers", []):
                    if key.lower() == b"content-type":
                        content_type = value.lower()
                if content_type.startswith(b"application/json"):
                    mode, held_start = "json", message  # sent once the body is rewritten
                    return
                if content_type.startswith(b"text/event-stream"):
                    mode = "sse"
                await send(message)
            elif message["type"] == "http.response.body" and mode == "json":
                body_parts.append(message.get("body", b""))
                if message.get("more_body", False):
                    return
                body = _restore_json_integers(b"".join(body_parts))
                assert held_start is not None
                headers = [
                    (k, v)
                    for k, v in held_start.get("headers", [])
                    if k.lower() != b"content-length"
                ]
                headers.append((b"content-length", str(len(body)).encode()))
                await send({**held_start, "headers": headers})
                await send({"type": "http.response.body", "body": body})
            elif message["type"] == "http.response.body" and mode == "sse":
                lines = (line_buffer + message.get("body", b"")).split(b"\n")
                line_buffer = lines.pop()  # keep a partial line for the next chunk
                out = [_restore_sse_line(line) for line in lines]
                chunk = b"".join(line + b"\n" for line in out)
                if not message.get("more_body", False) and line_buffer:
                    chunk += _restore_sse_line(line_buffer)
                    line_buffer = b""
                await send({**message, "body": chunk})
            else:
                await send(message)

        await self.app(scope, receive, rewriting_send)


class _HandledMissingUrlFilter(logging.Filter):
    """Drop a2a-sdk's card warning when the card's only gap is its ``url``.

    A2AServer serves a card without ``url`` with the address each request
    reached, so that gap is handled. Any other missing field still warns.
    """

    _ONLY_URL = re.compile(r"missing or empty: supported_interfaces\[0\]\.url\. ")

    def filter(self, record: logging.LogRecord) -> bool:
        return not self._ONLY_URL.search(record.getMessage())


def _restore_json_integers(raw: bytes) -> bytes:
    try:
        data = json.loads(raw)
    except ValueError:
        return raw
    return json.dumps(restore_integers(data), separators=(",", ":"), ensure_ascii=False).encode()


def _restore_sse_line(line: bytes) -> bytes:
    if not line.startswith(b"data:"):
        return line
    payload = line[len(b"data:") :]
    ending = b"\r" if payload.endswith(b"\r") else b""
    restored = _restore_json_integers(payload.strip())
    return b"data: " + restored + ending


def _is_streaming_request(context: Any) -> bool:
    """Return True when the request that started this execution is a stream."""
    call_context = getattr(context, "call_context", None)
    state = getattr(call_context, "state", None) or {}
    return state.get("method") in _STREAMING_METHODS


# ---------------------------------------------------------------------------
# Pydantic ↔ protobuf bridge for the executor
#
# v1 of the A2A SDK passes protobuf objects through the executor boundary
# (``RequestContext.message`` / ``.current_task``, ``EventQueue`` events).
# We keep the user-facing handler API on Pydantic v0_3 types so existing
# TACO handlers do not have to change. These helpers convert at the edges.
# ---------------------------------------------------------------------------


def _pb_message_to_compat(pb_msg) -> Message | None:
    return conversions.to_compat_message(pb_msg) if pb_msg is not None else None


def _pb_task_to_compat(pb_task) -> Task | None:
    return conversions.to_compat_task(pb_task) if pb_task is not None else None


def _now() -> str:
    """The time as A2A writes it: UTC, in milliseconds, with a ``Z``."""
    now = datetime.now(timezone.utc)
    return now.isoformat(timespec="milliseconds").replace("+00:00", "Z")


async def _enqueue(event_queue: EventQueue, event: object) -> None:
    """Convert a Pydantic v0.3 event to protobuf and enqueue.

    Every status says when it was reached.
    """
    if isinstance(event, (Task, TaskStatusUpdateEvent)) and event.status.timestamp is None:
        event.status.timestamp = _now()
    if isinstance(event, TaskStatusUpdateEvent):
        await event_queue.enqueue_event(conversions.to_core_task_status_update_event(event))
    elif isinstance(event, TaskArtifactUpdateEvent):
        await event_queue.enqueue_event(conversions.to_core_task_artifact_update_event(event))
    elif isinstance(event, Message):
        await event_queue.enqueue_event(conversions.to_core_message(event))
    elif isinstance(event, Task):
        await event_queue.enqueue_event(conversions.to_core_task(event))
    else:
        # Already a protobuf event; let the queue validate it.
        await event_queue.enqueue_event(event)  # type: ignore[arg-type]


_CARD_MAX_AGE = 60  # seconds
_SETTLE_SECONDS = 10  # for a2a-sdk to save what a handler reported last
_MAX_BACKLOG = 1024  # unread events, as in a2a-sdk's own queues
_OPEN_TASK = "taco_open_task"  # call-context key
_RUN_ENDED = object()
_TOO_SLOW = object()
_FINAL_STATES = {
    pb.TASK_STATE_COMPLETED,
    pb.TASK_STATE_CANCELED,
    pb.TASK_STATE_FAILED,
    pb.TASK_STATE_REJECTED,
}

_MAX_CRASHES = 5  # then the task itself may be what brings the process down
_PAUSE_SECONDS = 6  # for everything to stop and be saved when the server stops
_STOP_SECONDS = 3  # of those, for the handlers
_KEPT_OWNER = "taco.kept-owner"

_STILL_RUNNING = "This task is still being worked on. Wait for it, or cancel it first."


def _refuse_unsupported_input(message: Any, card: Any) -> None:
    """Refuse a part whose media type the agent's card does not list.

    A2A requires this (section 3.1.1). A skill's ``inputModes`` add to the
    card's defaults. A request does not name the skill, so a type that any
    skill takes is let through. A part that does not state its type is too,
    and so is everything when the card lists no types at all. ``image/*`` and
    the short form ``image`` stand for every image type.
    """

    def essence(media_type: str) -> str:
        return media_type.split(";", 1)[0].strip().lower()

    modes = list(card.default_input_modes)
    for skill in card.skills:
        modes.extend(skill.input_modes)
    listed = {essence(mode) for mode in modes if mode.strip()}
    if not listed or "*/*" in listed or "*" in listed:
        return
    for part in message.parts:
        if not part.media_type:
            continue
        stated = essence(part.media_type)
        family = stated.split("/", 1)[0]
        if not listed & {stated, family, f"{family}/*"}:
            raise ContentTypeNotSupportedError(
                f"This agent does not read {stated}. It reads: {', '.join(sorted(listed))}"
            )


def _more_time(params: Any) -> datetime | None:
    """The new deadline a message gives to a running task, if that is what it is for."""
    try:
        return read_more_time(MessageToDict(params.metadata))
    except ValueError:
        raise InvalidParamsError(
            "moreTime needs a deadline: a date and time with a time zone"
        ) from None


class _JustStopped(Exception):
    """The handler returned while its task was about to be canceled."""


class _RequestHandler(LegacyRequestHandler):
    """Refuses messages the agent cannot take, and gives each task one run at a time.

    A message with a file of a type the card does not list is refused, unless
    ``check_input_types`` is off. So is a message to a task whose handler is
    still running: a2a-sdk would start the handler a second time for the same
    task. The first run could then no longer be canceled, and an answer in it
    that waits for a person could no longer be approved.

    A task that asked a question runs again when the answer comes. What the
    last run reported may still be on its way to the task store then, so the
    answer (or a cancel) waits until a2a-sdk is done with that run.
    """

    check_input_types = True
    require_task_scope = True

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # Calls and background work of a2a-sdk that still concern a task.
        self._open: Counter[str] = Counter()
        self.stopping = asyncio.Event()
        self._pushes: set[asyncio.Task[None]] = set()

    @staticmethod
    def project_scoped() -> bool:
        """Whether tokens must cover the project; set by :class:`A2AServer`."""
        return False

    # -- What a2a-sdk is still doing for a task ------------------------

    async def _setup_message_execution(self, params: Any, context: Any) -> Any:
        setup = await super()._setup_message_execution(params, context)
        task_id = context.state[_OPEN_TASK] = setup[1]
        self._open[task_id] += 1
        return setup

    def _track_background_task(self, task: asyncio.Task[Any]) -> None:
        super()._track_background_task(task)
        task_id = task.get_name().partition(":")[2]  # as in cleanup_producer:<id>
        if task_id:
            self._open[task_id] += 1
            task.add_done_callback(lambda _: self._close(task_id))

    def _close(self, task_id: str) -> None:
        self._open[task_id] -= 1
        if self._open[task_id] <= 0:
            del self._open[task_id]

    def _end_call(self, params: Any, context: Any) -> None:
        task_id = context.state.pop(_OPEN_TASK, None)
        if task_id is not None:
            self._close(task_id)
        elif params.message.task_id:  # refused before the handler could start
            self._executor.starting.discard(params.message.task_id)

    @property
    def _executor(self) -> _TacoAgentExecutor:
        return cast(_TacoAgentExecutor, self.agent_executor)

    def _settling(self, task_id: str, *, stopped: bool = False) -> bool:
        """Whether something is about to happen to a task whose handler returned.

        ``stopped`` says that its handler was told to stop, and may not have yet.
        """
        executor = self._executor
        return (stopped or not executor.is_working(task_id)) and (
            executor.is_running(task_id) or task_id in executor.starting or self._open[task_id] > 0
        )

    async def _settled(self, task_id: str, *, seconds: float, stopped: bool = False) -> bool:
        """Wait until a task is at rest or working again; ``False`` if it takes too long."""
        give_up = time.monotonic() + seconds
        while self._settling(task_id, stopped=stopped):
            if time.monotonic() > give_up:
                return False
            await asyncio.sleep(0.002)
        return True

    # -- Messages ------------------------------------------------------

    async def _accept(self, params: Any, context: Any) -> None:
        if self.check_input_types:
            _refuse_unsupported_input(params.message, self._agent_card)
        task_id = params.message.task_id
        # Asking the store first keeps "not yours" the same as "not found",
        # which a2a-sdk reports.
        if not task_id or await self.task_store.get(task_id, context) is None:
            return
        executor = self._executor
        if (
            task_id in executor.starting
            or not await self._settled(task_id, seconds=_SETTLE_SECONDS)
            or executor.is_running(task_id)
        ):
            raise UnsupportedOperationError(_STILL_RUNNING)
        executor.starting.add(task_id)  # from here on, this message has the task
        try:
            await self._continue_task(params, context)
        except BaseException:
            executor.starting.discard(task_id)
            raise

    async def _continue_task(self, params: Any, context: Any) -> None:
        """Give a message to an existing task that task's type and job.

        A2A clients that do not know TACO answer a question without naming
        either. The bearer check could not see what the task is then, so its
        scopes are checked here.
        """
        task = await self.task_store.get(params.message.task_id, context)
        if task is None:
            return
        task_type = dict(task.metadata).get("taskType")
        if not isinstance(task_type, str):
            return
        stated = dict(params.metadata).get("taskType")
        if stated and stated != task_type:
            raise InvalidParamsError(f"This task is of type {task_type}, not {stated}")
        self._check_scopes(task, task_type, context)
        params.metadata["taskType"] = task_type
        if SWARM_EXTENSION_URI in task.metadata and SWARM_EXTENSION_URI not in params.metadata:
            params.metadata.fields[SWARM_EXTENSION_URI].CopyFrom(
                task.metadata.fields[SWARM_EXTENSION_URI]
            )

    def _check_scopes(self, task: Any, task_type: str, context: Any) -> None:
        """Whether the caller's token covers a task that exists."""
        auth = auth_from_call_context(context)
        if auth is not None:
            needed = [task_scope(task_type)] if self.require_task_scope else []
            if self.project_scoped():
                needed += [project_scope(project) for project in _projects(task)]
            for scope in needed:
                if not auth.allows(scope):
                    raise InvalidRequestError(f"Forbidden: token lacks scope {scope}")

    async def _give_more_time(self, params: Any, deadline: datetime, context: Any) -> Any:
        """Move the deadline of a task that is being worked on. Starts nothing."""
        task_id = params.message.task_id
        task = await self.task_store.get(task_id, context) if task_id else None
        if task is None:
            raise TaskNotFoundError
        self._check_scopes(task, str(dict(task.metadata).get("taskType")), context)
        in_force = self._executor.give_more_time(task_id, deadline)
        await self._executor.keep(task_id)
        confirmed = pb.Task()
        confirmed.CopyFrom(task)
        more = _dump(NewDeadline(deadline=in_force))
        confirmed.metadata.update(_write(MessageToDict(task.metadata), moreTime=more))
        return confirmed

    async def on_message_send(self, params: Any, context: Any) -> Any:
        deadline = _more_time(params)
        if deadline is not None:
            return await self._give_more_time(params, deadline, context)
        await self._accept(params, context)
        try:
            return await super().on_message_send(params, context)
        finally:
            self._end_call(params, context)

    async def on_message_send_stream(self, params: Any, context: Any) -> Any:
        if _more_time(params) is not None:
            raise UnsupportedOperationError("Give more time with message/send, not as a stream")
        await self._accept(params, context)
        try:
            async with contextlib.aclosing(
                super().on_message_send_stream(params, context)
            ) as events:
                async for event in events:
                    yield event
        finally:
            self._end_call(params, context)

    # -- After a restart ------------------------------------------------

    async def take_up(self, work: OpenWork) -> None:
        """Go on with a task that was open when the process stopped."""
        log = self._executor.work
        assert log is not None
        context, task_id = _saved_call(work), work.task_id
        task = await self.task_store.get(task_id, context)
        if task is None and work.owner is None and work.crashes < _MAX_CRASHES:
            work.crashes += 1  # not for ever: it may never have been saved
            await log.save(work)
            logger.error(
                "Open task %s is not in the task store, so nobody works on it. The store has "
                "to find a task by the caller's name and tenant: other claims are not kept",
                task_id,
            )
            return
        if task is None or _at_rest(task):
            if task is None:
                logger.warning("Open task %s is not in the task store, so it is dropped", task_id)
            await log.end(work)
            return
        if not work.paused:
            work.crashes += 1
        work.paused = False
        await log.save(work)

        params = ParseDict(work.request, pb.SendMessageRequest())
        request = RequestContext(context, params, task_id, task.context_id, task)
        manager = TaskManager(self.task_store, context, task_id, task.context_id, None)
        queue = await self._queue_manager.create_or_tap(task_id)
        consumer = EventConsumer(queue)
        self._executor.taken_up[task_id] = work
        self._executor.starting.add(task_id)
        run = asyncio.create_task(self._run_event_stream(request, queue))
        run.add_done_callback(consumer.agent_task_callback)
        await self._register_producer(task_id, run)

        async def save_events() -> None:
            try:
                async for event in ResultAggregator(manager).consume_and_emit(consumer):
                    await self._send_push_notification_if_needed(task_id, event)
            finally:
                await self._cleanup_producer(run, task_id)

        self._track_background_task(asyncio.create_task(save_events(), name=f"take_up:{task_id}"))

    def forget_when_saved(self, work: OpenWork, context: Any) -> None:
        """Delete open work once the store has the result. Earlier would lose both."""

        async def forget() -> None:
            await self._settled(work.task_id, seconds=math.inf)
            task = await self.task_store.get(work.task_id, context)
            log = self._executor.work
            if log is not None and (task is None or _at_rest(task)):
                await log.end(work)

        # Not tracked by a2a-sdk: the task would not count as settled then.
        job = asyncio.ensure_future(forget())
        self._pushes.add(job)
        job.add_done_callback(self._pushes.discard)

    async def _send_push_notification_if_needed(self, task_id: str, event: Any) -> None:
        """Do not wait for the webhook that gets a question.

        It may answer before it returns, and the answer waits for this run.
        """
        send = super()._send_push_notification_if_needed(task_id, event)
        status = getattr(event, "status", None)
        asks = status is not None and status.state == pb.TASK_STATE_INPUT_REQUIRED
        if not asks and self._executor.work is None:
            await send
            return
        push = asyncio.ensure_future(send)
        self._pushes.add(push)
        push.add_done_callback(self._pushes.discard)
        if not asks:
            # The next event is saved after this. When the server stops, that
            # is more urgent than a slow webhook.
            stop = asyncio.ensure_future(self.stopping.wait())
            try:
                await asyncio.wait({push, stop}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                stop.cancel()

    async def all_saved(self, give_up: float) -> None:
        """Wait until everything the handlers reported is saved and sent."""
        while self._open or self._pushes:
            if time.monotonic() > give_up:
                logger.warning("The server stops before everything was saved or sent")
                return
            await asyncio.sleep(0.005)

    # -- Cancel and follow ---------------------------------------------

    async def on_cancel_task(self, params: Any, context: Any) -> Any:
        task_id = params.id
        executor = self._executor
        if await self.task_store.get(task_id, context) is None:
            return await super().on_cancel_task(params, context)  # not found
        while True:
            if not await self._settled(task_id, seconds=_SETTLE_SECONDS):
                raise UnsupportedOperationError(_STILL_RUNNING)
            waiting = not executor.is_running(task_id)
            if waiting:  # no answer may come in between
                executor.starting.add(task_id)
            try:
                canceled = await super().on_cancel_task(params, context)
            except _JustStopped:
                continue
            finally:
                if waiting:
                    executor.starting.discard(task_id)
            # What the stopped run reported last may be saved after the cancel.
            if not waiting and await self._settled(task_id, seconds=2, stopped=True):
                stored = await self.task_store.get(task_id, context)
                state = stored.status.state if stored is not None else canceled.status.state
                if state not in _FINAL_STATES:
                    await self.task_store.save(canceled, context)
                elif state != canceled.status.state:  # it was done just before
                    raise TaskNotCancelableError("The task ended before it could be canceled")
            return canceled

    async def on_subscribe_to_task(self, params: Any, context: Any) -> Any:
        """Follow a task to its end, also past a question.

        a2a-sdk's own stream ends when the handler returns.
        """
        task_id = params.id
        executor = self._executor
        # The first event is the task as stored, after a2a-sdk's own checks.
        async with contextlib.aclosing(super().on_subscribe_to_task(params, context)) as from_sdk:
            task = await anext(from_sdk)
        with executor.follow(task_id) as events:
            if not executor.is_working(task_id):
                events.put_nowait(_RUN_ENDED)  # it may have ended just now
            state = task.status.state
            yield task
            while True:
                event = await events.get()
                if event is _TOO_SLOW:
                    return
                if event is _RUN_ENDED:
                    # Catch up on what was not saved yet when following began.
                    await self._settled(task_id, seconds=math.inf)
                    event = await self.task_store.get(task_id, context)
                    if event is None:
                        return
                    # If it went on meanwhile, that is in the queue.
                    if not events.empty() or event.status.state == state:
                        continue
                yield event
                if not isinstance(event, pb.TaskArtifactUpdateEvent):
                    state = event.status.state
                    if state in _FINAL_STATES:
                        return


def _remember_owners(store: Any) -> Callable[[ServerCallContext], str] | None:
    """Let the store find a task again without the token its caller had.

    A store's ``owner_resolver`` may use claims in the token, and those are not
    kept. So the owner itself is, and :func:`_saved_call` brings it back.
    """
    for holder in (store, getattr(store, "_db", None)):
        for name in ("_owner_resolver", "owner_resolver"):
            resolve = getattr(holder, name, None)
            if callable(resolve):

                def owner(context: ServerCallContext, resolve: Any = resolve) -> str:
                    kept = context.state.get(_KEPT_OWNER)
                    return kept if kept is not None else resolve(context)

                setattr(holder, name, owner)
                return owner
    return None


def _at_rest(task: Any) -> bool:
    """Nobody has to do anything here: it ended, or the caller has a question to answer."""
    return task.status.state in _FINAL_STATES or task.status.state == pb.TASK_STATE_INPUT_REQUIRED


def _projects(task: Any) -> list[str]:
    """Every ``projectId`` the caller has named in this task."""
    history = cast(Task, _pb_task_to_compat(task)).history or []
    parts = [p for m in history if m.role == Role.user for p in m.parts]
    data = [extract_structured_data(part) for part in parts]
    named = [d.get("projectId") for d in data if isinstance(d, dict)]
    return [str(project) for project in named if project]


class _SavedUser(User):
    """The caller of a task that is taken up again."""

    def __init__(self, name: str) -> None:
        self._name = name

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def user_name(self) -> str:
        return self._name


class _OpenWorkLog:
    """What the :class:`~taco.WorkStore` holds, kept in step with the running tasks."""

    def __init__(self, store: WorkStore) -> None:
        self._store = store
        self._lock = asyncio.Lock()  # a store may not keep the order of its calls
        self.open: dict[str, OpenWork] = {}

    async def load(self) -> list[OpenWork]:
        """What nobody works on yet. New requests may have come in already."""
        found = [work for work in await self._store.load() if work.task_id not in self.open]
        self.open.update({work.task_id: work for work in found})
        return found

    async def save(self, work: OpenWork) -> None:
        """A task must not fail because this does. It is only less safe then."""
        async with self._lock:
            if self.open.get(work.task_id) is not work:
                return
            try:
                await self._store.save(work)
            except Exception:
                logger.exception("Task %s would not survive a restart: not saved", work.task_id)

    async def end(self, work: OpenWork) -> None:
        async with self._lock:
            if self.open.get(work.task_id) is not work:
                return
            del self.open[work.task_id]
            try:
                await self._store.delete(work.task_id)
            except Exception:  # its task is at rest, so the next start drops it
                logger.exception("Could not delete the open work of task %s", work.task_id)


class _FollowedQueue:
    """An event queue that also hands each event to the task's followers."""

    def __init__(self, queue: EventQueue, executor: _TacoAgentExecutor, task_id: str) -> None:
        self._queue = queue
        self._executor = executor
        self._task_id = task_id

    async def enqueue_event(self, event: Any) -> None:
        await self._queue.enqueue_event(event)
        self._executor.tell_followers(self._task_id, event)


class _TacoAgentExecutor(AgentExecutor):
    """Bridge between TACO task handlers and the A2A SDK AgentExecutor ABC."""

    def __init__(self) -> None:
        self._handlers: dict[str, TaskHandler] = {}
        self._streaming_handlers: dict[str, StreamingTaskHandler] = {}
        # Running handler jobs by task id, so cancel() can stop them.
        self._running: dict[str, asyncio.Future[None]] = {}
        # Tasks being canceled, and whether cancel() has finished with them.
        self._canceled: dict[str, asyncio.Event] = {}
        # Swarm state of the running tasks: job limits, child tasks, approvals.
        self._scopes: dict[str, TaskScope] = {}
        # Tasks whose handler just asked a question and is about to return.
        self._asked: set[str] = set()
        # Existing tasks that a message or a cancel is about to take on.
        self.starting: set[str] = set()
        self._followers: dict[str, set[asyncio.Queue[Any]]] = {}
        self.agent_name = "agent"
        self.share_cancel_report = False
        # Going on after a restart. Without a work store, none of it is used.
        self.work: _OpenWorkLog | None = None
        self.may_run_again: set[str] = set()
        self.taken_up: dict[str, OpenWork] = {}
        self.client_for: Callable[[str], Any] | None = None
        self.peers_known: Callable[[], Awaitable[None]] | None = None
        self.run_ended: Callable[[OpenWork, Any], None] | None = None
        self.owner_of: Callable[[ServerCallContext], str] | None = None

    def _resolve_task_type(self, metadata: dict[str, Any] | None) -> str:
        """Determine task_type from request metadata, or auto-select sole handler."""
        task_type = (metadata or {}).get("taskType")
        if task_type:
            return task_type
        all_handlers = set(self._handlers) | set(self._streaming_handlers)
        if len(all_handlers) == 1:
            task_type = next(iter(all_handlers))
            logger.info(
                "No taskType specified; using sole registered handler: %s",
                task_type,
            )
            return task_type
        available = sorted(all_handlers)
        raise ValueError(f"Missing metadata.taskType. Available: {available}")

    def _extract_input(self, message: Message) -> dict[str, Any]:
        """Extract structured data from the first DataPart in a message."""
        for part in message.parts:
            data = extract_structured_data(part)
            if data is not None:
                return data
        logger.warning("Message has no DataPart; handler receives empty input")
        return {}

    # ------------------------------------------------------------------
    # Event-emission helpers (reduce duplication)
    # ------------------------------------------------------------------

    @staticmethod
    async def _emit_failure(
        eq: EventQueue,
        task_id: str,
        ctx_id: str,
        text: str,
    ) -> None:
        await _enqueue(
            eq,
            TaskStatusUpdateEvent(
                task_id=task_id,
                context_id=ctx_id,
                status=TaskStatus(
                    state=TaskState.failed,
                    message=Message(
                        role=Role.agent,
                        parts=[make_text_part(text)],
                        message_id=str(uuid.uuid4()),
                    ),
                ),
                final=True,
            ),
        )

    async def _emit_stopped(
        self, eq: EventQueue, task_id: str, ctx_id: str, task_type: str, exc: Exception
    ) -> None:
        """Report a handler that raised: it has a question, or it failed."""
        if not isinstance(exc, InputRequired):
            await self._emit_failure(eq, task_id, ctx_id, _failure_text(task_type, exc))
            return
        logger.info("Task handler for %s needs input", task_type)
        link = self._scopes[task_id].link
        self._asked.add(task_id)
        try:
            parts = [make_text_part(exc.question)]
            if exc.data is not None:
                parts.append(make_data_part(exc.data))
            await _enqueue(
                eq,
                TaskStatusUpdateEvent(
                    task_id=task_id,
                    context_id=ctx_id,
                    status=TaskStatus(
                        state=TaskState.input_required,
                        message=Message(
                            role=Role.agent,
                            parts=parts,
                            message_id=str(uuid.uuid4()),
                            task_id=task_id,
                            context_id=ctx_id,
                        ),
                    ),
                    # The answer goes on with the same job and its limits.
                    metadata=_write(None, job=_dump(link)) if link else None,
                    final=True,
                ),
            )
        except Exception as bad:  # such as a date in the question's data
            self._asked.discard(task_id)
            await self._emit_failure(eq, task_id, ctx_id, _failure_text(task_type, bad))

    @staticmethod
    async def _emit_completed(
        eq: EventQueue,
        task_id: str,
        ctx_id: str,
    ) -> None:
        await _enqueue(
            eq,
            TaskStatusUpdateEvent(
                task_id=task_id,
                context_id=ctx_id,
                status=TaskStatus(state=TaskState.completed),
                final=True,
            ),
        )

    # ------------------------------------------------------------------

    def is_running(self, task_id: str) -> bool:
        """Whether a handler is working on this task right now."""
        return task_id in self._running

    def is_working(self, task_id: str) -> bool:
        """Whether the handler runs, and has not just returned or asked its question."""
        work = self._running.get(task_id)
        return work is not None and not work.done() and task_id not in self._asked

    def give_more_time(self, task_id: str, deadline: datetime) -> datetime:
        """Move a running task's deadline later. Returns the one that counts now."""
        scope = self._scopes.get(task_id)
        if scope is None or scope.canceling or not self.is_working(task_id):
            raise UnsupportedOperationError("Nobody is working on this task right now")
        if scope.link is None or scope.link.deadline is None:
            raise InvalidParamsError("This task has no deadline")
        scope.more_time(deadline)
        if scope.work is not None:
            scope.work.request["metadata"] = _write(
                scope.work.request.get("metadata"), job=_dump(scope.link)
            )
        return scope.link.deadline

    async def keep(self, task_id: str) -> None:
        scope = self._scopes.get(task_id)
        if scope is not None:
            await scope.keep()

    async def pause(self, give_up: float) -> None:
        """Stop every handler. The tasks stay open and go on after the restart."""
        scopes = dict(self._scopes)
        approved = [
            self._running[task_id]
            for task_id, scope in scopes.items()
            if scope.approved and task_id in self._running
        ]
        if approved:  # a person decided, and the answer is about to go out
            await asyncio.wait(approved, timeout=_STOP_SECONDS / 2)
        running = [job for job in self._running.values() if not job.done()]
        for scope in self._scopes.values():
            scope.paused = True
        for job in running:
            job.cancel()
        if running:
            _, stuck = await asyncio.wait(running, timeout=_STOP_SECONDS / 2)
            if stuck:
                logger.warning("%d handlers did not stop when asked to", len(stuck))
        if self.work is not None:
            for work in self.work.open.values():
                work.paused = True
            await asyncio.gather(*(self.work.save(w) for w in list(self.work.open.values())))
        # A request on its way has no task id yet. Without it, that agent
        # would be asked again.
        sending = {job for scope in scopes.values() for job in scope.sending}
        if sending:
            await asyncio.wait(sending, timeout=max(0.0, give_up - time.monotonic()))

    @contextlib.contextmanager
    def follow(self, task_id: str) -> Iterator[asyncio.Queue[Any]]:
        """Receive what happens to a task from now on."""
        events: asyncio.Queue[Any] = asyncio.Queue()
        followers = self._followers.setdefault(task_id, set())
        followers.add(events)
        try:
            yield events
        finally:
            followers.discard(events)
            if not followers and self._followers.get(task_id) is followers:
                del self._followers[task_id]

    def tell_followers(self, task_id: str, event: Any) -> None:
        followers = self._followers.get(task_id, set())
        for follower in list(followers):
            if follower.qsize() >= _MAX_BACKLOG:  # it does not read: let it go
                followers.discard(follower)
                follower.put_nowait(_TOO_SLOW)
            else:
                follower.put_nowait(event)

    def _followed(self, event_queue: EventQueue, task_id: str) -> EventQueue:
        return cast(EventQueue, _FollowedQueue(event_queue, self, task_id))

    async def execute(self, context, event_queue: EventQueue) -> None:
        """Run the handler for this task as a job :meth:`cancel` can stop."""
        task_id = context.task_id or str(uuid.uuid4())
        if self.is_running(task_id):  # two messages at the same moment
            raise UnsupportedOperationError(_STILL_RUNNING)
        event_queue = self._followed(event_queue, task_id)
        work = asyncio.ensure_future(self._run(context, event_queue, task_id))
        self._running[task_id] = work
        self.starting.discard(task_id)
        try:
            await work
        except asyncio.CancelledError:
            work.cancel()
            scope = self._scopes.get(task_id)
            if scope is not None and scope.paused:
                return  # says nothing: the task is still open
            reported = self._canceled.get(task_id)
            if reported is not None:
                # cancel() reports the task as canceled once its child tasks
                # have stopped. Returning earlier would close the event queue.
                # Right after that, a2a-sdk cancels this task as well. Letting
                # that through would leave the queue open, and a caller that
                # waits for the task would wait forever.
                while not reported.is_set():
                    with contextlib.suppress(asyncio.CancelledError):
                        await reported.wait()
                return
            raise
        finally:
            self._running.pop(task_id, None)
            self._asked.discard(task_id)
            self.taken_up.pop(task_id, None)
            scope = self._scopes.pop(task_id, None)
            paused = scope is not None and scope.paused
            if scope is not None and not scope.canceling and not paused:
                scope.abandon()  # a failed handler may leave some running
            if self.work is not None and self.run_ended is not None and not paused:
                kept = self.work.open.get(task_id)
                if kept is not None:
                    self.run_ended(kept, context.call_context)
            self._canceled.pop(task_id, None)
            self.tell_followers(task_id, _RUN_ENDED)

    async def _run(self, context, event_queue: EventQueue, task_id: str) -> None:
        """Dispatch to the registered TACO handler for this task type."""
        # Make the caller's identity available to handlers via
        # taco.current_auth(). This runs in its own task, so it never leaks.
        _set_current_auth(auth_from_call_context(getattr(context, "call_context", None)))
        metadata = context.metadata
        message = _pb_message_to_compat(context.message)
        context_id = context.context_id or str(uuid.uuid4())
        if context.current_task is not None:  # a2a-sdk 1.1 makes up a new one
            context_id = context.current_task.context_id or context_id

        try:
            task_type = self._resolve_task_type(metadata)
        except ValueError as exc:
            await self._emit_failure(event_queue, task_id, context_id, str(exc))
            return

        input_data = self._extract_input(message) if message else {}

        async def emit(state: TaskState, text: str) -> None:
            await _enqueue(
                event_queue,
                TaskStatusUpdateEvent(
                    task_id=task_id,
                    context_id=context_id,
                    status=TaskStatus(
                        state=state,
                        message=Message(
                            role=Role.agent,
                            parts=[make_text_part(text)],
                            message_id=str(uuid.uuid4()),
                        ),
                    ),
                    final=False,
                ),
            )

        try:
            link = read_job_link(metadata)
            if link is not None and link.depth > link.max_depth:
                raise JobLimitError(f"This job may be passed on {link.max_depth} times")
        except TacoTaskError as exc:
            await self._emit_failure(event_queue, task_id, context_id, str(exc))
            return
        scope = TaskScope(
            agent=self.agent_name,
            task_id=task_id,
            link=link,
            input_hash=_input_hash(input_data) if link else None,
            emit=emit,
            share_cancel_report=self.share_cancel_report,
        )
        self._scopes[task_id] = scope
        enter_scope(scope)

        # A ``message/stream`` request uses the streaming handler when there is
        # one; ``message/send`` prefers the regular handler and falls back to
        # collecting a streaming handler's parts into one artifact.
        has_streaming = task_type in self._streaming_handlers
        handler: TaskHandler | None = self._handlers.get(task_type)
        is_stream_request = _is_streaming_request(context)
        use_streaming = has_streaming and (is_stream_request or handler is None)
        scope.streaming = use_streaming

        task = _pb_task_to_compat(context.current_task)
        taken_up = self.taken_up.pop(task_id, None)
        if self.work is not None:
            scope.save_work = self.work.save
            scope.work = taken_up or _open_work(
                context, task_id, task_type, use_streaming, self.owner_of
            )
            self.work.open[task_id] = scope.work
        if taken_up is not None and task is not None:
            self._take_children(scope, taken_up)
            new = {a.artifact_id for a in task.artifacts or []} - set(taken_up.artifacts)
            if new and not taken_up.streaming:  # only this was not saved yet
                await self._emit_completed(event_queue, task_id, context_id)
                return
            reason = self._why_not_again(taken_up, task, scope)
            if reason is not None:
                await self._emit_failure(event_queue, task_id, context_id, reason)
                return
            again, use_streaming = handler, False
            waiting = taken_up.waiting is not None

            async def go_on(task: Task, input_data: dict) -> Artifact:
                if waiting:
                    return await wait_again(scope)
                assert again is not None
                if self.peers_known is not None:
                    await self.peers_known()
                return await again(task, input_data)

            handler = go_on
        else:
            waiting = False
            await scope.keep()

        # Report the task as working before the handler runs. Without an
        # early event, return_immediately callers and streaming clients saw
        # nothing until the handler had finished.
        if task is None:
            task = Task(
                id=task_id,
                context_id=context_id,
                status=TaskStatus(state=TaskState.working),
                history=[message] if message else None,
                metadata={"taskType": task_type},
            )
            await _enqueue(event_queue, task)
        elif waiting:
            if task.status.state != TaskState.auth_required:  # that was not saved yet
                await emit(TaskState.auth_required, "Waiting for a person to approve this answer")
        else:
            await _enqueue(
                event_queue,
                TaskStatusUpdateEvent(
                    task_id=task_id,
                    context_id=context_id,
                    status=TaskStatus(state=TaskState.working),
                    final=False,
                ),
            )

        if handler is not None and not use_streaming:
            try:
                artifact = scope.finish(await handler(task, input_data))
                await _enqueue(
                    event_queue,
                    TaskArtifactUpdateEvent(
                        task_id=task_id,
                        context_id=context_id,
                        artifact=artifact,
                        append=False,
                    ),
                )
                await self._emit_completed(event_queue, task_id, context_id)
            except Exception as exc:
                await self._emit_stopped(event_queue, task_id, context_id, task_type, exc)
        elif use_streaming:
            try:
                collected_parts: list[Part] = []
                stream = self._streaming_handlers[task_type]
                # All chunks share one artifact id. The A2A spec only allows
                # ``append=True`` for an artifact that already exists, so the
                # first chunk creates the artifact and later chunks append to
                # it. a2a-sdk >= 1.1 rejects an append to an unknown id.
                stream_artifact_id = str(uuid.uuid4())
                async for part in stream(task, input_data):
                    is_first_chunk = not collected_parts
                    collected_parts.append(part)
                    if not is_stream_request:
                        # message/send only returns the finished task; chunk
                        # artifacts would duplicate the final result.
                        continue
                    await _enqueue(
                        event_queue,
                        TaskArtifactUpdateEvent(
                            task_id=task_id,
                            context_id=context_id,
                            artifact=make_artifact(
                                parts=[part],
                                name=f"{task_type}-stream-chunk",
                                artifact_id=stream_artifact_id,
                            ),
                            append=not is_first_chunk,
                        ),
                    )

                if collected_parts:
                    await _enqueue(
                        event_queue,
                        TaskArtifactUpdateEvent(
                            task_id=task_id,
                            context_id=context_id,
                            artifact=scope.finish(
                                make_artifact(
                                    parts=collected_parts,
                                    name=f"{task_type}-stream-result",
                                )
                            ),
                            append=False,
                        ),
                    )
                await self._emit_completed(event_queue, task_id, context_id)
            except Exception as exc:
                await self._emit_stopped(event_queue, task_id, context_id, task_type, exc)
        else:
            await self._emit_failure(
                event_queue,
                task_id,
                context_id,
                f"No handler for task type: {task_type}",
            )

    def _why_not_again(self, work: OpenWork, task: Task, scope: TaskScope) -> str | None:
        """What to tell the caller when a task cannot go on, or ``None`` if it can."""
        if work.waiting is not None:
            return None
        sorry = "The agent restarted while it was working on this"
        deadline = scope.link.deadline if scope.link else None
        if deadline is not None and deadline <= datetime.now(timezone.utc):
            return f"{sorry}, and the deadline has passed"
        if work.crashes > _MAX_CRASHES:
            logger.error("Task %s is not run again after %d crashes", task.id, work.crashes)
            return f"{sorry}, several times. It gave up"
        if work.streaming or work.task_type not in self.may_run_again:
            if task.status.state == TaskState.auth_required:
                logger.warning(
                    "Task %s waited for a person and is lost. An answer keeps waiting "
                    "with request_approval(..., final=True)",
                    task.id,
                )
            return (
                f"{sorry} and does not know how far it got. "
                "Send the request again if you still need it"
            )
        return None

    def _take_children(self, scope: TaskScope, work: OpenWork) -> None:
        """The tasks this one started before: to use their answers, or to cancel them."""
        if self.client_for is None:
            return
        for asked in work.asked:
            card = AgentCard(
                name=asked.name,
                url=asked.url,
                description=asked.name,
                version="unknown",
                capabilities=AgentCapabilities(),
                default_input_modes=[],
                default_output_modes=[],
                skills=[],
            )
            scope.children.append(
                _Child(
                    peer=Peer(asked.url, card),
                    client=self.client_for(asked.url),
                    task_id=asked.task_id,
                    headers=None,
                    task_type=asked.task_type,
                    deadline=asked.deadline,
                    known=asked.deadline,
                    finished=asked.finished,
                    question=asked.question,
                )
            )

    async def cancel(self, context, event_queue: EventQueue) -> None:
        """Stop the task's handler and the tasks it started, and report it canceled.

        The canceled status carries what happened to each child task, under
        the ``x-swarm`` extension's metadata key.
        """
        task_id = context.task_id or str(uuid.uuid4())
        context_id = context.context_id or str(uuid.uuid4())
        event_queue = self._followed(event_queue, task_id)
        work = self._running.get(task_id)
        if task_id not in self.starting and not self.is_working(task_id):
            raise _JustStopped
        scope = self._scopes.get(task_id)
        reported = asyncio.Event()
        report_metadata = None
        if work is not None and not work.done():
            self._canceled[task_id] = reported
            if scope is not None:
                scope.canceling = True
            work.cancel()
        try:
            if scope is not None and (scope.children or scope.sending or scope.unconfirmed):
                report_metadata = scope.cancel_metadata(await scope.cancel_children())
            elif scope is not None and scope.link is not None:
                report_metadata = scope.cancel_metadata([])
            await _enqueue(
                event_queue,
                TaskStatusUpdateEvent(
                    task_id=task_id,
                    context_id=context_id,
                    status=TaskStatus(state=TaskState.canceled),
                    metadata=report_metadata,
                    final=True,
                ),
            )
        finally:
            reported.set()


def _open_work(
    context: Any,
    task_id: str,
    task_type: str,
    streaming: bool,
    owner_of: Callable[[ServerCallContext], str] | None,
) -> OpenWork:
    """What to keep of a request. Never its token, nor other claims in it."""
    call = context.call_context
    auth = auth_from_call_context(call)
    request = pb.SendMessageRequest(message=context.message)
    request.metadata.update(context.metadata)
    return OpenWork(
        task_id=task_id,
        task_type=task_type,
        request=MessageToDict(request),
        caller=call.user.user_name if call.user.is_authenticated else None,
        scopes=sorted(auth.scopes) if auth is not None else None,
        tenant=call.tenant,
        owner=owner_of(call) if owner_of is not None else None,
        artifacts=[a.artifact_id for a in context.current_task.artifacts]
        if context.current_task is not None
        else [],
        streaming=streaming,
    )


def _saved_call(work: OpenWork) -> ServerCallContext:
    """The call a task came in with, as far as it was kept."""
    call = ServerCallContext(tenant=work.tenant)
    if work.owner is not None:
        call.state[_KEPT_OWNER] = work.owner
    if work.caller is not None:
        call.user = _SavedUser(work.caller)
        if work.scopes is not None:
            auth = AuthContext(subject=work.caller, scopes=frozenset(work.scopes))
            call.state["auth"] = _starlette_auth_objects(auth)[0]
    return call


def _advertised_card(card: AgentCard, base_url: str) -> dict[str, Any]:
    """The agent card as served: v0.3 fields plus the A2A v1 ones (ADR-0010).

    v0.3 readers use ``url`` and the inline ``x-construction`` fields. v1
    readers use ``supportedInterfaces`` (both versions on the same JSON-RPC
    endpoint, since the server answers both) and the ``x-construction``
    extension's ``params``, which are generated from the inline fields so the
    two never disagree. ``protocolVersion`` and ``supportedInterfaces`` set on
    the card itself are kept.
    """
    card = apply_construction_extension_declaration(card.model_copy(deep=True))
    if card.x_construction is not None:  # a plain A2A card is served as it is
        declare_swarm_extension(card)
    data = card.model_dump(mode="json", by_alias=True, exclude_none=True)
    url = data.get("url") or base_url
    data["url"] = url
    data.setdefault("protocolVersion", "0.3.0")
    data.setdefault(
        "supportedInterfaces",
        [
            {"url": url, "protocolBinding": "JSONRPC", "protocolVersion": version}
            for version in SERVED_PROTOCOL_VERSIONS
        ],
    )
    params = construction_extension_params(card)
    if params is not None:
        for extension in data.get("capabilities", {}).get("extensions", []):
            if extension.get("uri") == X_CONSTRUCTION_EXTENSION_URI:
                extension["params"] = params
    return data


class A2AServer:
    """Reusable FastAPI application implementing the A2A protocol.

    Wraps the official A2A SDK v1 server primitives (``LegacyRequestHandler``
    plus ``create_jsonrpc_routes``) while exposing the v0.3 JSON-RPC wire
    format unchanged.
    """

    def __init__(
        self,
        agent_card: AgentCard | ConstructionAgentCard,
        *,
        task_store: TaskStore | None = None,
        work_store: WorkStore | None = None,
        push_config_store: PushNotificationConfigStore | None = None,
        cors_origins: list[str] | None = None,
        enable_admin: bool = False,
        admin_auth_token: str | None = None,
        enable_monitor: bool = False,
        monitor_auth_token: str | None = None,
        token_verifier: TokenVerifier | None = None,
        require_task_scope: bool = True,
        require_project_scope: bool | None = None,
        allow_private_push_urls: bool = False,
        share_cancel_report: bool = False,
        check_input_types: bool = True,
    ) -> None:
        """Create the server.

        A file whose media type the card does not list, in
        ``default_input_modes`` or a skill's ``input_modes``, is refused with
        A2A's ``ContentTypeNotSupportedError``. ``check_input_types=False``
        turns that off while you complete the card.

        Push notifications are delivered to the webhooks callers register
        (see :mod:`taco.push`). Webhook URLs that resolve to non-public
        addresses are refused unless ``allow_private_push_urls`` is set,
        which local development needs.

        ``token_verifier`` turns on bearer-token auth for the JSON-RPC
        endpoint (see :mod:`taco.auth`): requests without a valid token get
        HTTP 401 and, with ``require_task_scope``, a token lacking
        ``taco:task:<taskType>`` gets HTTP 403. With ``require_project_scope``
        (default: the card's ``x-construction.security.projectScoped``), a
        token must also cover the request data's ``projectId``
        (``taco:project:<id>:write``), or the request gets HTTP 403. Declare the scheme in the
        card's ``security_schemes`` / ``security`` so callers know to send it.

        When a task is canceled, the caller learns whether everything it had
        started stopped too (see :mod:`taco.swarm`). With
        ``share_cancel_report`` it also learns the name of each agent and
        what happened to it. Only set that on an agent whose callers are all
        from your own company.

        With a ``work_store``, open work survives a restart (see
        :meth:`resume`). It needs a ``task_store`` that does too.

        ``agent_card`` may be a :class:`ConstructionAgentCard`; it is
        converted with ``to_a2a()``.

        Raises:
            ValueError: ``enable_admin`` without a token, or a ``work_store``
                without a ``task_store``.
        """
        if work_store is not None and (
            task_store is None or isinstance(task_store, InMemoryTaskStore)
        ):
            raise ValueError(
                "work_store needs a task_store that survives a restart too, "
                "such as JsonFileTaskStore"
            )
        if isinstance(agent_card, ConstructionAgentCard):
            agent_card = agent_card.to_a2a()
        self.agent_card = agent_card
        # Set by enable_monitor(): this server's own monitor event log.
        self.monitor_event_bus: Any = None
        if not agent_card.url:
            logger.info(
                "Agent card %r has no url; the served card will use the address "
                "each request reached. Set url= to the agent's public address.",
                agent_card.name,
            )
        self._executor = _TacoAgentExecutor()
        self._executor.agent_name = agent_card.name
        self._executor.share_cancel_report = share_cancel_report
        self._start_time = time.monotonic()
        self._admin_auth_token = admin_auth_token

        # Build the protobuf AgentCard the v1 SDK requires, then construct
        # the request handler around our executor. When the card advertises
        # push_notifications, plug in an InMemoryPushNotificationConfigStore
        # by default so callers can register webhooks out of the box.
        self._a2a_card_pb = self._to_protobuf_card(agent_card)
        # Not ``or``: an empty store that defines ``__len__`` is falsy.
        self._task_store = task_store if task_store is not None else InMemoryTaskStore()
        if push_config_store is None and (
            agent_card.capabilities is not None and agent_card.capabilities.push_notifications
        ):
            push_config_store = InMemoryPushNotificationConfigStore()
        self._push_config_store = push_config_store
        # The a2a-sdk only delivers push notifications when given a sender.
        push_sender = (
            TacoPushNotificationSender(
                push_config_store, allow_private_urls=allow_private_push_urls
            )
            if push_config_store is not None
            else None
        )
        card_logger = logging.getLogger("a2a.utils.proto_utils")
        url_filter = _HandledMissingUrlFilter()
        card_logger.addFilter(url_filter)
        try:
            self._request_handler = _RequestHandler(
                agent_executor=self._executor,
                task_store=self._task_store,
                agent_card=self._a2a_card_pb,
                push_config_store=push_config_store,
                push_sender=push_sender,
            )
        finally:
            card_logger.removeFilter(url_filter)
        if work_store is not None:
            self._executor.work = _OpenWorkLog(work_store)
            self._executor.owner_of = _remember_owners(self._task_store)
            self._executor.run_ended = self._request_handler.forget_when_saved
        self._resumed = False
        self._resume_on_start = True
        self._request_handler.check_input_types = check_input_types
        self._request_handler.require_task_scope = require_task_scope
        self._request_handler.project_scoped = lambda: is_project_scoped(  # type: ignore[method-assign]
            self.agent_card, require_project_scope
        )

        # Build the FastAPI app and mount the v1 JSON-RPC routes (with v0.3
        # compat enabled so legacy method names like ``message/send`` still
        # dispatch on the same endpoint).
        self.app = FastAPI(title=agent_card.name)
        if work_store is not None:
            # Around the app's own, so that startup handlers added later still run.
            self._app_lifespan = self.app.router.lifespan_context
            self.app.router.lifespan_context = self._lifespan
        self.app.router.routes.extend(
            create_jsonrpc_routes(
                request_handler=self._request_handler,
                rpc_url="/",
                enable_v0_3_compat=True,
            )
        )

        # TACO serves its own card (with the x-construction extension) at
        # both the new v0.3+ path and the legacy path.
        self.app.get("/.well-known/agent-card.json")(self._serve_agent_card)
        self.app.get("/.well-known/agent.json")(self._serve_agent_card)
        self.app.get("/health")(self._health)

        if enable_admin:
            if not admin_auth_token:
                # The admin endpoints rewrite the public agent card. Binding
                # to localhost is no substitute for a token: behind a reverse
                # proxy on the same host every request looks local.
                raise ValueError(
                    "enable_admin=True requires admin_auth_token; the admin endpoints "
                    "change the agent card every caller sees"
                )
            self.app.post("/admin/skills")(self._add_skill)
            self.app.delete("/admin/skills/{skill_id}")(self._remove_skill)
            self.app.get("/admin/skills")(self._list_skills)

        # Middleware added later wraps earlier middleware: CORS outermost (so
        # 401/403 responses still carry CORS headers), then auth, then the
        # monitor's tracer (rejected requests never reach handlers), and
        # innermost the integer fix-up, so the monitor shows what callers get.
        self.app.add_middleware(_WireIntegerMiddleware)

        if enable_monitor:
            from .monitor import enable_monitor as _enable_monitor

            _enable_monitor(
                server=self,
                agent_name=agent_card.name,
                auth_token=monitor_auth_token,
            )

        if token_verifier is not None:
            self.app.add_middleware(
                BearerAuthMiddleware,
                server=self,
                verifier=token_verifier,
                require_task_scope=require_task_scope,
                require_project_scope=require_project_scope,
            )

        if cors_origins is not None:
            self.app.add_middleware(
                CORSMiddleware,
                allow_origins=cors_origins,
                allow_methods=["*"],
                allow_headers=["*"],
            )

    @staticmethod
    def _to_protobuf_card(card: AgentCard):
        """Convert TACO AgentCard to the v1 protobuf form via the v0_3 compat path."""
        from a2a.compat.v0_3.types import (
            AgentCapabilities as A2ACapabilities,
        )
        from a2a.compat.v0_3.types import (
            AgentCard as A2AAgentCard,
        )
        from a2a.compat.v0_3.types import (
            AgentSkill as A2AAgentSkill,
        )

        skills = []
        for s in card.skills:
            skills.append(
                A2AAgentSkill(
                    id=s.id,
                    name=s.name,
                    description=s.description,
                    tags=s.tags or [],
                    input_modes=s.input_modes,
                    output_modes=s.output_modes,
                )
            )

        compat_card = A2AAgentCard(
            name=card.name,
            description=card.description,
            url=card.url,
            version=card.version,
            default_input_modes=card.default_input_modes,
            default_output_modes=card.default_output_modes,
            capabilities=A2ACapabilities(
                streaming=card.capabilities.streaming if card.capabilities else False,
                push_notifications=(
                    card.capabilities.push_notifications
                    if card.capabilities and card.capabilities.push_notifications is not None
                    else False
                ),
            ),
            skills=skills,
        )
        return conversions.to_core_agent_card(compat_card)

    def register_handler(
        self, task_type: str, handler: TaskHandler, *, run_again: bool = False
    ) -> None:
        """Register an async handler for a TACO task type.

        Handler signature: async def handler(task: Task, input_data: dict) -> Artifact

        ``run_again`` says that running it twice for one request does no harm.
        With a ``work_store``, a task it was working on when the server
        stopped then starts over instead of failing. See :meth:`resume`.
        """
        self._executor._handlers[task_type] = handler
        (self._executor.may_run_again.add if run_again else self._executor.may_run_again.discard)(
            task_type
        )

    def register_streaming_handler(
        self,
        task_type: str,
        handler: StreamingTaskHandler,
    ) -> None:
        """Register an async streaming handler for a TACO task type.

        Handler signature: async def handler(task: Task, input_data: dict) -> AsyncIterator[Part]

        Marks the agent card as streaming-capable. ``message/stream`` requests
        for ``task_type`` use this handler even when a regular handler is also
        registered; ``message/send`` requests prefer the regular handler.
        """
        self._executor._streaming_handlers[task_type] = handler
        if self.agent_card.capabilities is None:
            self.agent_card.capabilities = AgentCapabilities(streaming=True)
        else:
            self.agent_card.capabilities.streaming = True
        # The a2a-sdk request handler checks the protobuf card's capabilities
        # before accepting ``message/stream``, so it must be rebuilt too.
        self._sync_a2a_card()

    # ------------------------------------------------------------------
    # Restarts
    # ------------------------------------------------------------------

    @contextlib.asynccontextmanager
    async def _lifespan(self, app: Any) -> AsyncIterator[Any]:
        async with self._app_lifespan(app) as state:
            if self._resume_on_start:
                await self.resume()
            try:
                yield state
            finally:
                await self.pause()

    async def resume(self) -> None:
        """Go on with the work that was open when the server last stopped.

        Needs a ``work_store``. The app does this when it starts. Call it
        yourself, after registering the handlers, if you mount the app inside
        another one, which does not start it.

        - An answer that waits for a person (``request_approval(...,
          final=True)``) keeps waiting under the same approval id.
        - A handler registered with ``run_again=True`` starts over with the
          same request. When it asks other agents the same questions again,
          it gets the answers they already gave or are still working on.
        - Any other task fails, and its caller is told that the agent
          restarted. The agents it had asked are told to stop.

        :func:`taco.current_auth` then has the caller's name and scopes, but
        not the other claims of the token: those are not kept.
        """
        log = self._executor.work
        if log is None or self._resumed:
            return
        self._resumed = True
        self._request_handler.stopping.clear()
        try:
            found = await log.load()
        except BaseException:
            self._resumed = False  # so that it can be tried again
            raise
        for work in found:
            try:
                await self._request_handler.take_up(work)
            except Exception:
                logger.exception("Could not go on with task %s", work.task_id)
        if found:
            logger.info("Went on with %d open tasks", len(log.open))

    async def pause(self) -> None:
        """Stop the running handlers and leave their tasks open for :meth:`resume`.

        The app does this when it shuts down. Without a ``work_store`` it
        does nothing.
        """
        log = self._executor.work
        if log is None:
            return
        give_up = time.monotonic() + _PAUSE_SECONDS
        self._request_handler.stopping.set()
        await self._executor.pause(give_up)
        await self._request_handler.all_saved(give_up)
        log.open.clear()
        self._resumed = False

    # ------------------------------------------------------------------
    # Approvals (see taco.swarm.request_approval)
    # ------------------------------------------------------------------

    def pending_approvals(self) -> list[PendingApproval]:
        """Answers waiting for a person at this company."""
        waiting = [s.pending for s in list(self._executor._scopes.values())]
        return [p for p in waiting if p is not None and not p.decided]

    def approve(self, approval_id: str, *, person: str) -> Approval:
        """Let a waiting answer go out as binding.

        Call this from your own tool, after *you* have checked who the person
        is. ``approval_id`` is that of the :class:`~taco.PendingApproval` they
        were shown. Every request has a new one, so an old decision never
        applies to a later request.

        Raises:
            KeyError: That request is not waiting (any more), or somebody
                else decided it first.
            ValueError: No name.
        """
        pending = self._waiting_for(approval_id)
        if not person.strip():
            raise ValueError("an approval needs the name of a person")
        approval = Approval(
            person=person,
            content_hash=pending.content_hash,
            approved_at=datetime.now(timezone.utc),
        )
        pending._decide(approval)
        return approval

    def reject(self, approval_id: str, *, person: str, reason: str = "") -> None:
        """Say no. The task fails and the caller sees that it was rejected.

        ``person`` and ``reason`` go to this server's log, not to the caller.
        """
        pending = self._waiting_for(approval_id)
        pending._decide(ApprovalRejected("The answer was not approved"))
        logger.info("%s rejected the answer of task %s: %s", person, pending.task_id, reason)

    def _waiting_for(self, approval_id: str) -> PendingApproval:
        for pending in self.pending_approvals():
            if pending.approval_id == approval_id:
                return pending
        raise KeyError(f"no answer is waiting for approval {approval_id}")

    # ------------------------------------------------------------------
    # Health endpoint
    # ------------------------------------------------------------------

    async def _health(self) -> JSONResponse:
        from . import __version__

        handlers = sorted(set(self._executor._handlers) | set(self._executor._streaming_handlers))
        return JSONResponse(
            {
                "status": "ok",
                "agent": self.agent_card.name,
                "version": __version__,
                "uptime_seconds": round(time.monotonic() - self._start_time, 2),
                "handlers": handlers,
            }
        )

    # ------------------------------------------------------------------
    # Agent card endpoint (serves TACO card with x-construction)
    # ------------------------------------------------------------------

    async def _serve_agent_card(self, request: Request) -> Response:
        # A2A clients connect to the card's url; an empty one makes the agent
        # unreachable through standard clients. Fall back to the address this
        # request reached.
        response = JSONResponse(
            _advertised_card(self.agent_card, str(request.base_url).rstrip("/"))
        )
        # Readers may keep the card for a minute, then ask whether it changed
        # (A2A section 8.6.1).
        etag = f'"{hashlib.sha256(response.body).hexdigest()[:32]}"'
        caching = {"Cache-Control": f"public, max-age={_CARD_MAX_AGE}", "ETag": etag}
        known = request.headers.get("if-none-match", "")
        if known.strip() == "*" or etag in {
            tag.strip().removeprefix("W/") for tag in known.split(",")
        }:
            return Response(status_code=304, headers=caching)
        response.headers.update(caching)
        return response

    # ------------------------------------------------------------------
    # A2A SDK card sync
    # ------------------------------------------------------------------

    def _sync_a2a_card(self) -> None:
        """Re-sync the protobuf AgentCard after TACO agent_card mutations."""
        self._a2a_card_pb = self._to_protobuf_card(self.agent_card)
        # LegacyRequestHandler keeps the card on a private attribute; refresh
        # it so dynamic skill registration shows up in subsequent dispatches.
        self._request_handler._agent_card = self._a2a_card_pb  # type: ignore[attr-defined]

    # ------------------------------------------------------------------
    # Admin auth helper
    # ------------------------------------------------------------------

    def _check_admin_auth(self, request: Request) -> JSONResponse | None:
        """Return a 401 JSONResponse unless the request carries the admin token."""
        if not self._admin_auth_token:  # fail closed; __init__ requires a token
            return JSONResponse({"error": "Unauthorized"}, status_code=401)
        auth_header = request.headers.get("authorization", "")
        expected = f"Bearer {self._admin_auth_token}"
        if hmac.compare_digest(auth_header, expected):
            return None
        return JSONResponse({"error": "Unauthorized"}, status_code=401)

    # ------------------------------------------------------------------
    # Dynamic skill admin (opt-in, not part of A2A spec)
    # ------------------------------------------------------------------

    async def _add_skill(self, request: Request) -> JSONResponse:
        auth_err = self._check_admin_auth(request)
        if auth_err:
            return auth_err
        try:
            data = await request.json()
            skill = AgentSkill.model_validate(data)
        except Exception as exc:
            return JSONResponse(
                {"error": f"Invalid skill data: {exc}"},
                status_code=400,
            )
        self.agent_card.skills.append(skill)
        self._sync_a2a_card()
        return JSONResponse({"status": "ok", "skillId": skill.id})

    async def _remove_skill(self, request: Request, skill_id: str) -> JSONResponse:
        auth_err = self._check_admin_auth(request)
        if auth_err:
            return auth_err
        original_count = len(self.agent_card.skills)
        self.agent_card.skills = [s for s in self.agent_card.skills if s.id != skill_id]
        if len(self.agent_card.skills) == original_count:
            return JSONResponse(
                {"status": "not_found", "skillId": skill_id},
                status_code=404,
            )
        self._sync_a2a_card()
        return JSONResponse({"status": "ok", "skillId": skill_id})

    async def _list_skills(self, request: Request) -> JSONResponse:
        auth_err = self._check_admin_auth(request)
        if auth_err:
            return auth_err
        skills = [s.model_dump(by_alias=True, exclude_none=True) for s in self.agent_card.skills]
        return JSONResponse(skills)
