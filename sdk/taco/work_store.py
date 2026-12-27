"""Keep open work, so that a restart does not lose it (ADR-0015).

A task store remembers what each task looks like. It cannot say how to go on:
who asked, with what request, which other agents were asked, and which answer
waits for a person. An :class:`OpenWork` holds that for one task. It is written
when the work starts and deleted once the task's result is saved.

It holds the caller's request and name, and answers nobody approved yet. Keep it
as private as the tasks. It never holds a token.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import tempfile
from datetime import datetime
from typing import Any, Protocol

from pydantic import Field

from .swarm import Commitment
from .types import A2ABaseModel, Artifact

logger = logging.getLogger("taco.work_store")

_FORMAT_VERSION = 1


class AskedAgent(A2ABaseModel):
    """A task that this one started at another agent."""

    url: str
    name: str
    task_id: str
    task_type: str
    question: str | None = None
    """A hash of what was asked, to recognize the same question later."""
    deadline: datetime | None = None
    finished: bool = False
    """It was seen to have ended, so there is nothing to cancel."""


class WaitingAnswer(A2ABaseModel):
    """A finished answer that waits for a person."""

    approval_id: str
    artifact: Artifact
    commitment: Commitment
    reason: str | None = None


class OpenWork(A2ABaseModel):
    """What it takes to go on with one task after a restart."""

    task_id: str
    task_type: str
    request: dict[str, Any]
    """The A2A v1 request that is being answered: its message and metadata."""
    caller: str | None = None
    """The caller's name, as the owner of the task. ``None``: not signed in."""
    scopes: list[str] | None = None
    """What the caller's token allowed. ``None``: there was no token check."""
    tenant: str = ""
    owner: str | None = None
    """The task's owner in the task store, if that has an ``owner_resolver``."""
    artifacts: list[str] = Field(default_factory=list)
    """Ids of the artifacts the task had before this request."""
    streaming: bool = False
    asked: list[AskedAgent] = Field(default_factory=list)
    waiting: WaitingAnswer | None = None
    crashes: int = 0
    """How often the process died while this was open."""
    paused: bool = False
    """The process stopped in an orderly way."""


class WorkStore(Protocol):
    """Where open work is kept. Write your own to use a database.

    One running server uses it at a time: whatever :meth:`load` returns is
    taken up by the server that called it.
    """

    async def load(self) -> list[OpenWork]:
        """All open work, read once when the server starts."""
        ...

    async def save(self, work: OpenWork) -> None:
        """Add this work, or replace what is kept for its ``task_id``."""
        ...

    async def delete(self, task_id: str) -> None:
        """Forget it. Not an error if it is not there."""
        ...


class JsonFileWorkStore:
    """Keep open work in one JSON file, next to a :class:`~taco.JsonFileTaskStore`.

    For one process. Two servers need two files.
    """

    def __init__(self, path: str) -> None:
        self._path = path
        self._work: dict[str, Any] = {}
        self._lock = asyncio.Lock()
        self._changes = self._written = 0
        self._loaded = False
        self._writing: set[asyncio.Task[None]] = set()

    async def load(self) -> list[OpenWork]:
        await self._load_once()
        found = []
        for task_id, raw in self._work.items():
            try:
                found.append(OpenWork.model_validate(raw))
            except ValueError as exc:
                logger.error("Cannot go on with task %s from %s: %s", task_id, self._path, exc)
        return found

    async def save(self, work: OpenWork) -> None:
        await self._load_once()  # or this would replace what is in the file
        self._work[work.task_id] = work.model_dump(mode="json", by_alias=True, exclude_none=True)
        await self._flush()

    async def delete(self, task_id: str) -> None:
        await self._load_once()
        if self._work.pop(task_id, None) is not None:
            await self._flush()

    async def _load_once(self) -> None:
        async with self._lock:
            if not self._loaded:
                self._work = await asyncio.to_thread(self._read)
                self._loaded = True

    async def _flush(self) -> None:
        self._changes += 1
        # A thread cannot be canceled. Were the lock let go with the caller, a
        # later write could finish first, and this one would then undo it.
        writing = asyncio.ensure_future(self._write_up_to(self._changes))
        self._writing.add(writing)
        writing.add_done_callback(self._writing.discard)
        await asyncio.shield(writing)

    async def _write_up_to(self, mine: int) -> None:
        async with self._lock:
            if self._written >= mine:  # written together with a later change
                return
            upto = self._changes
            text = json.dumps({"version": _FORMAT_VERSION, "work": self._work})
            await asyncio.to_thread(self._write, text)
            self._written = upto

    def _read(self) -> dict[str, Any]:
        try:
            with open(self._path) as f:
                raw = json.load(f)
            if raw["version"] != _FORMAT_VERSION or not isinstance(raw["work"], dict):
                raise ValueError(f"version {raw['version']} is not known")
            return raw["work"]
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            aside = f"{self._path}.unreadable"
            logger.error("Cannot read %s, so open work is lost: %s. See %s", self._path, exc, aside)
            with contextlib.suppress(OSError):
                os.replace(self._path, aside)
            return {}

    def _write(self, text: str) -> None:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self._path) or ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self._path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
