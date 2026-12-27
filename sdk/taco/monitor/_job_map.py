"""What happened to shared jobs, put together from several agents' monitors.

Each agent's monitor knows its own side: whom it asked and what became of it
(``asked``, ``sent``, ``replied``, …), and which requests it received
(``received``, ``task``). :class:`JobMap` joins the sides, so a supplier that a
trade asked shows up under that trade. It joins on the address that was asked
together with the task id: an agent chooses its task ids, so an id alone would
let one agent hang its answer on another one's job.

It sees who and when, never what was said: job events carry no payloads.
"""

from __future__ import annotations

import contextlib
import logging
import math
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from ._event_bus import _short

logger = logging.getLogger("taco.monitor")

_Task = tuple[str, str]
"""An agent's address and one of its task ids."""

Event = tuple[str, str, dict[str, Any]]
"""An agent's address, its name and what its monitor recorded."""

_KEEP_EVENTS = 20_000
_KEEP_JOBS = 50
_FINISHED = ("completed", "failed", "canceled", "rejected")

UNKNOWN_CALLER = "An agent you are not watching"

_HOW = {
    "settled": "Finished. Every answer is in.",
    "not-complete": "Finished, but not complete.",
    "in-circles": "Stopped: the answers kept changing each other.",
    "out-of-rounds": "Stopped: too many rounds.",
    "out-of-time": "Stopped: out of time.",
    "out-of-budget": "Stopped: out of budget.",
    "canceled": "Canceled.",
    "failed": "Stopped by an error at the agent that asked.",
}


@dataclass
class _Bar:
    """One question to one agent, or one task as its receiver saw it."""

    key: tuple[Any, ...]
    agent: str
    start: float
    info: dict[str, Any]
    trade: str | None = None
    end: float | None = None
    state: str = "working"
    reason: str | None = None
    stop: dict[str, Any] | None = None
    peer_url: str = ""
    peer_task: _Task | None = None
    asked_again: bool = False
    id: str = ""


@dataclass
class _Run:
    """One ``fan_out()`` or ``coordinate()`` of one agent."""

    agent: str
    task: _Task | None
    start: float
    bars: list[_Bar] = field(default_factory=list)
    end: float | None = None
    how: str | None = None
    complete: bool = False
    missing: list[str] = field(default_factory=list)
    open_needs: int = 0
    id: _Task = ("", "")


class JobMap:
    """Collects job events and says what every job looks like now."""

    def __init__(self, events: Iterable[Event] = (), keep: int | None = _KEEP_EVENTS) -> None:
        self._events: deque[Event] = deque(events, maxlen=keep)
        self.added = 0
        """How many events came in, so that a reader can tell whether anything changed."""

    def add(self, url: str, agent: str, event: dict[str, Any]) -> None:
        """Take in one event from the monitor of *agent*, which is served at *url*."""
        self._events.append((_address(url), agent, event))
        self.added += 1

    def copy(self) -> JobMap:
        """The same events, for work outside the event loop."""
        return JobMap(self._events, self._events.maxlen)

    # -- From events to runs ----------------------------------------------

    def _fold(self) -> tuple[dict[_Task, _Run], list[tuple[_Task, _Bar]], dict[_Task, _Bar]]:
        runs: dict[_Task, _Run] = {}  # by the asking agent's address and the run
        bars: dict[_Task, tuple[_Task, _Bar]] = {}  # by address and question: its run and bar
        tasks: dict[_Task, _Bar] = {}  # what the receivers say
        for url, agent, e in self._events:
            # An agent of a later version may write something else.
            with contextlib.suppress(AttributeError, KeyError, TypeError, ValueError):
                kind, at = e.get("kind"), float(e.get("at", 0))
                if kind == "asked":
                    own = (url, e["task"]) if e.get("task") else None
                    run = runs.setdefault((url, e["run"]), _Run(agent, own, at, id=(url, e["run"])))
                    bar = _Bar(
                        key=(e["peer_url"], e["task_type"]),
                        agent=e["peer"],
                        peer_url=_address(e["peer_url"]),
                        trade=e.get("trade"),
                        start=at,
                        info=_info(e),
                        id=f"{url} {e['ask']}",
                    )
                    for older in run.bars:
                        if older.key == bar.key:
                            older.asked_again = True
                    run.bars.append(bar)
                    bars[url, e["ask"]] = ((url, e["run"]), bar)
                elif kind == "ended":
                    if ended := runs.get((url, e["run"])):
                        ended.end, ended.how = at, e.get("how")
                        ended.complete = bool(e.get("complete"))
                        ended.missing = e.get("missing") or []
                        ended.open_needs = int(e.get("open_needs") or 0)
                elif kind == "received":
                    known = tasks.get((url, e["task"]))
                    if known is None:  # else it goes on after a question
                        tasks[url, e["task"]] = _Bar(
                            key=(agent, e["task_type"]),
                            agent=agent,
                            start=at,
                            info=_info(e),
                            id=f"{url} {e['task']}",
                        )
                elif kind == "task":
                    if task := tasks.get((url, str(e.get("task")))):
                        _set_task(task, str(e.get("state")), at)
                elif kind == "more-time" and e.get("task"):
                    if task := tasks.get((url, e["task"])):
                        _set_deadline(task, e)
                elif found := bars.get((url, str(e.get("ask")))):
                    _set_bar(found[1], e, at)
        for run in runs.values():
            for bar in run.bars:
                if run.end is not None and bar.end is None:
                    bar.state = "stopping" if bar.stop is None else "canceled"
                    bar.end = bar.stop["at"] if bar.stop else None
                if bar.stop and bar.stop["outcome"] == "could-not-stop":
                    bar.state = "could-not-stop"
        return runs, list(bars.values()), tasks

    # -- From runs to jobs ------------------------------------------------

    def snapshot(self, now: float) -> list[dict[str, Any]]:
        """The newest jobs, newest first, ready to draw."""
        return [job for job, _ in self._jobs(now)[:_KEEP_JOBS]]

    def split(self, now: float) -> list[tuple[dict[str, Any], list[Event]]]:
        """Every job with the events it is made of, newest first."""
        jobs = self._jobs(now)
        owner = {part: n for n, (_, parts) in enumerate(jobs) for part in parts}
        own: list[list[Event]] = [[] for _ in jobs]
        run_of: dict[_Task, _Task] = {}
        for event in self._events:
            url, _, e = event
            kind = e.get("kind")
            part: tuple[str, _Task]
            if kind in ("received", "task") or (kind == "more-time" and e.get("task")):
                part = ("task", (url, str(e.get("task"))))
            elif kind in ("asked", "ended"):
                part = ("run", (url, str(e.get("run"))))
                if kind == "asked":
                    run_of[url, str(e.get("ask"))] = part[1]
            else:
                part = ("run", run_of.get((url, str(e.get("ask"))), ("", "")))
            if part in owner:
                own[owner[part]].append(event)
        return [(job, events) for (job, _), events in zip(jobs, own, strict=True)]

    def _jobs(self, now: float) -> list[tuple[dict[str, Any], set[tuple[str, _Task]]]]:
        runs, bars, tasks = self._fold()
        asked_by: dict[_Task, _Task] = {}
        for run_id, bar in bars:
            if bar.peer_task:  # the first question that got this task keeps it
                asked_by.setdefault(bar.peer_task, run_id)
        by_task: dict[_Task, list[_Run]] = {}
        for run in runs.values():
            if run.task:
                by_task.setdefault(run.task, []).append(run)

        def has_parent(run_id: _Task) -> bool:
            # Agents choose their task ids, so they can also make a loop.
            seen: set[_Task] = set()
            at: _Task | None = run_id
            while at is not None and at not in seen:
                seen.add(at)
                task = runs[at].task
                at = asked_by.get(task) if task else None
            return at is None and len(seen) > 1

        # A job starts with an agent that nobody here asked.
        tops: dict[tuple[str, str], tuple[list[_Run], list[tuple[_Task, _Bar]]]] = {}
        for run_id, run in runs.items():
            if has_parent(run_id):
                continue
            if run.task and run.task in tasks and run.task not in asked_by:
                continue  # drawn below the request it came with
            key = ("task", " ".join(run.task)) if run.task else ("run", " ".join(run_id))
            tops.setdefault(key, ([], []))[0].append(run)
        for task_id, bar in tasks.items():
            if task_id not in asked_by:
                key = ("ref", bar.info["jobRef"])
                tops.setdefault(key, ([], []))[1].append((task_id, bar))

        jobs = []
        for key, (top_runs, received) in tops.items():
            try:
                jobs.append(_job("-".join(key), top_runs, received, by_task, tasks, now))
            except Exception:  # the other jobs still count
                logger.debug("Left out a job that cannot be drawn", exc_info=True)
        return sorted(jobs, key=lambda job: job[0]["start"], reverse=True)


_TEXTS = (
    *("kind", "ask", "run", "task", "job_ref", "hop", "peer", "peer_url", "trade", "task_type"),
    *("peer_task", "state", "reason", "outcome", "detail", "how"),
)


_NEEDED = {
    "asked": ("run", "ask", "peer", "peer_url", "task_type"),
    "received": ("task", "task_type", "job_ref"),
}


def checked(event: Any, behind: float = 0.0) -> dict[str, Any] | None:
    """An event that is safe to work with, or None. It comes from somebody's agent.

    *behind* is how far the agent's clock is behind ours.
    """
    if not isinstance(event, dict) or not _is_time(event.get("at"), behind):
        return None
    if any(not isinstance(event.get(name), str | None) for name in _TEXTS):
        return None
    if not isinstance(event.get("round"), int | None):
        return None
    if any(not event.get(name) for name in _NEEDED.get(event.get("kind") or "", ())):
        return None
    good: dict[str, Any] = clean(event)
    if "peer_url" in good:
        try:
            _address(good["peer_url"])
        except (AttributeError, TypeError, ValueError):
            return None
    good["at"] += behind
    if "deadline" in good:
        limit = good["deadline"]
        good["deadline"] = limit + behind if _is_time(limit, behind) else None
    if "basis" in good and not isinstance(good["basis"], dict):
        good["basis"] = {}
    if "missing" in good:
        missing = good["missing"]
        good["missing"] = [str(m) for m in missing] if isinstance(missing, list) else []
    return good


def clean(value: Any) -> Any:
    """Short, and nothing in it that JSON or UTF-8 cannot carry: NaN, or half a character."""

    def each(value: Any) -> Any:
        if isinstance(value, str):
            return value.encode("utf-8", "replace").decode("utf-8")
        if isinstance(value, float) and not math.isfinite(value):
            return None
        if isinstance(value, dict):
            return {each(k): each(v) for k, v in value.items()}
        if isinstance(value, list):
            return [each(v) for v in value]
        return value

    return each(_short(value))


def _is_time(value: Any, behind: float) -> bool:
    """A number of seconds that is also a date. JSON from Python can have NaN in it."""
    return isinstance(value, int | float) and 0 < value < 1e11 and 0 < value + behind < 1e11


def _address(url: str) -> str:
    """One spelling for the names of this machine, and no slash at the end.

    The address of an address is the same address. ValueError if it has no host.
    """
    parts = urlsplit(url)
    host = parts.hostname
    if not host:
        raise ValueError(f"not an address: {url}")
    if host in ("localhost", "::1", "0.0.0.0"):
        host = "127.0.0.1"
    elif ":" in host:
        host = f"[{host}]"
    port = parts.port or {"http": 80, "https": 443}.get(parts.scheme)
    return f"{parts.scheme}://{host}{f':{port}' if port else ''}{parts.path.rstrip('/')}"


def _info(e: dict[str, Any]) -> dict[str, Any]:
    return {
        "round": e.get("round"),
        "taskType": e.get("task_type"),
        "jobRef": e.get("job_ref"),
        "hop": e.get("hop"),
        "deadline": e.get("deadline"),
        "movedFrom": None,
        "notTold": None,
        "basis": e.get("basis") or {},
    }


def _set_task(bar: _Bar, state: str, at: float) -> None:
    if state in _FINISHED:
        bar.end = at
        bar.state = "answered" if state == "completed" else state
    else:
        bar.end = None
        names = {"auth-required": "waiting-for-approval", "input-required": "asked-a-question"}
        bar.state = names.get(state, "working")


def _set_deadline(bar: _Bar, e: dict[str, Any]) -> None:
    first, later = bar.info["deadline"], e.get("deadline")
    if later and first and later > first:
        bar.info["movedFrom"] = bar.info["movedFrom"] or first
        bar.info["deadline"] = later
    bar.info["notTold"] = e.get("detail")


def _set_bar(bar: _Bar, e: dict[str, Any], at: float) -> None:
    kind = e["kind"]
    if kind == "sent":
        bar.peer_task = (bar.peer_url, str(e.get("peer_task")))
    elif kind == "waiting":
        bar.state = "waiting-for-approval" if e.get("for_approval") else "working"
    elif kind == "more-time":
        _set_deadline(bar, e)
    elif kind == "withdrawn":
        bar.state = "withdrawn"
    elif kind == "replied":
        # The check of an answer may come later than the answer.
        bar.end = bar.end if bar.end is not None else at
        bar.state, bar.reason = str(e.get("state")), e.get("reason")
    elif kind == "stopped":
        stop = {k: e.get(k) for k in ("outcome", "detail", "all_stopped")}
        bar.stop = {**stop, "at": at}


class _Rows:
    """The lines of the picture: one for each agent, below whoever asked it."""

    def __init__(self, by_task: dict[_Task, list[_Run]], tasks: dict[_Task, _Bar]) -> None:
        self._by_task = by_task
        self._tasks = tasks
        self._rows: dict[tuple[Any, ...], dict[str, Any]] = {}
        self._drawn: set[int] = set()
        self.bars: list[_Bar] = []
        self.parts: set[tuple[str, _Task]] = set()
        """The runs and tasks that are in the picture."""

    def add_run(self, run: _Run, path: tuple[Any, ...], depth: int) -> None:
        if id(run) in self._drawn:  # a loop of task ids
            return
        self._drawn.add(id(run))
        self.parts.add(("run", run.id))
        for bar in run.bars:
            self.add_bar(bar, path, depth, bar.peer_task)

    def add_bar(self, bar: _Bar, path: tuple[Any, ...], depth: int, task: _Task | None) -> None:
        path = (*path, bar.key)
        row = self._rows.setdefault(
            path,
            {
                "path": path,
                "depth": depth,
                "agent": bar.agent,
                "trade": bar.trade,
                "watched": False,
                "bars": [],
            },
        )
        row["watched"] = row["watched"] or (task is not None and task in self._tasks)
        row["bars"].append(_drawn(bar))
        self.bars.append(bar)
        if task:
            self.parts.add(("task", task))
        for run in self._by_task.get(task, []) if task else []:
            self.add_run(run, path, depth + 1)

    def in_order(self) -> list[dict[str, Any]]:
        """Each agent, followed by the ones it asked."""
        first = {path: n for n, path in enumerate(self._rows)}
        order = sorted(self._rows, key=lambda p: [first.get(p[: i + 1], 0) for i in range(len(p))])
        rows = [self._rows[path] for path in order]
        return [{k: v for k, v in row.items() if k != "path"} for row in rows]


def _drawn(bar: _Bar) -> dict[str, Any]:
    return {
        **bar.info,
        "id": bar.id,
        "start": bar.start,
        "end": bar.end,
        "state": bar.state,
        "reason": bar.reason,
        "stop": bar.stop,
        "askedAgain": bar.asked_again and bar.state == "answered",
    }


def _job(
    key: str,
    runs: list[_Run],
    received: list[tuple[_Task, _Bar]],
    by_task: dict[_Task, list[_Run]],
    tasks: dict[_Task, _Bar],
    now: float,
) -> tuple[dict[str, Any], set[tuple[str, _Task]]]:
    rows = _Rows(by_task, tasks)
    for run in runs:
        rows.add_run(run, (), 0)
    for task_id, bar in received:
        rows.add_bar(bar, (), 0, task_id)

    start = min(bar.start for bar in rows.bars) if rows.bars else runs[0].start
    if runs:
        open_now = any(run.end is None for run in runs)
        ends = [run.end for run in runs if run.end is not None]
    else:
        open_now = any(bar.end is None for bar in rows.bars)
        ends = [bar.end for bar in rows.bars if bar.end is not None]
    ends += [bar.end for bar in rows.bars if bar.end is not None and not open_now]
    last = runs[-1] if runs else None
    rounds: dict[int, float] = {}
    for bar in last.bars if last else []:
        rounds.setdefault(bar.info["round"], bar.start)
    job = {
        "id": key,
        "by": last.agent if last else UNKNOWN_CALLER,
        "start": start,
        "end": None if open_now else max(ends, default=start),
        "complete": last.complete if last and not open_now else None,
        "how": last.how if last and not open_now else None,
        "headline": _headline(last, rows.bars, open_now, now),
        "rounds": [{"round": n, "at": at} for n, at in rounds.items()],
        "asked": len(rows.bars),
        "missing": last.missing if last else [],
        "rows": rows.in_order(),
    }
    return job, rows.parts


def _headline(run: _Run | None, bars: list[_Bar], open_now: bool, now: float) -> str:
    """What a person wants to know first."""
    if not open_now:
        if run is None:
            return "Every request you can see has ended."
        parts = [_HOW.get(run.how or "", "Ended.")]
        newest = {bar.key: bar for bar in run.bars}.values()
        if run.how in ("settled", "not-complete") and not run.complete:
            without = [bar.agent for bar in newest if bar.state not in ("answered", "withdrawn")]
            who = f"No usable answer from {_names(without)}." if without else ""
            parts = ["Finished, but not complete.", who]
            if n := run.open_needs:
                needs = "1 need does" if n == 1 else f"{n} needs do"
                parts.append(f"{needs} not have exactly one company to do the work.")
        elif run.how == "out-of-time":
            late = [bar.agent for bar in newest if bar.state == "late"]
            parts.append(f"{_names(late)} did not answer." if late else "")
        elif run.how == "canceled":
            stopped = [bar.agent for bar in newest if bar.state == "canceled"]
            parts.append(f"{_names(stopped)} stopped." if stopped else "")
        running = [bar.agent for bar in bars if bar.state == "could-not-stop"]
        parts.append(f"Could not stop {_names(running)}." if running else "")
        return " ".join(part for part in parts if part)
    open_bars = [bar for bar in (run.bars if run else bars) if bar.end is None]
    if not open_bars:
        return "Deciding what to ask next."
    person = [bar.agent for bar in open_bars if bar.state == "waiting-for-approval"]
    others = [bar.agent for bar in open_bars if bar.state != "waiting-for-approval"]
    parts = [f"Waiting for {_names(others)}."] if others else []
    if person:
        parts.append(f"Waiting for a person to approve at {_names(person)}.")
    limits = [bar.info["deadline"] for bar in open_bars if bar.info["deadline"]]
    if limits:
        left = max(0, round(min(limits) - now))
        parts.append(f"{left} s left." if left < 90 else f"{round(left / 60)} min left.")
    else:
        parts.append("There is no deadline, so this waits as long as it takes.")
    return " ".join(parts)


def _names(names: list[str]) -> str:
    unique = list(dict.fromkeys(names))
    if len(unique) > 3:
        return f"{', '.join(unique[:2])} and {len(unique) - 2} others"
    return " and ".join([", ".join(unique[:-1]), unique[-1]] if len(unique) > 1 else unique)
