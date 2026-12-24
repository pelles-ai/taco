"""``TacoAgent.coordinate``: rounds of questions until the answers fit together."""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone

import pytest

from taco import (
    SWARM_EXTENSION_URI,
    Ask,
    Budget,
    Cost,
    JobLimitError,
    TokenLimit,
    current_job,
    get_all_stopped,
    make_artifact,
    make_data_part,
    with_basis,
)

from ._network import Network, answer, fine, slow, until


def trade(replies, calls=None):
    """An agent that looks its answer up by the needs it is asked about."""

    async def handler(task, data):
        if calls is not None:
            calls.append(data)
        return answer(**replies(data) if callable(replies) else replies)

    return handler


def chain(boss, lead="mech"):
    """Pass every need to the agent it names. Only the lead is asked without one."""

    def questions(answers):
        needs = [n for reply in answers for n in reply.data.get("needs", [])]
        asks = []
        for peer in boss.find_peers("price"):
            mine = [n["what"] for n in needs if n["from"] == peer.name]
            if mine or peer.name == lead:
                asks.append(Ask(peer, "price", {"needs": mine}))
        return asks

    return questions


def team(net, **handlers):
    for name, handler in handlers.items():
        net.add(name, handler)
    boss = net.add("boss", fine, peers=list(handlers), task_type="lead")
    net.connect()
    return boss


def states(result):
    return {r.peer.name: r.state for r in result.replies}


class TestRounds:
    async def test_a_chain_is_followed_and_only_changes_are_sent(self, net):
        calls = {n: [] for n in ("mech", "elec", "plumb", "paint")}

        def mech(data):
            return {"cost": 10, "needs": [{"from": "elec", "what": "20 kW"}]}

        def elec(data):
            return {"cost": 5, "needs": [{"from": "plumb", "what": "drain"}]}

        boss = team(
            net,
            mech=trade(mech, calls["mech"]),
            elec=trade(elec, calls["elec"]),
            plumb=trade({"cost": 2}, calls["plumb"]),
            paint=trade({"cost": 99}, calls["paint"]),
        )
        got = await boss.coordinate(chain(boss))
        assert got.complete and got.stopped == "settled"
        assert (got.rounds, got.requests) == (3, 3)
        assert {r.peer.name: r.data["cost"] for r in got.answers} == {
            "mech": 10,
            "elec": 5,
            "plumb": 2,
        }
        assert calls == {
            "mech": [{"needs": []}],
            "elec": [{"needs": ["20 kW"]}],
            "plumb": [{"needs": ["drain"]}],
            "paint": [],
        }

    async def test_a_need_that_comes_back_updates_the_first_answer(self, net):
        def mech(data):
            return {"cost": 10 + len(data["needs"]), "needs": [{"from": "elec", "what": "kW"}]}

        def elec(data):
            return {"cost": 5, "needs": [{"from": "mech", "what": "cooling"}]}

        boss = team(net, mech=trade(mech), elec=trade(elec))
        got = await boss.coordinate(chain(boss))
        assert got.complete and (got.rounds, got.requests) == (3, 3)
        assert {r.peer.name: r.data["cost"] for r in got.answers} == {"mech": 11, "elec": 5}

    async def test_one_round_asks_everyone_at_the_same_time(self, net):
        together = asyncio.Event()
        here = []

        async def meet(task, data):
            here.append(1)
            if len(here) == 3:
                together.set()
            await asyncio.wait_for(together.wait(), 3)
            return answer()

        boss = team(net, a=meet, b=meet, c=meet)
        got = await boss.coordinate(lambda _: net.asks("boss"))
        assert got.complete and got.rounds == 1

    async def test_a_withdrawn_question_takes_its_answer_along(self, net):
        """The price for work nobody needs any more must not stay in the total."""

        def mech(data):  # knowing about the feeder, it picks a unit without one
            return {
                "cost": 1,
                "needs": [{"from": "plumb" if data["needs"] else "elec", "what": "x"}],
            }

        elec = {"cost": 500, "needs": [{"from": "mech", "what": "cooling"}]}
        plumb = trade({"cost": 2, "needs": []})
        boss = team(net, mech=trade(mech), elec=trade(elec), plumb=plumb)
        base, heard, visible = chain(boss), [], []

        def questions(answers):
            visible.append([r.peer.name for r in answers])
            heard.extend(n["what"] for r in answers for n in r.data["needs"] if r.data["cost"] > 9)
            asks = base(answers)
            if heard:  # like a ruling, this stays once it is made
                asks[0] = Ask(asks[0].peer, "price", {"needs": heard[:1]})
            return asks

        got = await boss.coordinate(questions)
        assert got.complete and states(got) == {"mech": "answered", "plumb": "answered"}
        assert visible[-1] == ["mech", "plumb"]

    async def test_answers_that_rest_on_a_withdrawn_one_go_too(self, net):
        """mech stops needing elec, so the drain elec's room needed must go as well."""

        def mech(data):
            return {"cost": 1, "needs": [] if data["needs"] else [{"from": "elec", "what": "kW"}]}

        elec = {"cost": 50, "needs": [{"from": "plumb", "what": "drain"}]}
        boss = team(net, mech=trade(mech), elec=trade(elec), plumb=trade({"cost": 500}))
        base, told = chain(boss), []

        def questions(answers):
            told.extend(r for r in answers if r.peer.name == "elec")
            asks = [a for a in base(answers) if a.peer.name != "mech"]
            lead = Ask(boss.find_peers("price")[0], "price", {"needs": ["small"] if told else []})
            return [lead, *asks]

        got = await boss.coordinate(questions)
        assert got.complete and states(got) == {"mech": "answered"}

    async def test_answers_keep_their_order(self, net):
        """Otherwise a list built from them changes and is sent again."""
        calls = []

        def mech(data):
            return {"needs": [{"from": n, "what": f"m{n}"} for n in ("elec", "plumb")]}

        elec = {"needs": [{"from": "plumb", "what": "drain"}]}
        boss = team(net, elec=trade(elec), mech=trade(mech), plumb=trade({}, calls))
        got = await boss.coordinate(chain(boss), max_rounds=3)
        assert got.complete and (got.rounds, got.requests) == (3, 4)
        assert [c["needs"] for c in calls] == [["mplumb"], ["drain", "mplumb"]]

    async def test_random_jobs_only_complete_when_the_answers_fit(self, net):
        """Whatever agents answer: the final answers lead to the final questions."""
        ended = Counter()

        def pick(*seed):
            return int(hashlib.sha256(repr(seed).encode()).hexdigest(), 16)

        async def job(seed):
            small = Network(net.protocol)
            names = [f"a{i}" for i in range(2 + pick(seed) % 4)]
            for name in names:
                small.add(name, trade(lambda d, n=name: {"v": pick(seed, n, d["q"]) % 3}))
            boss = small.add("boss", fine, peers=names, task_type="lead")
            small.connect()
            peers = boss.find_peers("price")

            def questions(answers):
                known = {r.peer.name: r.data["v"] for r in answers}
                asks = []
                for i, peer in enumerate(peers):
                    seen = [known.get(n) for j, n in enumerate(names) if pick(seed, i, j) % 3 == 0]
                    if i == 0 or pick(seed, "ask", i, seen) % 3:
                        asks.append(Ask(peer, "price", {"q": pick(seed, i, seen) % 3}))
                return asks

            got = await boss.coordinate(questions)
            ended[got.stopped] += 1
            assert got.complete == (got.stopped == "settled")
            if got.complete:
                again = [(a.peer.name, a.data) for a in questions(got.answers)]
                assert again == [(r.peer.name, r.ask.data) for r in got.answers], seed
            await small.http.aclose()

        await asyncio.gather(*(job(seed) for seed in range(60)))
        assert ended["settled"] > 20 and ended["in-circles"] > 3

    async def test_all_rounds_share_one_reference(self, net):
        refs = []

        async def note(task, data):
            refs.append((current_job().job_ref, current_job().depth))
            return answer(n=data["n"])

        boss = team(net, a=note)
        peer = boss.find_peers("price")[0]

        def up_to_two(answers):
            return [Ask(peer, "price", {"n": min(2, answers[0].data["n"] + 1 if answers else 0)})]

        for hop in ("delegated", "subcontracted"):
            refs.clear()
            assert (await boss.coordinate(up_to_two, hop=hop)).complete
            assert len(refs) == 3 and len(set(refs)) == 1
        first = refs[0]
        await boss.coordinate(up_to_two)
        assert refs[-1] != first

    async def test_nothing_to_ask(self, net):
        got = await net.add("boss", fine).coordinate(lambda _: [])
        assert got.stopped == "settled" and (got.rounds, got.replies) == (0, [])
        assert not got.complete, "a total of nothing must not look finished"


class TestProblems:
    async def test_a_failed_agent_is_named_and_the_others_finish(self, net):
        calls = []

        async def crash(task, data):
            calls.append(data)
            raise RuntimeError("no")

        def mech(data):
            return {"needs": [{"from": n, "what": "x"} for n in ("broken", "elec")]}

        def elec(data):
            return {"needs": [{"from": "plumb", "what": "drain"}]}

        boss = team(net, mech=trade(mech), broken=crash, elec=trade(elec), plumb=trade({}))
        got = await boss.coordinate(chain(boss))
        assert got.stopped == "settled" and not got.complete
        assert [r.peer.name for r in got.not_usable] == ["broken"]
        assert [r.peer.name for r in got.answers] == ["mech", "elec", "plumb"]
        assert len(calls) == 1  # the same question is not repeated

    async def test_a_failed_second_answer_does_not_leave_the_first_one_standing(
        self,
        net,
    ):
        async def mech(task, data):
            if data["needs"]:
                raise RuntimeError("no")
            return answer(cost=10, needs=[{"from": "elec", "what": "kW"}])

        elec_calls = []
        elec = trade({"cost": 5, "needs": [{"from": "mech", "what": "cooling"}]}, elec_calls)
        boss = team(net, mech=mech, elec=elec)
        got = await boss.coordinate(chain(boss))
        assert states(got) == {"mech": "failed", "elec": "answered"} and not got.complete
        # elec's question rests on mech's last usable answer and was not withdrawn.
        assert len(elec_calls) == 1

    async def test_a_silent_agent_only_costs_one_round(self, net):
        def mech(data):
            return {"needs": [{"from": n, "what": "x"} for n in ("silent", "elec")]}

        def elec(data):
            return {"needs": [{"from": "plumb", "what": "drain"}]}

        boss = team(net, mech=trade(mech), silent=slow, elec=trade(elec), plumb=trade({}))
        started = time.monotonic()
        got = await boss.coordinate(chain(boss), round_deadline=1, deadline=20)
        assert time.monotonic() - started < 5
        assert states(got) == {
            "mech": "answered",
            "silent": "late",
            "elec": "answered",
            "plumb": "answered",
        }

    async def test_the_deadline_covers_all_rounds(self, net):
        async def count(task, data):
            await asyncio.sleep(0.2)
            return answer(n=data["n"] + 1)

        boss = team(net, a=count)
        peer = boss.find_peers("price")[0]
        started = time.monotonic()
        got = await boss.coordinate(
            lambda a: [Ask(peer, "price", {"n": a[0].data["n"] if a else 0})],
            deadline=1,
            max_rounds=100,
        )
        assert time.monotonic() - started < 3
        assert got.rounds >= 2 and got.stopped == "out-of-time"
        assert not got.complete and got.answers == []

    async def test_rounds_run_out(self, net):
        """Answers to outdated questions, and questions never asked, are not answers."""
        boss = team(net, a=trade(lambda d: {"n": d["n"] + 1}), b=fine)
        a, b = boss.find_peers("price")

        def questions(answers):
            n = next((r.data["n"] for r in answers if r.peer.name == "a"), 0)
            return [Ask(a, "price", {"n": n}), *([Ask(b, "price", {})] if n == 3 else [])]

        got = await boss.coordinate(questions, max_rounds=3)
        assert (got.stopped, got.rounds, got.requests) == ("out-of-rounds", 3, 3)
        assert states(got) == {"a": "out-of-date", "b": "not-asked"}
        assert got.answers == [] and not got.complete
        assert got.replies[0].data == {"n": 3}  # still there to look at

    async def test_going_in_circles_stops_early(self, net):
        calls = []
        boss = team(net, a=trade(lambda d: {"use": "north" if d["use"] == "south" else "south"}))
        peer = boss.find_peers("price")[0]

        def questions(answers):
            calls.append(1)
            return [Ask(peer, "price", {"use": answers[0].data["use"] if answers else "north"})]

        got = await boss.coordinate(questions, max_rounds=50)
        assert (got.stopped, got.rounds) == ("in-circles", 2)
        assert not got.complete and got.answers == []

    async def test_a_malformed_answer_fails_one_agent_not_the_job(self, net):
        def mech(data):
            return {"needs": [{"from": n, "what": "x"} for n in ("odd", "elec")]}

        boss = team(net, mech=trade(mech), odd=trade({"needs": "everything"}), elec=trade({}))
        questions = chain(boss)
        with pytest.raises(TypeError):
            await boss.coordinate(questions)
        got = await boss.coordinate(
            questions, check=lambda reply: [n["from"] for n in reply.data.get("needs", [])]
        )
        assert states(got) == {"mech": "answered", "odd": "failed", "elec": "answered"}
        assert "did not pass the check" in got.not_usable[0].reason and not got.complete

    async def test_text_that_is_not_valid_unicode(self, net):
        boss = team(net, a=fine)
        peer = boss.find_peers("price")[0]
        got = await boss.coordinate(lambda _: [Ask(peer, "price", {"note": "\ud800"})])
        assert got.stopped == "settled"  # answered or refused, but no crash

    async def test_what_questions_may_return(self, net):
        boss = team(net, a=fine)
        ask = Ask(boss.find_peers("price")[0], "price", {"due": date(2027, 1, 4)})
        assert (await boss.coordinate(lambda _: (a for a in [ask]))).complete

        async def wrong(answers):
            return [ask]

        with pytest.raises(TypeError, match="plain function"):
            await boss.coordinate(wrong)

    async def test_two_questions_for_one_agent_are_refused(self, net):
        boss = team(net, a=fine)
        peer = boss.find_peers("price")[0]
        with pytest.raises(ValueError, match="two asks"):
            await boss.coordinate(lambda _: [Ask(peer, "price", {"n": n}) for n in (1, 2)])

    @pytest.mark.parametrize("bad", [{"max_rounds": 0}, {"deadline": 0}, {"round_deadline": -1}])
    async def test_bad_arguments(self, net, bad):
        with pytest.raises(ValueError):
            await net.add("boss", fine).coordinate(lambda _: [], **bad)


class TestRevisions:
    async def test_a_new_drawing_asks_everyone_again(self, net):
        """Also the ones whose earlier answer looked fine when it came in."""
        current = {"M-201": "3"}
        seen = {"a": [], "b": []}

        def handler(name, revise):
            async def price(task, data):
                seen[name].append(current_job().basis["M-201"])
                if revise and current["M-201"] == "3":
                    current["M-201"] = "4"
                return answer(needs=[{"from": "b", "what": "x"}] if name == "a" else [])

            return price

        boss = team(net, a=handler("a", False), b=handler("b", True))
        got = await boss.coordinate(chain(boss, lead="a"), basis=lambda: current)
        assert got.complete and seen == {"a": ["3", "4"], "b": ["3", "4"]}
        assert all(r.source.basis == {"M-201": "4"} for r in got.answers)

    async def test_a_drawing_that_changes_back_is_not_a_circle(self, net):
        current = {"M-201": "3"}
        later = ["4", "3"]

        async def price(task, data):
            if later:
                current["M-201"] = later.pop(0)
            return answer()

        boss = team(net, a=price)
        got = await boss.coordinate(lambda _: net.asks("boss"), basis=lambda: current)
        assert got.complete and got.rounds == 3

    async def test_changed_and_changed_back_within_one_round(self, net):
        current = {"M-201": "3"}

        async def first(task, data):
            current["M-201"] = "4"
            return answer()

        async def second(task, data):
            await until(lambda: current["M-201"] == "4")
            await asyncio.sleep(0.3)
            current["M-201"] = "3"
            return answer()

        boss = team(net, a=first, b=second)
        got = await boss.coordinate(lambda _: net.asks("boss"), basis=lambda: current)
        assert got.complete and got.rounds == 1

    async def test_an_agent_that_only_has_the_old_drawing(self, net):
        async def old(task, data):
            return with_basis(make_artifact(parts=[make_data_part({})]), {"M-201": "3"})

        boss = team(net, a=old, b=fine)
        got = await boss.coordinate(lambda _: net.asks("boss"), basis={"M-201": "4"})
        assert states(got) == {"a": "out-of-date", "b": "answered"}
        assert got.rounds == 1 and not got.complete


class TestInsideAJob:
    async def test_the_budget_covers_all_rounds(self, net):
        ended = []

        async def middle(task, data):
            peer = net.agents["mid"].find_peers("price")[0]

            def questions(answers):
                n = answers[0].data["n"] if answers else 0
                return [Ask(peer, "price", {"n": n}, Budget(cost=Cost(amount=4)))]

            got = await net.agents["mid"].coordinate(questions)
            ended.append((got.stopped, got.rounds, "add up to more" in got.replies[0].reason))
            return answer()

        net.add("leaf", trade(lambda d: {"n": d["n"] + 1}))
        net.add("mid", middle, peers=["leaf"], task_type="middle")
        boss = net.add("boss", fine, peers=["mid"], task_type="lead")
        net.connect()
        peer = boss.find_peers("middle")[0]
        budget = Budget(cost=Cost(amount=10), tokens=None)
        assert (await boss.fan_out([Ask(peer, "middle", {}, budget)])).complete
        assert ended == [("out-of-budget", 2, True)]

    async def test_a_first_round_over_the_limits_is_an_error(self, net):
        raised = []

        async def middle(task, data):
            peer = net.agents["mid"].find_peers("price")[0]
            try:
                await net.agents["mid"].coordinate(lambda _: [Ask(peer, "price", {})])
            except JobLimitError as exc:
                raised.append(str(exc))
                raise

        net.add("leaf", fine)
        net.add("mid", middle, peers=["leaf"], task_type="middle")
        boss = net.add("boss", fine, peers=["mid"], task_type="lead")
        net.connect()
        peer = boss.find_peers("middle")[0]
        ask = Ask(peer, "middle", {}, Budget(tokens=TokenLimit(limit=5)))
        assert not (await boss.fan_out([ask])).complete and len(raised) == 1

    async def test_the_jobs_own_deadline_ends_the_rounds(self, net):
        ended = []

        async def count(task, data):
            await asyncio.sleep(0.1)
            return answer(n=data["n"] + 1)

        async def lead(task, data):
            peer = boss.find_peers("price")[0]
            got = await boss.coordinate(
                lambda a: [Ask(peer, "price", {"n": a[0].data["n"] if a else 0})],
                deadline=60,
                max_rounds=1000,
            )
            ended.append((got.complete, got.answers, got.stopped))
            return answer()

        net.add("leaf", count)
        boss = net.add("boss", lead, peers=["leaf"], task_type="lead")
        net.connect()
        end = datetime.now(timezone.utc) + timedelta(seconds=1)
        job = {"hop": "delegated", "jobRef": "j", "depth": 1, "maxDepth": 5}
        job["deadline"] = end.isoformat()
        await net.client("boss").send_message(
            "lead", {}, metadata={SWARM_EXTENSION_URI: {"job": job}}
        )
        assert ended == [(False, [], "out-of-time")]

    async def test_cancel_reaches_the_round_that_is_running(self, net):
        running = set()

        async def second(task, data):
            running.add("b")
            try:
                await asyncio.sleep(30)
            finally:
                running.discard("b")

        async def lead(task, data):
            await boss.coordinate(chain(boss, lead="a"))
            return answer()

        net.add("a", trade({"needs": [{"from": "b", "what": "x"}]}))
        net.add("b", second)
        boss = net.add("boss", lead, peers=["a", "b"], task_type="lead")
        net.connect()
        client = net.client("boss")
        task = await client.send_message("lead", {}, return_immediately=True)
        await until(lambda: running)
        assert get_all_stopped(await client.cancel_task(task.id)) is True
        await until(lambda: not running)
