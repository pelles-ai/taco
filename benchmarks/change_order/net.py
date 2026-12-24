"""Run agents as real HTTP servers on this machine."""

from __future__ import annotations

import asyncio
import contextlib
import socket
from collections.abc import AsyncIterator
from typing import Any

import uvicorn
from taco import ConstructionAgentCard, ConstructionSkill


def free_ports(count: int) -> list[int]:
    """``count`` different free ports."""
    sockets = [socket.socket() for _ in range(count)]
    try:
        for s in sockets:
            s.bind(("127.0.0.1", 0))
        return [s.getsockname()[1] for s in sockets]
    finally:
        for s in sockets:
            s.close()


def card(name: str, url: str, task_type: str, trade: str = "general") -> ConstructionAgentCard:
    return ConstructionAgentCard(
        name=name,
        url=url,
        trade=trade,
        csi_divisions=["01"],
        skills=[
            ConstructionSkill(id=task_type, task_type=task_type, output_schema="change-order-v1")
        ],
    )


@contextlib.asynccontextmanager
async def serving(apps: dict[int, Any]) -> AsyncIterator[None]:
    """Serve each app on its port until the block ends."""
    servers = [
        uvicorn.Server(
            uvicorn.Config(
                app, host="127.0.0.1", port=port, log_level="critical", timeout_graceful_shutdown=1
            )
        )
        for port, app in apps.items()
    ]
    jobs = []
    try:
        for server in servers:
            jobs.append(asyncio.create_task(server.serve()))
        while not all(s.started for s in servers):
            for job in jobs:
                if job.done():
                    job.result()
                    raise RuntimeError("a benchmark server stopped while starting")
            await asyncio.sleep(0.01)
        yield
    finally:
        for server in servers:
            server.should_exit = True
        await asyncio.gather(*jobs, return_exceptions=True)
