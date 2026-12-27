"""What an agent on the open internet needs around it, and TACO leaves to you.

``ShortMemory`` forgets tasks after a while and lists them to nobody.
``Guard`` limits how much, how often and how long anybody may ask.

The limits are per process: run one instance, or put a shared limiter in front.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import time
from collections import Counter, OrderedDict
from collections.abc import Callable
from typing import Any

from a2a.types.a2a_pb2 import ListTasksRequest, ListTasksResponse
from a2a.types.a2a_pb2 import Task as WireTask
from a2a.utils.errors import UnsupportedOperationError
from taco import TaskStore

PUBLIC = {
    "/": {"GET", "POST"},
    "/health": {"GET"},
    "/example-bom.json": {"GET"},
    "/.well-known/agent-card.json": {"GET"},
    "/.well-known/agent.json": {"GET"},
}


class ShortMemory(TaskStore):
    """Keeps tasks in memory for a short time.

    Without accounts every caller is the same caller to A2A, so listing tasks
    would show each visitor what the others sent. Here a task is only found by
    its id, which is random and known to whoever sent it.
    """

    def __init__(
        self,
        *,
        seconds: float = 15 * 60,
        max_tasks: int = 5_000,
        max_bytes: int = 64_000_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._seconds = seconds
        self._max_tasks = max_tasks
        self._max_bytes = max_bytes
        self._clock = clock
        self._tasks: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
        self._bytes = 0

    def _drop(self, task_id: str) -> None:
        _, packed = self._tasks.pop(task_id)
        self._bytes -= len(packed)

    def _tidy(self) -> None:
        """Forget what is too old, then the oldest until the rest fits."""
        now = self._clock()
        while self._tasks:
            oldest = next(iter(self._tasks))
            if not (
                now - self._tasks[oldest][0] > self._seconds
                or len(self._tasks) > self._max_tasks
                or self._bytes > self._max_bytes
            ):
                return
            self._drop(oldest)

    async def save(self, task: WireTask, context: Any = None) -> None:  # type: ignore[override]
        # Kept packed: unpacked, a task of many small values takes far more
        # memory than its size says, and max_bytes would not hold.
        packed = task.SerializeToString()
        if task.id in self._tasks:
            self._drop(task.id)
        self._tasks[task.id] = (self._clock(), packed)
        self._bytes += len(packed)
        self._tidy()

    async def get(self, task_id: str, context: Any = None) -> WireTask | None:
        self._tidy()
        if task_id not in self._tasks:
            return None
        return WireTask.FromString(self._tasks[task_id][1])

    async def delete(self, task_id: str, context: Any = None) -> None:
        if task_id in self._tasks:
            self._drop(task_id)

    async def list(
        self, params: ListTasksRequest | None = None, context: Any = None
    ) -> ListTasksResponse:
        raise UnsupportedOperationError(
            "This agent has no accounts, so it lists tasks to nobody. Ask for one by its id."
        )


class _TooLate(Exception):
    pass


class Guard:
    """Middleware that turns away what a public agent should not take on.

    ``address_header`` names the header in which *your* proxy puts the caller's
    address. Leave it empty when there is no proxy: a caller could otherwise
    write any address there and never reach a limit.
    """

    def __init__(
        self,
        app: Any,
        *,
        address_header: str = "",
        max_body: int = 32_000,
        max_values: int = 2_000,
        per_minute: int = 90,
        per_minute_all: int = 600,
        at_once: int = 10,
        at_once_all: int = 200,
        body_seconds: float = 10.0,
        call_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.app = app
        self._header = address_header.lower().encode()
        self._max_body = max_body
        self._max_values = max_values
        self._per_minute = per_minute
        self._per_minute_all = per_minute_all
        self._at_once = at_once
        self._at_once_all = at_once_all
        self._body_seconds = body_seconds
        self._call_seconds = call_seconds
        self._clock = clock
        self._minute = -1
        self._asked: Counter[str] = Counter()
        self._all_asked = 0
        self._open: Counter[str] = Counter()
        self._late: set[asyncio.Future[None]] = set()

    def _caller(self, scope: Any) -> str:
        address = (scope.get("client") or ("unknown",))[0]
        if self._header:
            address = next(
                (v.decode("latin-1") for k, v in scope["headers"] if k == self._header), "unknown"
            )
        try:
            ip = ipaddress.ip_address(address.strip())
        except ValueError:
            return "unknown"  # they share one limit
        if ip.version == 6:  # one customer usually gets a whole /64
            return str(ipaddress.ip_network((ip, 64), strict=False))
        return str(ip)

    def _refusal(self, scope: Any, caller: str) -> tuple[int, str] | None:
        methods = PUBLIC.get(scope["path"])
        if methods is None:
            return 404, "Not found"
        if scope["method"] not in methods:
            return 405, "Method not allowed"
        minute = int(self._clock() // 60)
        if minute != self._minute:
            self._minute = minute
            self._asked.clear()
            self._all_asked = 0
        if self._asked[caller] >= self._per_minute:
            return 429, f"Up to {self._per_minute} requests a minute, please"
        if self._all_asked >= self._per_minute_all or self._open.total() >= self._at_once_all:
            return 503, "This practice agent is busy. Try again in a minute."
        self._asked[caller] += 1
        self._all_asked += 1
        if self._open[caller] >= self._at_once:
            return 429, f"Up to {self._at_once} requests at the same time, please"
        return None

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":  # no websockets here
            await send({"type": "websocket.close", "code": 1008})
            return
        caller = self._caller(scope)
        refused = self._refusal(scope, caller)
        if refused:
            await _say(send, *refused)
            return
        self._open[caller] += 1
        try:
            await self._pass_on(scope, receive, send)
        finally:
            self._open[caller] -= 1
            if self._open[caller] <= 0:
                del self._open[caller]

    async def _pass_on(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["method"] == "POST":
            try:
                body = await asyncio.wait_for(self._read(receive), self._body_seconds)
            except (asyncio.TimeoutError, _TooLate):
                await _say(send, 408, "The request did not arrive in time")
                return
            if body is None:
                await _say(send, 413, f"Up to {self._max_body} bytes, please")
                return
            # Many tiny values cost far more work than their bytes suggest, so
            # count them before anything reads the JSON.
            if sum(map(body.count, (b",", b"[", b"{"))) > self._max_values:
                await _say(send, 413, f"Up to {self._max_values} values, please")
                return
            receive = _again(body, receive)

        started = ended = answered = False

        async def watched(message: Any) -> None:
            nonlocal started, ended
            if answered:  # too late, the caller has been told
                return
            started = started or message["type"] == "http.response.start"
            ended = message["type"] == "http.response.body" and not message.get("more_body", False)
            await send(message)

        call = asyncio.ensure_future(self.app(scope, receive, watched))
        try:
            await asyncio.wait({call}, timeout=self._call_seconds)
        except asyncio.CancelledError:
            call.cancel()
            raise
        if call.done():
            call.result()
        elif started:  # end the stream; the caller can subscribe again
            answered = True
            call.cancel()
            await asyncio.wait({call}, timeout=1)
            if not ended:
                await send({"type": "http.response.body", "body": b"", "more_body": False})
        else:
            # Do not cancel this one: a2a-sdk 1.4 then waits for ever for its own
            # queue. It ends by itself, because every handler here does.
            answered = True
            self._late.add(call)
            call.add_done_callback(self._late.discard)
            await _say(send, 504, "This took too long. Send it with returnImmediately, then ask.")

    async def _read(self, receive: Any) -> bytes | None:
        """The whole body, or ``None`` if it is too big."""
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                raise _TooLate
            body += message.get("body", b"")
            if len(body) > self._max_body:
                return None
            if not message.get("more_body", False):
                return bytes(body)


def _again(body: bytes, receive: Any) -> Any:
    """A ``receive`` that gives the body that was read, then goes on as before."""
    given = False

    async def replay() -> Any:
        nonlocal given
        if given:
            return await receive()
        given = True
        return {"type": "http.request", "body": body, "more_body": False}

    return replay


async def _say(send: Any, status: int, text: str) -> None:
    body = json.dumps({"error": text}).encode()
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
    ]
    if status in (429, 503):
        headers.append((b"retry-after", b"60"))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})
