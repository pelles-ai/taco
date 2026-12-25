"""The TACO agent that A2A's official test kit (a2a-tck) talks to.

The kit says in the message id what it wants the agent to do, for example
``tck-artifact-text-...``. ``run.sh`` starts this agent and runs the kit.
"""

from __future__ import annotations

import asyncio
import base64
import sys
from collections.abc import AsyncIterator

import uvicorn
from a2a.compat.v0_3.types import FilePart, FileWithBytes, FileWithUri

from taco import (
    A2AServer,
    InputRequired,
    TacoTaskError,
    make_artifact,
    make_data_part,
    make_text_part,
)
from taco.types import AgentCapabilities, AgentCard, AgentSkill, Artifact, Part, Task


def _asked(task: Task) -> str:
    return task.history[-1].message_id if task.history else ""


def _answer(asked: str) -> Part:
    if asked.startswith("tck-artifact-file-url"):
        file = FileWithUri(
            uri="https://example.com/output.txt", name="output.txt", mime_type="text/plain"
        )
        return Part(root=FilePart(file=file))
    if asked.startswith(("tck-artifact-file", "tck-stream-artifact-file")):
        content = base64.b64encode(b"tck").decode()
        file = FileWithBytes(bytes=content, name="output.txt", mime_type="text/plain")
        return Part(root=FilePart(file=file))
    if asked.startswith("tck-artifact-data"):
        return make_data_part({"key": "value", "count": 42})
    if asked.startswith("tck-artifact-text"):
        return make_text_part("Generated text content")
    return make_text_part("Hello from TCK")


async def answer(task: Task, data: dict) -> Artifact:
    asked = _asked(task)
    if asked.startswith("tck-reject-task"):
        raise TacoTaskError("rejected")
    if asked.startswith("tck-input-required"):
        raise InputRequired("What should I do?")
    return make_artifact(parts=[_answer(asked)], name="tck")


async def stream(task: Task, data: dict) -> AsyncIterator[Part]:
    asked = _asked(task)
    if asked.startswith("test-resubscribe"):
        await asyncio.sleep(4)  # twice the kit's streaming timeout
    if asked.startswith("tck-stream-artifact-chunked"):
        yield make_text_part("chunk-1 ")
        yield make_text_part("chunk-2")
    elif asked.startswith("tck-input-required"):
        raise InputRequired("What should I do?")
    else:
        yield _answer(asked)


def make_server(port: int) -> A2AServer:
    types = ["text/plain", "application/json"]
    card = AgentCard(
        name="TACO conformance agent",
        description="Does what A2A's test kit asks for",
        url=f"http://localhost:{port}/",
        default_input_modes=types,
        default_output_modes=types,
        capabilities=AgentCapabilities(streaming=True, push_notifications=True),
        skills=[AgentSkill(id="tck", name="tck", description="Test kit", tags=["tck"])],
    )
    server = A2AServer(card, allow_private_push_urls=True)
    server.register_handler("tck", answer)
    server.register_streaming_handler("tck", stream)
    return server


if __name__ == "__main__":
    port = int(sys.argv[1])
    uvicorn.run(make_server(port).app, host="127.0.0.1", port=port, log_level="warning")
