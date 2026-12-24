"""TacoClient must not reuse a connection the agent is about to close.

Servers close idle connections (uvicorn after 5 seconds, gunicorn after 2). A
request sent on a connection that is being closed fails, so the client has to
stop reusing one well before that.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from taco.client import TacoClient

CARD = {
    "name": "Idle Agent",
    "description": "Closes connections that were idle",
    "url": "http://127.0.0.1",
    "defaultInputModes": ["application/json"],
    "defaultOutputModes": ["application/json"],
    "capabilities": {},
    "skills": [],
}

# Below the shortest common keep-alive timeout (gunicorn's 2 seconds).
IDLE_LIMIT = 1.5


@asynccontextmanager
async def closing_agent() -> AsyncIterator[tuple[str, list[int]]]:
    """An agent that drops, unanswered, a request on a connection idle too long.

    That is what a client sees when its request crosses the server's close.
    Yields the URL and the number of requests answered per connection.
    """
    answered: list[int] = []

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        number = len(answered)
        answered.append(0)
        body = json.dumps(CARD).encode()
        loop = asyncio.get_running_loop()
        try:
            while True:
                waiting_since = loop.time()
                await reader.readuntil(b"\r\n\r\n")
                if loop.time() - waiting_since > IDLE_LIMIT:
                    return
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                    b"Content-Length: %d\r\n\r\n" % len(body) + body
                )
                await writer.drain()
                answered[number] += 1
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    try:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}", answered
    finally:
        server.close()


async def test_idle_connection_is_not_reused():
    async with closing_agent() as (url, answered), TacoClient(agent_url=url) as client:
        await client.discover()
        await asyncio.sleep(IDLE_LIMIT + 0.2)
        await client.discover()
    assert answered == [1, 1]


async def test_connection_is_reused_right_away():
    async with closing_agent() as (url, answered), TacoClient(agent_url=url) as client:
        await client.discover()
        await client.discover()
    assert answered == [2]
