"""A message board for one job, as an ordinary TACO agent. An experiment.

The contractor runs the board. When work of one company needs something, the
board shows *what* is needed. Every invited company reads it in its own time
and says which posts are its work. So nobody has to know beforehand whom to
ask.

What keeps it from being a group chat:

- **Only invited companies** can read or answer. Each has its own login.
- **A post has a kind, an amount and a unit** from a fixed list. It does not
  say who needs it, and no company's text reaches another company's agent.
- **Prices, days and zones go to the contractor only.**
- **Every post needs exactly one company that takes it.** A post nobody takes,
  or two companies take, keeps the job from being complete.
- **Silence is not "not affected".** The job is only complete when every
  invited company has answered the posts as they stand now.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import math
import secrets
import string
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from taco import (
    A2AServer,
    AuthContext,
    ConstructionAgentCard,
    TacoClient,
    current_auth,
    extract_structured_data,
    make_artifact,
    make_data_part,
)
from taco.auth import task_scope

READ, ANSWER = "read-board", "answer-board"
LONGEST_WAIT = 20.0
MOST_NEEDS = 50
"""From one company, so that nobody can flood the board."""


def post_number() -> str:
    """Random, and letters only: digits could look like somebody's price."""
    return "".join(secrets.choice(string.ascii_lowercase) for _ in range(10))


@dataclass(frozen=True)
class Post:
    id: str
    owner: str
    """Who needs it. Never shown."""
    kind: str
    value: float
    unit: str

    def shown(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "value": self.value, "unit": self.unit}


@dataclass
class Result:
    answers: dict[str, dict[str, Any]]
    not_looked: list[str]
    """Invited companies that have not answered the posts as they stand."""
    unclaimed: list[dict[str, Any]]
    contested: list[dict[str, Any]]

    @property
    def complete(self) -> bool:
        return not (self.not_looked or self.unclaimed or self.contested)


Private = Callable[[dict[str, dict[str, Any]]], Mapping[str, Any]]
"""From all answers, what each company is told in private."""


@dataclass
class Board:
    """The contractor's side.

    ``kinds`` maps each kind of need to its unit. ``invited`` maps a token to
    a company. ``private`` works out what one company alone is told, such as
    that it has to use another route.
    """

    notice: dict[str, Any]
    kinds: Mapping[str, str]
    invited: Mapping[str, str]
    private: Private = lambda _: {}
    answers: dict[str, dict[str, Any]] = field(default_factory=dict)
    takes: dict[str, set[str]] = field(default_factory=dict)
    answered: dict[str, str] = field(default_factory=dict)
    """The view each company answered last."""
    posts: list[Post] = field(default_factory=list)
    closed: bool = False
    reads: int = 0

    def __post_init__(self) -> None:
        self._ids: dict[tuple[str, str, int], str] = {}
        self._given: dict[str, set[str]] = {c: set() for c in self.invited.values()}
        self._changed = asyncio.Condition()
        self._told: Mapping[str, Any] = self.private({})

    def server(self, card: ConstructionAgentCard) -> A2AServer:
        async def verify(token: str) -> AuthContext | None:
            company = self.invited.get(token)
            scopes = frozenset({task_scope(READ), task_scope(ANSWER)})
            return AuthContext(company, scopes) if company else None

        server = A2AServer(card, token_verifier=verify)
        server.register_handler(READ, self._read)
        server.register_handler(ANSWER, self._answer)
        return server

    # What one company sees ------------------------------------------------

    def _view(self, company: str) -> dict[str, Any]:
        view = {
            "notice": self.notice,
            "posts": [p.shown() for p in self.posts if p.owner != company],
            "forYou": self._told.get(company),
        }
        text = json.dumps(view, sort_keys=True)
        return {**view, "view": hashlib.sha256(text.encode()).hexdigest()[:16]}

    async def _read(self, task: Any, data: dict[str, Any]) -> Any:
        company = _caller()
        wait = min(max(float(data.get("wait") or 0), 0), LONGEST_WAIT)
        self.reads += 1
        async with self._changed:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(
                    self._changed.wait_for(
                        lambda: self.closed or self._view(company)["view"] != data.get("view")
                    ),
                    wait,
                )
        view = self._view(company)
        self._given[company].add(view["view"])
        return _artifact({**view, "closed": self.closed})

    # What one company says --------------------------------------------------

    async def _answer(self, task: Any, data: dict[str, Any]) -> Any:
        company = _caller()
        if self.closed:
            raise ValueError("the board is closed")
        if data.get("view") not in self._given[company]:
            raise ValueError("say which view of the board you are answering")
        answer = data["answer"]
        needs = self._needs(company, answer)
        async with self._changed:
            self.answers[company] = answer
            self.takes[company] = set(data.get("takes") or ())
            self.answered[company] = data["view"]
            self.posts = sorted(
                [p for p in self.posts if p.owner != company] + needs,
                key=lambda p: (p.kind, p.id),
            )
            self._told = self.private(self.answers)
            self._changed.notify_all()
        return _artifact({"received": True})

    def _needs(self, company: str, answer: dict[str, Any]) -> list[Post]:
        """Check every need. Only what is in the list of kinds gets on the board."""
        posts, count = [], {}
        for need in (answer.get("demands") or []) if answer.get("affected") else []:
            kind, value = need.get("kind"), need.get("value")
            if kind not in self.kinds or need.get("unit") != self.kinds[kind]:
                raise ValueError("a need has a kind or a unit that is not in the list")
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ValueError("a need has an amount that is not a number")
            if not math.isfinite(value):
                raise ValueError("a need has an amount that is not a number")
            n = count[kind] = count.get(kind, 0) + 1
            # The same need keeps its number when its amount changes.
            post_id = self._ids.setdefault((company, kind, n), post_number())
            if len(posts) == MOST_NEEDS:
                raise ValueError(f"more than {MOST_NEEDS} needs")
            posts.append(Post(post_id, company, kind, value, self.kinds[kind]))
        return posts

    # The end ----------------------------------------------------------------

    def _not_looked(self) -> list[str]:
        return [c for c in self.invited.values() if self.answered.get(c) != self._view(c)["view"]]

    def result(self) -> Result:
        behind = self._not_looked()
        takers = {p.id: [c for c, ids in self.takes.items() if p.id in ids] for p in self.posts}
        return Result(
            answers=dict(self.answers),
            not_looked=behind,
            unclaimed=[p.shown() for p in self.posts if not takers[p.id]],
            contested=[
                {**p.shown(), "takenBy": takers[p.id]} for p in self.posts if len(takers[p.id]) > 1
            ],
        )

    async def settle(self, deadline: float) -> Result:
        """Wait until every invited company has answered what is on the board now."""
        async with self._changed:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(
                    self._changed.wait_for(lambda: not self._not_looked()), deadline
                )
            result = self.result()
            self.closed = True
            self._changed.notify_all()
        return result


def _caller() -> str:
    auth = current_auth()
    assert auth is not None  # the server refuses calls without a login
    return auth.subject


def _artifact(data: dict[str, Any]) -> Any:
    return make_artifact(parts=[make_data_part(data)], name="board")


# ---------------------------------------------------------------------------
# A company's side
# ---------------------------------------------------------------------------

Decide = Callable[[dict[str, Any]], Awaitable[tuple[list[str], dict[str, Any]]]]
"""From what the board shows: the posts that are my work, and my answer."""


async def follow(client: TacoClient, decide: Decide, *, wait: float = 10.0) -> None:
    """Read the board and answer it until it closes.

    The company needs no address of its own: it only calls the board.
    """
    seen = None
    while True:
        view = await _call(client, READ, {"view": seen, "wait": wait})
        if view["closed"]:
            return
        if view["view"] == seen:
            continue
        takes, answer = await decide(view)
        try:
            await _call(client, ANSWER, {"view": view["view"], "takes": takes, "answer": answer})
        except Refused:
            if (await _call(client, READ, {}))["closed"]:
                return
            raise
        seen = view["view"]


class Refused(RuntimeError):
    """The board did not accept a call."""


async def _call(client: TacoClient, task_type: str, data: dict[str, Any]) -> dict[str, Any]:
    task = await client.send_message(task_type, data)
    if task.status.state.value != "completed" or not task.artifacts:
        raise Refused(f"the board refused {task_type}: {task.status}")
    return extract_structured_data(task.artifacts[0].parts[0]) or {}
