"""``taco map``: a page on your machine that shows your agents' shared jobs live."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
import math
import time
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ._job_map import JobMap
from ._map_ui import HTML_MAP
from ._saved_job import JobFolder, file_name, jobs_of, saved_page

logger = logging.getLogger("taco.monitor")

_EVERY = 0.4
_POLICY = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


@dataclass
class Watched:
    """One agent whose monitor is read."""

    url: str
    token: str | None = field(default=None, repr=False)
    name: str | None = None
    problem: str | None = "not reached yet"
    instance: str | None = None
    seen: int = 0

    @classmethod
    def parse(cls, address: str, token: str | None = None) -> Watched:
        """An agent's address, or its monitor's (``…/monitor/#token=…``)."""
        if "://" not in address:
            address = f"http://{address}"
        parts = urlsplit(address)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError(f"not an agent's address: {address}")
        own = parse_qs(parts.fragment).get("token", [None])[0]
        path = parts.path.rstrip("/").removesuffix("/monitor")
        return cls(f"{parts.scheme}://{parts.netloc}{path}", own or token)


def _is_time(value: Any) -> bool:
    """A number of seconds that is also a date. JSON from Python can have NaN in it."""
    return isinstance(value, (int, float)) and 0 < value < 1e11


async def read_agent(agent: Watched, jobs: JobMap, http: httpx.AsyncClient) -> None:
    """Take over what happened at one agent since the last time."""
    headers = {"Authorization": f"Bearer {agent.token}"} if agent.token else {}
    try:
        reply = await http.get(
            f"{agent.url}/monitor/api/jobs", params={"after": agent.seen}, headers=headers
        )
        if reply.status_code == 401:
            agent.problem = "needs its monitor token (monitor_auth_token)"
            return
        if reply.status_code == 404:
            agent.problem = "has no monitor (enable_monitor=True), or taco-agent before 0.12"
            return
        reply.raise_for_status()
        body = reply.json()
        if agent.instance not in (None, body["instance"]):  # it was restarted
            agent.instance, agent.seen = body["instance"], 0
            return  # the next read starts from its beginning
        agent.instance, agent.name, agent.problem = body["instance"], str(body["agent"]), None
        behind = time.time() - float(body["now"])  # its clock may be off
        for event in body["events"]:
            agent.seen = event["n"]
            if not _is_time(event.get("at")):
                continue
            event["at"] += behind
            limit = event.get("deadline")
            event["deadline"] = limit + behind if _is_time(limit) else None
            jobs.add(agent.url, agent.name, event)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        agent.problem = f"not reachable ({type(exc).__name__})"


def build_map_app(
    agents: Sequence[Watched],
    secret: str,
    *,
    http: httpx.AsyncClient | None = None,
    every: float = _EVERY,
    folder: JobFolder | None = None,
) -> FastAPI:
    """The page and its data.

    It only answers to this machine's own names, and the data only to whoever
    has *secret*: other users of the machine can reach the port too, and some
    of what is shown may come from a monitor that needs a token.

    With a *folder*, every job is also saved there as a page.
    """
    jobs = JobMap()

    async def follow(agent: Watched, client: httpx.AsyncClient) -> None:
        while True:
            await read_agent(agent, jobs, client)
            await asyncio.sleep(every if agent.problem is None else max(every, 1.0))

    async def keep(folder: JobFolder) -> None:
        added, since = 0, 0.0
        while True:
            await asyncio.sleep(1)
            if jobs.added != added:
                added, since = jobs.added, time.monotonic()
            elif time.monotonic() - since > 5:  # long enough to have saved it
                continue
            try:
                await asyncio.to_thread(folder.save, jobs.copy(), time.time())
            except Exception:
                logger.exception("Could not save the jobs")

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        client = http or httpx.AsyncClient(timeout=5)
        reading = [asyncio.create_task(follow(agent, client)) for agent in agents]
        if folder:
            reading.append(asyncio.create_task(keep(folder)))
        try:
            yield
        finally:
            for job in reading:
                job.cancel()
            await asyncio.gather(*reading, return_exceptions=True)
            if folder:  # what is still running, as far as it got
                try:
                    folder.save(jobs, time.time(), quiet=-math.inf)
                except Exception:
                    logger.exception("Could not save the jobs")
            if http is None:
                await client.aclose()

    app = FastAPI(title="TACO job map", lifespan=lifespan, docs_url=None, redoc_url=None)
    # Otherwise a website could point its own name at this port and read along.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.get("/", response_class=HTMLResponse)
    async def page() -> HTMLResponse:
        return HTMLResponse(HTML_MAP, headers={"Content-Security-Policy": _POLICY})

    def refused(request: Request) -> JSONResponse | None:
        sent = request.headers.get("authorization", "")
        if hmac.compare_digest(sent.encode(), f"Bearer {secret}".encode()):
            return None
        return JSONResponse({"error": "Unauthorized"}, status_code=401)

    @app.get("/api/saved")
    async def saved(request: Request, job: str) -> JSONResponse:
        """One job as a page to keep."""
        if no := refused(request):
            return no
        for found, events in jobs_of(jobs, time.time()):
            if found["id"] == job:
                page = await asyncio.to_thread(saved_page, [events])
                return JSONResponse({"name": file_name(found), "page": page})
        return JSONResponse({"error": "No such job"}, status_code=404)

    @app.get("/api/map")
    async def data(request: Request) -> JSONResponse:
        if no := refused(request):
            return no
        now = time.time()
        watched: list[dict[str, Any]] = [
            {"url": a.url, "name": a.name, "problem": a.problem} for a in agents
        ]
        return JSONResponse({"now": now, "agents": watched, "jobs": jobs.snapshot(now)})

    return app
