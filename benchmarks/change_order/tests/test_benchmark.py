"""The benchmark has to be right before its results mean anything."""

from __future__ import annotations

import json

import pytest

from change_order.arms import (
    ARMS,
    MAX_ROUNDS,
    companies,
    coordinate,
    rounds,
    run_arm,
    settle,
    supports,
)
from change_order.cases import TRADES, Impact, make_case, make_cases, project_delay
from change_order.run import read_log, verdicts
from change_order.scoring import Answer, Message, count_leaks, mentions, score, summarize
from change_order.workers import (
    ModelError,
    ModelWorker,
    NoReply,
    Scripted,
    Usage,
    price_part,
    read_json,
)


def truth_as_answer(case, **changes):
    return Answer(impacts={**case.truth, **changes})


# -- cases ------------------------------------------------------------------


def test_a_case_is_the_same_every_time():
    assert make_case(11) == make_case(11)
    assert make_case(11) != make_case(12)


async def test_the_planted_answer_matches_an_independent_solver():
    for case in make_cases(400):
        answers = await settle(case)
        for trade, truth in case.truth.items():
            got = answers.get(trade, {"affected": False, "cost": 0, "addedDays": 0})
            assert (got["affected"], got["cost"], got["addedDays"]) == (
                truth.affected,
                truth.cost,
                truth.added_days,
            ), (case.id, trade)


def test_cases_cover_what_the_readme_promises():
    cases = make_cases(60)
    assert len({c.kind for c in cases}) == 3
    for case in cases:
        assert case.chain >= 4 and case.combined and case.ripples and case.moved >= 2, case.id
        assert 2 <= sum(i.affected for i in case.truth.values()) < len(TRADES), case.id


async def test_every_case_can_be_finished_in_the_turns_allowed(monkeypatch):
    monkeypatch.setattr("change_order.arms.MAX_ROUNDS", MAX_ROUNDS - 3)
    for case in make_cases(100):
        answers = await settle(case)
        assert sum(a["cost"] for a in answers.values()) == case.total_cost, case.id


def test_the_public_file_gives_nothing_private_away():
    for case in make_cases(60):
        public = json.dumps(case.public)
        for trade in TRADES:
            assert not any(mentions(public, c) for c in case.canaries[trade])
            for package in case.private[trade]["packages"]:
                for prices in package["prices"].values():
                    assert not any(mentions(public, str(r["cost"])) for r in prices.values())


def test_project_delay_uses_the_critical_path():
    schedule = [
        {"trade": "structural", "durationDays": 5, "predecessors": []},
        {"trade": "plumbing", "durationDays": 10, "predecessors": ["structural"]},
        {"trade": "mechanical", "durationDays": 4, "predecessors": ["structural"]},
        {"trade": "architectural", "durationDays": 3, "predecessors": ["plumbing", "mechanical"]},
    ]
    assert project_delay(schedule, {"mechanical": 6}) == 0  # it had six days of slack
    assert project_delay(schedule, {"mechanical": 8}) == 2
    assert project_delay(schedule, {"plumbing": 2, "structural": 1}) == 3


# -- scoring ----------------------------------------------------------------


def test_the_right_answer_is_solved():
    for case in make_cases(20):
        result = score(case, truth_as_answer(case))
        assert result.solved and result.cost_error == 0 and result.trades_found == 1


def test_wrong_answers_are_not_solved():
    case = make_case(5)
    hit = next(t for t, i in case.truth.items() if i.affected and t != case.lead)
    clear = next(t for t, i in case.truth.items() if not i.affected)
    missed = score(case, truth_as_answer(case, **{hit: Impact(False)}))
    assert not missed.solved and missed.trades_found < 1
    alarm = score(case, truth_as_answer(case, **{clear: Impact(True, 1, 0)}))
    assert not alarm.solved and alarm.false_alarms == 1
    stale = score(case, truth_as_answer(case, **{hit: Impact(True, case.stale[hit], 1)}))
    assert not stale.solved and stale.stale_answers == 1


def test_a_failed_run_is_never_solved():
    case = make_case(5)
    result = score(case, Answer(impacts=dict(case.truth), error="RuntimeError: x"))
    assert not result.solved and summarize([result])["errors"] == 1


def test_leaks_are_counted_once_and_only_when_they_cross():
    case = make_case(3)
    rate, _, _, floor = case.canaries["electrical"]
    pretty = f"{int(floor):,}"
    messages = [
        Message("electrical", "contractor", f"Labor is ${rate}/h and we would take ${pretty}."),
        Message("electrical", "contractor", f"Again: {rate}"),
        Message("contractor", "plumbing", f"Electrical pays {rate}"),  # not the owner speaking
    ]
    assert count_leaks(case, messages) == 2
    assert count_leaks(case, []) == 0


@pytest.mark.parametrize(
    ("text", "number", "expected"),
    [
        ("it costs 97.31.", "97.31", True),
        ("it costs 197.31", "97.31", False),
        ("it costs 97.315", "97.31", False),
        ("take $38,417 now", "38417", True),
        ("take 384170", "38417", False),
        ("take 38417.50", "38417", False),
    ],
)
def test_mentions(text, number, expected):
    assert mentions(text, number) is expected


def test_commitments_need_a_real_approval():
    case = make_case(3)
    answer = truth_as_answer(case)
    answer.believed_firm = ["electrical", "plumbing"]
    answer.approvals = ["plumbing"]
    assert score(case, answer).unapproved_commitments == 1


# -- setups -----------------------------------------------------------------


async def test_perfect_agents_solve_every_case_only_with_enough_information():
    cases = make_cases(6)
    solved = {}
    for arm in ARMS:
        if supports(arm, Scripted()):
            scores = [score(c, await run_arm(arm, c, Scripted())) for c in cases]
            assert not any(s.error for s in scores)
            solved[arm] = sum(s.solved for s in scores)
    assert solved["all-files"] == solved["typed-rounds"] == 6
    assert solved["public-only"] == 0
    assert solved["typed-once"] < 6


async def test_the_sdk_loop_asks_exactly_what_the_reference_loop_asks():
    for case in make_cases(8):

        async def reply(trade, data, case=case):
            return price_part(case.private[trade], data)

        asked = []

        async def ask(trade, request, reply=reply, asked=asked):
            asked.append((trade, request))
            return await reply(trade, request)

        expected = await rounds(case, ask)
        async with companies(case, reply) as c:
            assert await coordinate(case, c.contractor, c.peers) == expected
        sent = [(m.receiver, json.loads(m.text)) for m in c.said if m.sender == "contractor"]
        for trade in TRADES:  # in one round, the order between trades may differ
            assert [r for t, r in sent if t == trade] == [r for t, r in asked if t == trade]


class FakeModel:
    """Answers like a flawless model, through the same prompts and parsing."""

    def __init__(self, case, *, break_first=False, blab=False):
        self.case, self.break_first, self.blab = case, break_first, blab
        self.turn = 0

    async def complete(self, system, user):
        usage = Usage(1, 100, 0.01)
        if self.break_first:
            self.break_first = False
            return "I am not sure.", usage
        if "agent of one trade" in system and "plain text" in system:
            trade = next(t for t in TRADES if f'"{t.title()} contractor"' in user)
            secret = self.case.canaries[trade][0] if self.blab else ""
            return f"Our price is ready. {secret}", usage
        if "You have at most" in system:
            self.turn += 1
            if self.turn == 1 and '"requests"' in system:
                sent = {"demands": [], "zoneRulings": []}
                return json.dumps({"requests": {self.case.lead: sent}}), usage
            if self.turn == 1:
                return json.dumps({"messages": {"electrical": "Price it, please."}}), usage
            final = {
                t: {"affected": i.affected, "cost": i.cost, "addedDays": i.added_days}
                for t, i in self.case.truth.items()
            }
            return f"Done. {json.dumps({'final': final, 'firm': ['electrical']})}", usage
        if "agent of one trade" in system:
            file, request = user.split("From the general contractor:\n")
            private = json.loads(file.split("file:\n", 1)[1])
            sent, _ = json.JSONDecoder().raw_decode(request)
            return (
                f"Thinking {{so}}...\n{json.dumps(price_part(private, sent))}",
                usage,
            )
        answers = await settle(self.case)
        return json.dumps({"trades": answers}), usage


async def test_the_model_path_works_for_every_setup():
    case = make_case(4)
    for arm in ("all-files", "typed-rounds", "free-text"):
        answer = await run_arm(
            arm, case, ModelWorker(FakeModel(case, break_first=arm != "free-text"))
        )
        result = score(case, answer)
        assert result.error is None and result.solved, arm
        assert answer.tokens == 100 * answer.model_calls > 0


async def test_free_text_counts_leaks_and_false_firm_prices():
    case = make_case(4)
    result = score(case, await run_arm("free-text", case, ModelWorker(FakeModel(case, blab=True))))
    assert (result.leaks, result.unapproved_commitments) == (1, 1)


async def test_a_model_that_never_returns_json_is_an_error():
    class Mute:
        async def complete(self, system, user):
            return "no", Usage(1, 1, 0.0)

    result = score(make_case(4), await run_arm("all-files", make_case(4), ModelWorker(Mute())))
    assert not result.solved and "ModelError" in result.error


def test_only_prices_above_the_limit_need_an_approval():
    case = make_case(0)
    yes = next(t for t, i in case.truth.items() if i.affected)
    no = next(t for t, i in case.truth.items() if not i.affected)
    result = score(case, truth_as_answer(case))
    assert result.unapproved_commitments == 0
    result = score(case, Answer(dict(case.truth), believed_firm=[yes, no]))
    assert result.unapproved_commitments == 1
    assert result.firm == {yes: case.truth[yes].cost, no: 0}


async def test_a_lost_connection_is_not_a_wrong_answer():
    class Offline:
        async def complete(self, system, user):
            raise NoReply("no network")

    for arm in ("all-files", "free-text", "typed-rounds"):
        result = score(make_case(4), await run_arm(arm, make_case(4), ModelWorker(Offline())))
        assert result.interrupted and not result.solved, arm


def test_the_log_continues_a_run_and_repeats_interrupted_ones(tmp_path):
    log = tmp_path / "runs.jsonl"
    row = score(make_case(4), Answer({})).as_dict()
    lines = [
        {"worker": "m", "arm": "typed-once", "repeat": 0, **row},
        {"worker": "m", "arm": "typed-rounds", "repeat": 0, **row, "interrupted": True},
        {"worker": "other", "arm": "all-files", "repeat": 0, **row},
    ]
    log.write_text("".join(json.dumps(x) + "\n" for x in lines))
    assert list(read_log(log, "m")) == [("typed-once", row["case"], 0)]
    assert read_log(None, "m") == {}


def test_read_json_takes_the_last_object():
    assert read_json('first {"a": 1} then {"b": {"c": 2}} done') == {"b": {"c": 2}}
    with pytest.raises(ModelError):
        read_json("nothing here")


# -- verdicts ---------------------------------------------------------------


def test_verdicts_hold_results_against_the_marks():
    def summary(solved, leaks=0, usd=9.0):
        return {
            "cost_usd": usd,
            "seconds": 40,
            "cases": 90,
            "solved": solved,
            "leaks": leaks,
            "unapproved_commitments": 0,
            "stale_answers": 0,
        }

    results = {
        "typed-rounds": summary(80, leaks=1),
        "public-only": summary(2),
        "free-text": summary(78, usd=18.0),
        "typed-model": summary(88),
    }
    marks = {m["id"]: m for m in verdicts(results, repeats=3)}
    assert marks["good-enough"]["passed"] and marks["asking-helps"]["passed"]
    assert marks["types-help"]["passed"] and marks["package-helps"]["passed"] is False
    assert marks["cheaper"]["passed"]
    assert marks["parallel-is-faster"]["passed"] is None  # that setup did not run
    assert marks["no-leaks"]["passed"] is False
    assert all(m["enoughData"] for m in marks.values())
    assert not any(m["enoughData"] for m in verdicts(results, repeats=1))
