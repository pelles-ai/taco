"""Shared jobs saved as web pages: each one opens anywhere and plays the job again.

A page holds the events of its jobs, as :class:`JobMap` takes them in, and what
the map looked like after each of them. The page needs only the second part.
``taco replay`` reads the first one, so a job can be drawn again by a later
version or next to another job.

Like the map, it holds who and when, never what was said.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import math
import os
import re
import tempfile
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ._job_map import Event, JobMap, _address, checked, clean
from ._map_ui import HTML_MAP

logger = logging.getLogger("taco.monitor")

_FORMAT = 1
_MOST_STEPS = 400
_TICKS = 60  # so that "35 s left" counts down in between
_QUIET = 2.0
_OPEN, _CLOSE = '<script type="application/json" id="saved">', "</script>"
_KEPT = frozenset(
    [
        "n",
        "at",
        "kind",
        "ask",
        "run",
        "round",
        "task",
        "job_ref",
        "hop",
        "depth",
        "deadline",
        "peer",
        "peer_url",
        "trade",
        "task_type",
        "basis",
        "peer_task",
        "for_approval",
        "state",
        "reason",
        "outcome",
        "detail",
        "all_stopped",
        "how",
        "complete",
        "missing",
        "open_needs",
    ]
)
"""What is saved of an event. Anything else a later version records stays out."""
_CHANGES = ("state", "end", "reason", "stop", "askedAgain", "deadline", "movedFrom", "notTold")
"""What can change about a question while the job runs."""
_LOGIN = re.compile(r"(\w+://)[^\s/?#]*@")
_QUERY = re.compile(r"(\w+://[^\s?#]*)[?#]\S*")
_PAGE = re.compile(re.escape(_OPEN) + "(.*?)" + re.escape(_CLOSE), re.DOTALL)
_POLICY = (
    '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
    "script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">"
)


@dataclass(frozen=True)
class SavedJob:
    """The events of one job, oldest first, and when they were saved."""

    events: list[Event]
    at: float


# -- Playing a job again -------------------------------------------------------


def _replay(saved: SavedJob) -> dict[str, Any]:
    """The job as it ended, and what was different about it before that."""
    events, last = saved.events, saved.events[-1][2]["at"]
    ((job, _),) = JobMap(events, keep=None).split(max(saved.at, last))
    until = job["end"] if job["end"] is not None else max(saved.at, last)
    # Whom an agent asked is known once the other side has replied. The replay
    # knows it from the start, or a supplier would first be a job of its own.
    asked = {(url, e.get("ask")): e["at"] for url, _, e in events if e.get("kind") == "asked"}

    def before(at: float) -> list[Event]:
        return [
            event
            for event in events
            if event[2]["at"] <= at
            or (
                event[2].get("kind") == "sent"
                and asked.get((event[0], event[2].get("ask")), math.inf) <= at
            )
        ]

    times = sorted({e["at"] for _, _, e in events})
    if len(times) > _MOST_STEPS:
        times = [times[round(n * (len(times) - 1) / (_MOST_STEPS - 1))] for n in range(_MOST_STEPS)]
    start, span = job["start"], until - job["start"]
    times += [start + span * n / _TICKS for n in range(1, _TICKS)]

    says: list[tuple[float, dict[str, Any]]] = []
    history: dict[str, list[tuple[float, dict[str, Any]]]] = {}
    for at in sorted(times):
        for then, _ in JobMap(before(at), keep=None).split(at):
            for row in then["rows"]:
                for bar in row["bars"]:
                    now = {k: bar[k] for k in _CHANGES}
                    known = history.setdefault(bar["id"], [])
                    if not known or known[-1][1] != now:
                        known.append((at, now))
            if then["id"] == job["id"]:
                line = {k: then[k] for k in ("headline", "end", "complete", "how")}
                if not says or says[-1][1] != line:
                    says.append((at, line))
    return {"job": job, "until": until, "savedAt": saved.at, "says": says, "history": history}


def saved_page(jobs: Sequence[SavedJob]) -> str:
    """One page with these jobs. It loads nothing and sends nothing."""
    from .. import __version__

    shown = [{**_replay(job), "events": job.events} for job in jobs]
    shown.sort(key=lambda one: one["job"]["start"], reverse=True)
    content = {"tacoJobs": _FORMAT, "savedBy": f"taco-agent {__version__}", "jobs": shown}
    # A "<" could end the script, and some of the text comes from other companies.
    data = json.dumps(content, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    before, after = HTML_MAP.split("<!--SAVED-->")
    before = before.replace("<title>Job map</title>", f"{_POLICY}\n<title>Saved job</title>")
    return f"{before}{_OPEN}{data}{_CLOSE}{after}"


# -- Saving and reading --------------------------------------------------------


def jobs_of(jobs: JobMap, now: float) -> list[tuple[dict[str, Any], SavedJob]]:
    """Every job of a map, ready to save."""
    tidy = [(job, _tidy(events)) for job, events in jobs.split(now)]
    return [(job, SavedJob(events, now)) for job, events in tidy if events]


def _tidy(events: Iterable[Event]) -> list[Event]:
    """In the order they happened, without anything that is only for this machine."""
    newest: dict[str, float] = {}
    tidy = []
    for url, agent, e in events:
        # Each read corrects an agent's clock a little differently, which must
        # not change the order of what this agent did.
        at = newest[url] = max(float(e["at"]), newest.get(url, 0.0))
        e = {k: _without_secrets(v) for k, v in e.items() if k in _KEPT}
        if "peer_url" in e:
            try:
                e["peer_url"] = _address(e["peer_url"])
            except (AttributeError, TypeError, ValueError):
                continue
        tidy.append((url, agent, {**e, "at": at}))
    return sorted(tidy, key=lambda event: event[2]["at"])


def _without_secrets(value: Any) -> Any:
    """Addresses may have a login or a token in them, also inside an error message."""
    if isinstance(value, str):  # short: checked() cuts long ones
        return _QUERY.sub(r"\1", _LOGIN.sub(r"\1", value))
    if isinstance(value, list):
        return [_without_secrets(v) for v in value]
    if isinstance(value, dict):
        return {k: _without_secrets(v) for k, v in value.items()}
    return value


def _key(event: Event) -> str:
    """The same for the same event, also when it was read twice."""
    url, _, e = event
    same = {k: v for k, v in e.items() if k not in ("at", "deadline")}
    return json.dumps([url, same], sort_keys=True)


def _together(jobs: Iterable[SavedJob]) -> SavedJob:
    events: dict[str, Event] = {}
    at = 0.0
    for job in jobs:
        at = max(at, job.at)
        for event in job.events:
            events.setdefault(_key(event), event)
    return SavedJob(sorted(events.values(), key=lambda event: event[2]["at"]), at)


def read_page(path: Path) -> list[SavedJob]:
    """The jobs in a saved page. ValueError if it is something else."""
    found = _PAGE.search(path.read_text(encoding="utf-8", errors="replace"))
    if not found:
        raise ValueError(f"{path} is not a saved job")
    try:
        content = json.loads(found[1])
        if content["tacoJobs"] != _FORMAT:
            raise ValueError(f"{path} was saved by a later version: {content['savedBy']}")
        return [
            SavedJob(
                [
                    (_address(url), clean(str(agent)), good)
                    for url, agent, e in job["events"]
                    if (good := checked(e))
                ],
                float(job["savedAt"]),
            )
            for job in content["jobs"]
        ]
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"{path} is damaged") from exc


def read_pages(paths: Iterable[Path]) -> list[SavedJob]:
    """The jobs in these pages and folders, newest first, each one once."""
    found: list[SavedJob] = []
    for path in paths:
        if not path.is_dir():
            found += read_page(path)
            continue
        for file in sorted(path.glob("*.html")):
            try:
                found += read_page(file)
            except (OSError, ValueError) as exc:
                logger.warning("Left out: %s", exc)
    if not any(job.events for job in found):
        raise ValueError("no saved job there")
    saved_at: dict[str, float] = {}
    for job in found:
        for event in job.events:
            saved_at[_key(event)] = max(job.at, saved_at.get(_key(event), 0.0))
    everything = _together(found)
    return [
        SavedJob(job.events, max(saved_at.get(_key(event), 0.0) for event in job.events))
        for _, job in jobs_of(JobMap(everything.events, keep=None), everything.at)
    ]


class JobFolder:
    """Keeps one page for each job of a map in a folder."""

    def __init__(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.folder = folder
        self._paths: dict[str, Path] = {}
        self._written: dict[str, int] = {}

    def save(self, jobs: JobMap, now: float, *, quiet: float = _QUIET) -> list[Path]:
        """Write the jobs that changed and in which nothing happened for a moment."""
        written = []
        for job, saved in jobs_of(jobs, now):
            name = job["id"]
            size = len(saved.events)
            if self._written.get(name) == size or saved.events[-1][2]["at"] > now - quiet:
                continue
            self._written[name] = size  # also if it fails: once is enough to say so
            try:
                path = self._paths.get(name) or self._path(job, saved)
                self._paths[name] = path
                with contextlib.suppress(FileNotFoundError):
                    saved = _together([*read_page(path), saved])  # it may know more than we do
                write_page(path, saved_page([saved]))
            except Exception as exc:  # an agent may send anything, and the others go on
                logger.warning("Could not save the job of %s: %s", job["by"], exc)
            else:
                written.append(path)
        return written

    def _path(self, job: dict[str, Any], saved: SavedJob) -> Path:
        first = hashlib.sha256(_key(saved.events[0]).encode()).hexdigest()[:8]
        known = sorted(self.folder.glob(f"*-{first}.html"))
        return known[0] if known else self.folder / file_name(job, first)


def file_name(job: dict[str, Any], ending: str = "") -> str:
    """Like ``2026-12-26-1432-general-contractor-3fa9c1d2.html``."""
    who = re.sub(r"[^a-z0-9]+", "-", job["by"].lower()).strip("-")[:40] or "job"
    when = time.strftime("%Y-%m-%d-%H%M", time.localtime(job["start"]))
    return "-".join(part for part in (when, who, ending) if part) + ".html"


def write_page(path: Path, page: str) -> None:
    """All of it or nothing, and only for this user to read."""
    handle, draft = tempfile.mkstemp(dir=path.parent, prefix=".saving-", suffix=".tmp")
    try:
        with open(handle, "w", encoding="utf-8") as file:
            file.write(page)
        os.replace(draft, path)
    except BaseException:
        Path(draft).unlink(missing_ok=True)
        raise
