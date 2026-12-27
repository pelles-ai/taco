"""Giving agents more time while they work, without starting anything again."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from taco import (
    SWARM_EXTENSION_URI,
    Ask,
    AuthContext,
    Deadline,
    InputRequired,
    RpcError,
    current_job,
    project_scope,
    request_approval,
    task_scope,
)
from taco.swarm import read_more_time

from ._network import answer, fine, slow, until


def takes(seconds, log, name="a"):
    """A handler that needs this long and writes down that it started and ended."""

    async def handler(task, data):
        log.append(f"{name} started")
        await asyncio.sleep(seconds)
        log.append(f"{name} done")
        return answer(price=100)

    return handler


def job(seconds, **fields):
    end = datetime.now(timezone.utc) + timedelta(seconds=seconds)
    link = {"hop": "subcontracted", "jobRef": "j", "depth": 1, "maxDepth": 5}
    return {SWARM_EXTENSION_URI: {"job": {**link, "deadline": end.isoformat(), **fields}}}


def more(deadline):
    value = deadline.isoformat() if isinstance(deadline, datetime) else deadline
    return {SWARM_EXTENSION_URI: {"moreTime": {"deadline": value}}}


async def in_background(work):
    running = asyncio.ensure_future(work)
    await asyncio.sleep(0.15)
    return running


class TestTheCaller:
    async def test_a_late_agent_gets_to_finish_what_it_started(self, net):
        log = []
        net.add("a", takes(0.7, log))
        boss = net.add("boss", fine, task_type="lead", peers=["a"])
        net.connect()
        limit = Deadline(0.4)
        first = limit.at
        running = await in_background(boss.fan_out(net.asks("boss"), deadline=limit))
        (told,) = await limit.extend(3)
        assert told.accepted and told.peer.name == "a" and told.detail is None
        assert told.deadline == limit.at == first + timedelta(seconds=3)
        assert (await running).complete
        assert log == ["a started", "a done"]

    async def test_without_more_time_it_is_late_as_before(self, net):
        log = []
        net.add("a", takes(0.7, log))
        boss = net.add("boss", fine, task_type="lead", peers=["a"])
        net.connect()
        got = await boss.fan_out(net.asks("boss"), deadline=Deadline(0.3))
        assert got.replies[0].state == "late"
        await asyncio.sleep(0.5)
        assert log == ["a started"]

    async def test_the_new_deadline_counts_too(self, net):
        net.add("a", slow)
        boss = net.add("boss", fine, task_type="lead", peers=["a"])
        net.connect()
        limit = Deadline(0.4)
        started = time.monotonic()
        running = await in_background(boss.fan_out(net.asks("boss"), deadline=limit))
        await limit.extend(0.5)
        assert (await running).replies[0].state == "late"
        assert 0.85 < time.monotonic() - started < 2

    async def test_more_than_once(self, net):
        net.add("a", takes(0.9, []))
        boss = net.add("boss", fine, task_type="lead", peers=["a"])
        net.connect()
        limit = Deadline(0.4)
        running = await in_background(boss.fan_out(net.asks("boss"), deadline=limit))
        both = await asyncio.gather(limit.extend(0.3), limit.extend(2))
        assert all(told.accepted for each in both for told in each)
        assert (await running).complete

    async def test_many_small_steps_do_not_flood_the_agent(self, net):
        net.add("a", takes(0.9, []))
        boss = net.add("boss", fine, task_type="lead", peers=["a"])
        net.connect()
        client = boss._client_pool["http://a"]
        send, sent = client.send_message, []

        async def count(*args, **options):
            sent.append(read_more_time(options["metadata"]))
            await asyncio.sleep(0.05)
            return await send(*args, **options)

        client.send_message = count
        limit = Deadline(0.5)
        running = await in_background(boss.fan_out(net.asks("boss"), deadline=limit))
        told = await asyncio.gather(*(limit.extend(0.1) for _ in range(50)))
        assert all(one.accepted and one.deadline == limit.at for (one,) in told)
        assert len(sent) <= 3 and sent[-1] == limit.at
        assert (await running).complete

    async def test_only_those_still_working_are_listed(self, net):
        net.add("quick", fine)
        net.add("a", takes(0.6, []))
        boss = net.add("boss", fine, task_type="lead", peers=["quick", "a"])
        net.connect()
        limit = Deadline(0.5)
        running = await in_background(boss.fan_out(net.asks("boss"), deadline=limit))
        assert [t.peer.name for t in await limit.extend(2)] == ["a"]
        assert (await running).complete

    async def test_a_person_gets_more_time_to_approve(self, net):
        async def quote(task, data):
            return await request_approval(answer(price=5))

        trade = net.add("trade", quote)
        boss = net.add("boss", fine, task_type="lead", peers=["trade"])
        net.connect()
        limit = Deadline(0.5)
        running = await in_background(boss.fan_out(net.asks("boss"), deadline=limit))
        assert (await limit.extend(3))[0].accepted
        await asyncio.sleep(0.6)
        trade.approve(trade.pending_approvals()[0].approval_id, person="P")
        assert (await running).answers[0].approval.person == "P"

    async def test_a_request_that_is_still_on_its_way(self, net):
        """It leaves with the old deadline, and hears of the new one right after."""
        seen = []

        async def look(task, data):
            await asyncio.sleep(0.5)
            seen.append(current_job().deadline)
            return answer()

        net.add("a", look)
        boss = net.add("boss", fine, task_type="lead", peers=["a"])
        net.connect()
        client = boss._client_pool["http://a"]
        send = client.send_message

        async def slowly(*args, **options):
            if options.get("task_id") is None:
                await asyncio.sleep(0.3)
            return await send(*args, **options)

        client.send_message = slowly
        limit = Deadline(0.5)
        running = await in_background(boss.fan_out(net.asks("boss"), deadline=limit))
        (told,) = await limit.extend(3)
        assert told.accepted and (await running).complete
        assert seen == [limit.at]

    async def test_too_late_and_nonsense(self, net):
        limit = Deadline(0.05)
        for bad in (0, -1, float("nan")):
            with pytest.raises(ValueError):
                await limit.extend(bad)
            with pytest.raises(ValueError):
                Deadline(bad)
        await asyncio.sleep(0.06)
        with pytest.raises(RuntimeError, match="already passed"):
            await limit.extend(5)
        net.add("a", slow)
        boss = net.add("boss", fine, task_type="lead", peers=["a"])
        net.connect()
        assert (await boss.fan_out(net.asks("boss"), deadline=limit)).replies[0].state == "late"

    async def test_nothing_is_left_behind(self, net):
        net.add("a", fine)
        boss = net.add("boss", fine, task_type="lead", peers=["a"])
        net.connect()
        limit = Deadline(5)
        await boss.fan_out(net.asks("boss"), deadline=limit)
        assert limit._clocks == [] and await limit.extend(1) == []


class TestWhoCannotBeTold:
    async def test_an_agent_that_does_not_know_how_is_never_sent_the_message(self, net):
        """It could take the message for a new request and start again."""
        log = []
        net.add("a", takes(0.7, log))
        boss = net.add("boss", fine, task_type="lead", peers=["a"])
        net.connect()
        asks = net.asks("boss")
        for extension in asks[0].peer.card.capabilities.extensions:
            extension.params = None
        sent = []
        client = boss._client_pool["http://a"]
        send = client.send_message

        async def spy(*args, **options):
            sent.append(options.get("task_id"))
            return await send(*args, **options)

        client.send_message = spy
        limit = Deadline(0.4)
        running = await in_background(boss.fan_out(asks, deadline=limit))
        (told,) = await limit.extend(3)
        assert not told.accepted and "does not know how" in told.detail
        assert told.deadline == limit.at - timedelta(seconds=3)
        assert (await running).complete  # we wait longer all the same
        assert sent == [None] and log == ["a started", "a done"]

    async def test_a_broken_line_is_tried_again(self, net):
        net.add("a", takes(0.9, []))
        boss = net.add("boss", fine, task_type="lead", peers=["a"])
        net.connect()
        client = boss._client_pool["http://a"]
        send, tries = client.send_message, []

        async def flaky(*args, **options):
            if options.get("task_id"):
                tries.append(1)
                if len(tries) == 1:
                    raise httpx.ConnectError("down")
            return await send(*args, **options)

        client.send_message = flaky
        limit = Deadline(0.4)
        running = await in_background(boss.fan_out(net.asks("boss"), deadline=limit))
        assert (await limit.extend(3))[0].accepted and len(tries) == 2
        assert (await running).complete

    async def test_an_agent_that_says_yes_without_confirming(self, net):
        net.add("a", takes(0.6, []))
        boss = net.add("boss", fine, task_type="lead", peers=["a"])
        net.connect()
        client = boss._client_pool["http://a"]
        send = client.send_message

        async def deaf(*args, **options):
            if options.get("task_id"):
                return await client.get_task(options["task_id"])
            return await send(*args, **options)

        client.send_message = deaf
        limit = Deadline(0.4)
        running = await in_background(boss.fan_out(net.asks("boss"), deadline=limit))
        (told,) = await limit.extend(3)
        assert not told.accepted and "did not confirm" in told.detail
        assert (await running).complete


class TestTheAgentsBelow:
    def three(self, net, supplier, **limits):
        async def trade(task, data):
            asks = net.asks("trade", "material")
            got = await net.agents["trade"].fan_out(asks, hop="subcontracted", **limits)
            return answer(supplier=got.replies[0].state)

        net.add("supplier", supplier, task_type="material")
        net.add("trade", trade, peers=["supplier"])
        boss = net.add("boss", fine, task_type="lead", peers=["trade"])
        net.connect()
        return boss

    async def test_a_supplier_two_companies_down_goes_on_too(self, net):
        log = []
        boss = self.three(net, takes(0.8, log, "supplier"))
        limit = Deadline(0.5)
        running = await in_background(boss.fan_out(net.asks("boss"), deadline=limit))
        assert [t.peer.name for t in await limit.extend(3)] == ["trade"]  # not the supplier
        (reply,) = (await running).answers
        assert reply.data == {"supplier": "answered"}
        assert log == ["supplier started", "supplier done"]

    async def test_a_deadline_the_trade_set_itself_stays(self, net):
        boss = self.three(net, slow, deadline=0.4)
        limit = Deadline(0.6)
        running = await in_background(boss.fan_out(net.asks("boss"), deadline=limit))
        await limit.extend(3)
        assert (await running).answers[0].data == {"supplier": "late"}

    async def test_the_limit_from_above_does_not_move(self, net):
        """An agent cannot give more time than it has itself."""
        found = []

        async def lead(task, data):
            limit = Deadline(0.6)
            boss = net.agents["boss"]
            running = await in_background(boss.fan_out(net.asks("boss"), deadline=limit))
            found.extend(await limit.extend(10))
            got = await running
            return answer(state=got.replies[0].state)

        net.add("a", slow)
        net.add("boss", lead, task_type="lead", peers=["a"])
        net.connect()
        started = time.monotonic()
        task = await net.client("boss").send_message("lead", {}, metadata=job(0.5))
        assert task.artifacts[0].parts[0].root.data == {"state": "late"}
        assert time.monotonic() - started < 2
        assert not found[0].accepted and "earlier limit" in found[0].detail

    async def test_as_far_as_the_limit_from_above(self, net):
        found = []

        async def lead(task, data):
            limit = Deadline(0.4)
            boss = net.agents["boss"]
            running = await in_background(boss.fan_out(net.asks("boss"), deadline=limit))
            found.extend(await limit.extend(100))
            found.append(current_job().deadline)
            return answer(complete=(await running).complete)

        net.add("a", takes(0.7, []))
        net.add("boss", lead, task_type="lead", peers=["a"])
        net.connect()
        task = await net.client("boss").send_message("lead", {}, metadata=job(3))
        assert task.artifacts[0].parts[0].root.data == {"complete": True}
        assert found[0].accepted and found[0].deadline == found[1]

    async def test_a_handler_sees_it_in_the_job_it_already_has(self, net):
        seen = []

        async def watch(task, data):
            mine = current_job()
            seen.append(mine.deadline)
            await asyncio.sleep(0.5)
            seen.append(mine.deadline)
            return answer()

        net.add("a", watch)
        boss = net.add("boss", fine, task_type="lead", peers=["a"])
        net.connect()
        limit = Deadline(0.4)
        running = await in_background(boss.fan_out(net.asks("boss"), deadline=limit))
        await limit.extend(3)
        await running
        assert seen == [limit.at - timedelta(seconds=3), limit.at]


class TestRounds:
    async def test_the_round_that_runs_and_the_ones_after_it(self, net):
        log = []

        async def count(task, data):
            log.append(data["n"])
            await asyncio.sleep(0.4)
            return answer(n=data["n"] + 1)

        net.add("a", count)
        boss = net.add("boss", fine, task_type="lead", peers=["a"])
        net.connect()
        (peer,) = boss.find_peers("price")

        def questions(answers):
            return [Ask(peer, "price", {"n": min(2, answers[0].data["n"]) if answers else 0})]

        limit = Deadline(0.3)
        running = await in_background(boss.coordinate(questions, deadline=limit))
        assert (await limit.extend(5))[0].accepted
        got = await running
        assert got.complete and got.rounds == 3 and log == [0, 1, 2]

    async def test_a_round_keeps_its_own_deadline(self, net):
        net.add("a", slow)
        boss = net.add("boss", fine, task_type="lead", peers=["a"])
        net.connect()
        limit = Deadline(5)
        started = time.monotonic()
        running = await in_background(
            boss.coordinate(lambda _: net.asks("boss"), deadline=limit, round_deadline=0.4)
        )
        (told,) = await limit.extend(5)
        assert not told.accepted and "earlier limit" in told.detail
        assert (await running).replies[0].state == "late"
        assert time.monotonic() - started < 2


class TestTheAgentThatIsTold:
    """What it does with the message, whoever wrote the software that sends it."""

    async def start(self, net, handler=slow, metadata=None, **options):
        net.add("a", handler, **options)
        client = net.client("a")
        task = await client.send_message(
            "price", {}, return_immediately=True, metadata=metadata or job(60)
        )
        return client, task

    async def test_it_confirms_the_deadline_that_counts(self, net):
        client, task = await self.start(net)
        now = datetime.now(timezone.utc)
        for asked, counts in ((90, 90), (70, 90), (120, 120)):
            reply = await client.send_message(
                "price", {}, task_id=task.id, metadata=more(now + timedelta(seconds=asked))
            )
            assert read_more_time(reply.metadata) == now + timedelta(seconds=counts)
            assert reply.id == task.id and reply.status.state.value == "working"
        await client.cancel_task(task.id)

    @pytest.mark.parametrize("bad", ["soon", "2027-01-01T00:00:00", None, [1], {}])
    async def test_a_deadline_it_cannot_read(self, net, bad):
        client, task = await self.start(net)
        with pytest.raises(RpcError, match="moreTime"):
            await client.send_message("price", {}, task_id=task.id, metadata=more(bad))
        await client.cancel_task(task.id)

    async def test_it_never_starts_a_handler(self, net):
        log = []
        later = datetime.now(timezone.utc) + timedelta(seconds=90)
        client, task = await self.start(net, takes(0, log))
        await until(lambda: log == ["a started", "a done"])
        for task_id in (None, task.id, "unknown"):
            with pytest.raises(RpcError):
                await client.send_message("price", {}, task_id=task_id, metadata=more(later))
        message = {"role": "user", "messageId": "m", "parts": [{"kind": "data", "data": {}}]}
        for known in ({}, {"taskId": task.id, "contextId": task.context_id}):
            params = {
                "message": {**message, **known},
                "metadata": {"taskType": "price", **more(later)},
            }
            body = {"jsonrpc": "2.0", "id": 1, "method": "message/stream", "params": params}
            assert "not as a stream" in (await net.http.post("http://a/", json=body)).text
        assert log == ["a started", "a done"]

    @pytest.mark.parametrize("metadata", [{}, job(60, deadline=None)])
    async def test_a_task_without_a_deadline(self, net, metadata):
        client, task = await self.start(net, metadata=metadata or {"x": 1})
        later = datetime.now(timezone.utc) + timedelta(seconds=90)
        with pytest.raises(RpcError, match="no deadline"):
            await client.send_message("price", {}, task_id=task.id, metadata=more(later))
        await client.cancel_task(task.id)

    async def test_the_new_deadline_outlives_a_question(self, net):
        seen = []

        async def ask_first(task, data):
            if "volt" not in data:
                await asyncio.sleep(0.3)
                raise InputRequired("208 V or 480 V?")
            seen.append(current_job().deadline)
            return answer()

        client, task = await self.start(net, ask_first)
        later = datetime.now(timezone.utc) + timedelta(seconds=90)
        await client.send_message("price", {}, task_id=task.id, metadata=more(later))
        for _ in range(100):
            if (await client.get_task(task.id)).status.state.value == "input-required":
                break
            await asyncio.sleep(0.02)
        await client.send_message("price", {"volt": 480}, task_id=task.id)
        assert seen == [later]

    async def test_only_the_caller_of_the_task_may(self, net):
        project = project_scope("P1")
        known = {
            "ann": AuthContext("ann", frozenset({task_scope("price"), project})),
            "bob": AuthContext("bob", frozenset({task_scope("price"), project})),
            "ann-other": AuthContext("ann", frozenset({task_scope("price")})),
        }

        async def verify(token):
            return known.get(token)

        net.add("a", slow, token_verifier=verify, require_project_scope=True)
        client = net.client("a")

        def login(name):
            return {"Authorization": f"Bearer {name}"}

        task = await client.send_message(
            "price",
            {"projectId": "P1"},
            return_immediately=True,
            metadata=job(60),
            headers=login("ann"),
        )
        later = more(datetime.now(timezone.utc) + timedelta(seconds=90))

        async def extend(name):
            return await client.send_message(
                "price", {}, task_id=task.id, metadata=later, headers=login(name)
            )

        with pytest.raises(RpcError, match="(?i)not found"):
            await extend("bob")
        with pytest.raises(RpcError, match="lacks scope"):
            await extend("ann-other")
        assert read_more_time((await extend("ann")).metadata)
        await client.cancel_task(task.id, headers=login("ann"))


async def test_the_card_says_so(net):
    net.add("a", fine)
    card = (await net.http.get("http://a/.well-known/agent-card.json")).json()
    (ours,) = [e for e in card["capabilities"]["extensions"] if e["uri"] == SWARM_EXTENSION_URI]
    assert ours["params"] == {"moreTime": True}
