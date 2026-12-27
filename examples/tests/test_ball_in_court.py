"""The draft of ADR-0014: a trade that waits must not look like one that is broken."""

from __future__ import annotations

import asyncio
import signal
import sys
from datetime import datetime, timedelta, timezone

import pytest
from conftest import EXAMPLES_DIR
from taco import SWARM_EXTENSION_URI

sys.path.insert(0, str(EXAMPLES_DIR / "ball_in_court"))
import ball as court
import run as job

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
LATER = NOW + timedelta(hours=3)


@pytest.fixture(scope="module")
def runs():
    """All at the same time: each has its own ports, and most of it is waiting."""

    async def together():
        return await asyncio.gather(
            job.ask_everyone(),
            job.ask_everyone(speaks=False),
            job.ask_everyone(speaks="times"),
            job.ask_everyone(deadline=job.SUPPLIER_TAKES + job.OUR_PART + 3),
        )

    before = {number: signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)}
    results = asyncio.run(together())
    # Servers that stop in another order than they started leave a handler behind,
    # and with it every later event stream in this process would end at once.
    for number, handler in before.items():
        signal.signal(number, handler)
    return dict(zip(("in time", "quiet", "times", "patient"), results, strict=True))


def states(result):
    return {reply.peer.trade: reply.state for reply in result.replies}


def test_a_trade_that_waits_does_not_look_broken(runs):
    result, said, first_said, _, _ = runs["in time"]
    assert states(result)["mechanical"] == states(result)["plumbing"] == "late"
    assert said["mechanical"].who == "another company" and said["mechanical"].expected_by
    assert said["plumbing"] == court.Ball("them")
    assert said["structural"].who == "a person there"
    assert first_said["mechanical"] < job.DEADLINE / 2  # early enough to do something about it


def test_the_supplier_stays_unknown(runs):
    for _, _, _, wire, supplier_at in runs.values():
        assert "totalCostImpact" in wire  # it did record what came in
        assert not any(what in wire for what in (job.SUPPLIER, supplier_at, "61350"))


def test_nothing_is_said_unless_the_owner_allows_it(runs):
    result, said, _, wire, _ = runs["quiet"]
    assert said["mechanical"] == said["plumbing"] == court.Ball("them")
    assert "waitingFor" not in wire and "expectedBy" not in wire
    assert states(result) == states(runs["in time"][0])


def test_an_owner_can_share_only_the_time(runs):
    _, said, _, wire, _ = runs["times"]
    assert said["mechanical"].who == "them" and said["mechanical"].expected_by
    assert "waitingFor" not in wire


def test_with_enough_time_the_price_comes_when_it_was_expected(runs):
    result, said, *_ = runs["patient"]
    assert states(result)["mechanical"] == "answered"
    [ready] = [r.task.status.timestamp for r in result.answers if r.peer.trade == "mechanical"]
    assert datetime.fromisoformat(ready.replace("Z", "+00:00")) <= said["mechanical"].expected_by
    assert not result.complete  # plumbing is still broken


@pytest.mark.parametrize(
    ("state", "who"),
    [
        ("input-required", "you"),
        ("auth-required", "a person there"),
        ("working", "another company"),
        ("submitted", "another company"),
    ],
)
def test_the_state_comes_first(state, who):
    said = court.write(LATER, court.ANOTHER_COMPANY)
    assert court.read(state, said, NOW) == court.Ball(who, LATER)


def test_waiting_for_the_caller_without_stopping():
    said = court.write(LATER, court.YOU)
    assert court.read("working", said, NOW) == court.Ball("you", LATER)
    assert court.read("auth-required", said, NOW).who == "a person there"


@pytest.mark.parametrize("state", ["completed", "failed", "canceled", "rejected"])
def test_a_finished_task_waits_for_nobody(state):
    assert court.read(state, court.write(LATER, court.ANOTHER_COMPANY), NOW) is None


@pytest.mark.parametrize(
    "said",
    [
        None,
        {},
        {"expectedBy": NOW.isoformat()},  # over
        {"expectedBy": "2026-12-26T15:00:00"},  # no time zone
        {"expectedBy": "Tuesday"},
        {"expectedBy": 7},
        {"expectedBy": "9999-12-31T23:59:59-12:00"},
        {"waitingFor": "Hidden Valley Air Handlers"},
        {"waitingFor": ["another-company"]},
        "another-company",
    ],
)
def test_what_is_not_understood_is_left_out(said):
    assert court.read("working", {SWARM_EXTENSION_URI: said}, NOW) == court.Ball("them")


def test_a_time_needs_a_zone():
    with pytest.raises(ValueError, match="time zone"):
        court.write(datetime(2026, 12, 26, 15, 0))
