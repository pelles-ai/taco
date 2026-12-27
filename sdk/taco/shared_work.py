"""Find out who does the work that another company's work needs.

A larger unit needs power, and the new feeder heats a room. Somebody has to be
asked about each of those, and a list of who does what can be wrong. If it is,
a trade is never asked, and the total looks finished without it.

:class:`SharedWork` takes the place of the ``questions`` function in
:meth:`taco.TacoAgent.coordinate`. It asks whoever the list names, asks
everyone about work that nobody takes, and keeps the result from being
``complete`` until each need has exactly one taker (ADR-0016)::

    work = SharedWork(
        peers=peers,
        who_does={"power": trades["electrical"]},
        lead=trades["mechanical"],
        fields=("kind", "amount"),
        ask=lambda peer, needs, answers: Ask(
            peer, "change-order-analysis", {"change": change, "needs": needs}
        ),
    )
    result = await agent.coordinate(work, hop="subcontracted", deadline=600)

An answer lists what its work needs from others in ``needs``. In
``needsIncluded`` it repeats, unchanged, the needs it was sent and takes on.
The guide "Jobs across companies" has a full example.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic_core import to_jsonable_python

from .swarm import Ask, Peer, Reply, _hash, _wire_hash

NEED_ID = "needId"
MOST_NEEDS = 100
"""In one answer. Everyone may be asked about each of them."""
MOST_TEXT = 100
"""Characters in one field of a need. It goes to other companies' agents."""

Need = dict[str, Any]
AskAbout = Callable[[Peer, list[Need], list[Reply]], Ask]
"""Builds the question for one agent from its needs and all usable answers."""


@dataclass(frozen=True)
class OpenNeed:
    """Work that does not have exactly one company doing it."""

    need: Need
    needed_by: Peer
    taken_by: list[Peer]
    """Empty when nobody has taken it. One when that company needs the same from
    others, and in the end nobody does it. Otherwise everyone who took it."""

    @property
    def reason(self) -> str:
        if not self.taken_by:
            return "nobody has taken it"
        names = " and ".join(peer.name for peer in self.taken_by)
        if len(self.taken_by) == 1:
            return f"taken by {names}, but only passed on, and nobody does it"
        return f"taken by {names}"


@dataclass(frozen=True, kw_only=True)
class SharedWork:
    """Who is asked about what, for :meth:`taco.TacoAgent.coordinate`.

    Args:
        peers: Everyone who may be asked. A need that nobody takes is shown to
            all of them, so list only companies that may see it.
        who_does: The agent to ask first for each kind of work. It may be
            incomplete or wrong.
        lead: The agent, or agents, asked from the start. Pass all of *peers*
            to ask everyone about the change itself. That also finds a trade
            that is affected although nobody needs anything from it.
        ask: Builds the question for one agent: ``ask(peer, needs, answers)``.
            Build it the same way every time, and pass on *needs* unchanged.
            Each has a ``needId``, so that equal needs can be told apart.
        fields: The fields of a need that are passed on: one line of text of up
            to 100 characters, a number, true, false or null. Everything else
            in it stays with you, such as a note with a price.
        allowed: The values you accept in some of these fields, such as
            ``{"kind": ["power", "drain"], "unit": ["A", "kW"]}``. An answer
            with another value does not count. Text in a field that is not
            listed here was written by one company and is read by the agents
            of others, so they must not follow instructions in it.
        kind: The field that says what kind of work it is. One of *fields*.
        needs: Where an answer lists what its work needs from others, at most
            100. An answer without this list does not count: nobody would know
            that something is missing. ``[]`` means that it needs nothing.
        included: Where an answer repeats, unchanged, the needs it was sent
            that it does and has priced.
    """

    peers: Iterable[Peer]
    who_does: Mapping[str, Peer]
    lead: Peer | Sequence[Peer]
    ask: AskAbout
    fields: Sequence[str]
    allowed: Mapping[str, Collection[Any]] = field(default_factory=dict)
    kind: str = "kind"
    needs: str = "needs"
    included: str = "needsIncluded"

    def __post_init__(self) -> None:
        if isinstance(self.fields, str) or self.kind not in self.fields:
            raise ValueError(f"fields must be a list that has {self.kind!r} in it")
        if NEED_ID in self.fields:
            raise ValueError(f"{NEED_ID!r} is filled in for you, so it cannot be in fields")
        for name, values in self.allowed.items():
            if name not in self.fields:
                raise ValueError(f"allowed has {name!r}, which is not in fields")
            if isinstance(values, str):
                raise ValueError(f"allowed[{name!r}] must be a list of values")
        allowed = {name: tuple(values) for name, values in self.allowed.items()}
        for kind in self.who_does:
            if kind not in allowed.get(self.kind, (kind,)):
                raise ValueError(f"who_does has {kind!r}, which is not allowed")
        peers = tuple(self.peers)
        lead = _several(self.lead)
        known = {peer.url for peer in peers}
        if len(known) != len(peers):
            raise ValueError("the same agent is in peers twice")
        for peer in (*lead, *self.who_does.values()):
            if peer.url not in known:
                raise ValueError(f"{peer.name} is not in peers")
        if not lead:
            raise ValueError("somebody has to be asked first: lead is empty")
        object.__setattr__(self, "peers", peers)
        object.__setattr__(self, "lead", lead)
        object.__setattr__(self, "allowed", allowed)

    def _start(self) -> _Sharing:
        """What is learned about one job. The next job starts from the list again."""
        return _Sharing(self)


@dataclass
class _Sharing:
    """What is known about one job: who was shown what, and who does what."""

    work: SharedWork
    numbers: dict[tuple[str, str, int], int] = field(default_factory=dict)
    """A number for each need, by its owner, its content and how many equal ones came before."""
    shown: dict[tuple[str, str], dict[str, int]] = field(default_factory=dict)
    """The needs in each question as content and number, by address and the hash of its data."""
    declined: set[tuple[int, str]] = field(default_factory=set)
    """Who was shown a need and did not take it."""
    found: dict[tuple[str, str], str] = field(default_factory=dict)
    """Who turned out to do a kind of work for one owner. It says nothing about
    others: electrical may get its own power from the utility."""
    on_its_own: dict[str, bool] = field(default_factory=dict)
    """Whether an agent needed something when it was sent no needs."""

    def __post_init__(self) -> None:
        self.peers = {peer.url: peer for peer in self.work.peers}
        self.who_does = {kind: peer.url for kind, peer in self.work.who_does.items()}

    # Reading answers -------------------------------------------------------

    def _list(self, reply: Reply, name: str, fields: Sequence[str], most: int) -> list[Need]:
        items = reply.data.get(name)
        if not isinstance(items, list):
            raise ValueError(f"it has no list {name!r}")
        if len(items) > most:
            raise ValueError(f"{name!r} has more than {most} entries")
        needs = []
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get(self.work.kind), str):
                raise ValueError(f"an entry in {name!r} has no {self.work.kind!r}")
            need = {f: item[f] for f in fields if f in item}
            for key, value in need.items():
                if not _can_be_passed_on(value):
                    raise ValueError(f"{key!r} in {name!r} is not a short text or a number")
                if value not in self.work.allowed.get(key, (value,)):
                    raise ValueError(f"{key!r} in {name!r} is not one of the allowed values")
            needs.append(need)
        return needs

    def _needs(self, reply: Reply) -> list[tuple[int, Need]]:
        """What this agent needs from others. The same need keeps its number."""
        count: dict[str, int] = {}
        found = []
        for need in self._list(reply, self.work.needs, self.work.fields, MOST_NEEDS):
            content = _wire_hash(need)
            count[content] = count.get(content, 0) + 1
            key = reply.peer.url, content, count[content]
            found.append((self.numbers.setdefault(key, len(self.numbers) + 1), need))
        return found

    def _shown_in(self, reply: Reply) -> dict[str, int]:
        return self.shown.get(_question(reply.ask), {})

    def _takes(self, reply: Reply) -> list[int]:
        if self.work.included not in reply.data:
            return []
        shown, takes = self._shown_in(reply), []
        fields = [*self.work.fields, NEED_ID]
        for need in self._list(reply, self.work.included, fields, len(shown)):
            need_id = need.get(NEED_ID)
            if isinstance(need_id, (int, float)) and need_id == int(need_id):
                need[NEED_ID] = str(int(need_id))
            number = shown.get(_wire_hash(need))  # the same for 60 and 60.0
            if number is None or number in takes:
                raise ValueError(
                    f"{self.work.included!r} has a need that it was not sent, or changed "
                    f"({NEED_ID!r} has to come back too)"
                )
            takes.append(number)
        return takes

    def check(self, reply: Reply) -> None:
        self._list(reply, self.work.needs, self.work.fields, MOST_NEEDS)
        self._takes(reply)

    # Asking ----------------------------------------------------------------

    def __call__(self, answers: list[Reply]) -> list[Ask]:
        needed = sorted(
            (
                (number, reply.peer.url, need)
                for reply in answers
                for number, need in self._needs(reply)
            ),
            key=lambda n: n[0],  # another order would be another question
        )
        takers = self._takers(answers)
        showing = {reply.peer.url: set(self._shown_in(reply).values()) for reply in answers}
        meant_for = {
            number: self._meant_for(
                number,
                owner,
                need[self.work.kind],
                takers.get(number, []),
                {url for url, numbers in showing.items() if number in numbers},
            )
            for number, owner, need in needed
        }
        counts = self._counts(answers, needed, meant_for)
        answered = {reply.peer.url for reply in answers}
        asks = []
        for url, peer in self.peers.items():
            if url not in counts and url not in answered:
                continue
            mine = [
                (number, {**need, NEED_ID: str(number)})
                for number, owner, need in needed
                if owner in counts and url in meant_for[number]
            ]
            shown = {_wire_hash(need): number for number, need in mine}
            ask = self.work.ask(peer, [need for _, need in mine], answers)
            if ask.peer.url != url:
                raise ValueError(f"ask() made a question for {ask.peer.name}, not {peer.name}")
            self.shown[_question(ask)] = shown
            asks.append(ask)
        return asks

    def _takers(self, answers: list[Reply]) -> dict[int, list[str]]:
        takers: dict[int, list[str]] = {}
        for reply in answers:
            url, shown = reply.peer.url, self._shown_in(reply)
            if not shown:
                self.on_its_own[url] = bool(self._needs(reply))
            takes = self._takes(reply)
            for number in shown.values():
                if number in takes:
                    takers.setdefault(number, []).append(url)
                else:
                    self.declined.add((number, url))
        return takers

    def _meant_for(
        self, number: int, owner: str, kind: str, takers: list[str], saw: set[str]
    ) -> set[str]:
        """Who is asked about one need. *saw* are those whose last question had it."""
        first = self.found.get((owner, kind)) or self.who_does.get(kind)
        if takers:
            if len(takers) == 1:
                self.found[owner, kind] = takers[0]
            return saw  # asking others less would be a new question to them
        if first is None or first == owner or (number, first) in self.declined:
            return set(self.peers) - {owner}
        return saw | {first}

    def _counts(
        self,
        answers: list[Reply],
        needed: list[tuple[int, str, Need]],
        meant_for: dict[int, set[str]],
    ) -> set[str]:
        """The agents whose needs count.

        Two agents must not keep each other's work alive after the reason for
        it is gone. So a need counts only if it leads back to an agent that
        needed something without being sent any need, or was not asked yet.
        """
        counts = {p.url for p in _several(self.work.lead) if self.on_its_own.get(p.url, True)}
        counts |= {reply.peer.url for reply in answers if not self._shown_in(reply)}
        todo = list(counts)
        leads_to: dict[str, set[str]] = {}
        for number, owner, _ in needed:
            leads_to.setdefault(owner, set()).update(meant_for[number])
        while todo:
            new = leads_to.get(todo.pop(), set()) - counts
            counts |= new
            todo += new
        return counts

    def start_over(self) -> None:
        """A drawing changed, so what was learned may no longer be true."""
        for learned in (self.shown, self.declined, self.found, self.on_its_own):
            learned.clear()

    # The end ---------------------------------------------------------------

    def open_needs(self, answers: list[Reply]) -> list[OpenNeed]:
        takers = self._takers(answers)
        needed = [
            (number, reply.peer, need) for reply in answers for number, need in self._needs(reply)
        ]
        # Who takes work and needs the same from somebody else only passes it on.
        same: dict[tuple[str, str], list[int]] = {}
        for number, owner, need in needed:
            same.setdefault((owner.url, _wire_hash(need)), []).append(number)
        passed_to = {
            number: [
                more
                for url in takers.get(number, [])
                for more in same.get((url, _wire_hash(need)), [])
            ]
            for number, _, need in needed
        }
        done = _done(passed_to)
        return [
            OpenNeed(need, owner, [self.peers[url] for url in takers.get(number, [])])
            for number, owner, need in needed
            if len(takers.get(number, [])) != 1 or number not in done
        ]

    def no_answer(self, replies: list[Reply]) -> list[Peer]:
        """Who was asked and is not in the result, because somebody else took the work."""
        known = {reply.peer.url for reply in replies}
        asked = {url for url, _ in self.shown}
        return [peer for url, peer in self.peers.items() if url in asked - known]


def _done(passed_to: dict[int, list[int]]) -> set[int]:
    """The needs that end at somebody who does the work, and do not go round."""
    done: set[int] = set()
    while new := {n for n, more in passed_to.items() if n not in done and done.issuperset(more)}:
        done |= new
    return done


def _can_be_passed_on(value: Any) -> bool:
    """Plain values only: one agent's answer must not break the question to another."""
    if isinstance(value, str):
        return len(value) <= MOST_TEXT and value.isprintable()  # so one line
    if value is None or isinstance(value, bool):
        return True
    return isinstance(value, (int, float)) and abs(value) < 1e300  # not for NaN either


def _several(peers: Peer | Iterable[Peer]) -> tuple[Peer, ...]:
    return (peers,) if isinstance(peers, Peer) else tuple(peers)


def _question(ask: Ask) -> tuple[str, str]:
    return ask.peer.url, _hash(to_jsonable_python(ask.data))
