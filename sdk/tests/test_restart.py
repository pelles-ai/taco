"""Open work survives a restart of the agent (ADR-0015)."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import socket
import subprocess
import sys
import textwrap
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from taco import (
    A2AServer,
    ApprovalRejected,
    Ask,
    AuthContext,
    ConstructionAgentCard,
    Deadline,
    InputRequired,
    JsonFileTaskStore,
    JsonFileWorkStore,
    OpenWork,
    TacoClient,
    TaskState,
    current_auth,
    current_job,
    get_approval,
    make_data_part,
    request_approval,
)
from taco import swarm as swarm_module
from taco.auth import auth_from_call_context

from ._network import Network, answer, fine, until

TOKENS = {"ann": "ann", "bob": "bob"}


@pytest.fixture
def net():
    return Network()


@pytest.fixture
def start(net, tmp_path):
    """Start an agent, or start it again on the files it left."""

    async def start(name, handler, *, run_again=False, resume=True, task_type="price", **options):
        agent = net.add(
            name,
            handler,
            task_type=task_type,
            task_store=JsonFileTaskStore(str(tmp_path / f"{name}.tasks")),
            work_store=JsonFileWorkStore(str(tmp_path / f"{name}.work")),
            **options,
        )
        agent.register_handler(task_type, handler, run_again=run_again)
        net.connect()
        if resume:
            await agent.server.resume()
        return agent

    return start


@pytest.fixture
def kept(tmp_path):
    """The open work in an agent's file."""

    def kept(name):
        path = tmp_path / f"{name}.work"
        return json.loads(path.read_text())["work"] if path.exists() else {}

    return kept


class Supplier:
    """Counts who asked, and answers when told to."""

    def __init__(self):
        self.asked, self.canceled = [], 0
        self.go = asyncio.Event()

    async def __call__(self, task, data):
        self.asked.append(data)
        try:
            await self.go.wait()
        except asyncio.CancelledError:
            self.canceled += 1
            raise
        return answer(price=100)


def total(agent, **options):
    async def handler(task, data):
        asks = [Ask(p, "price", {"tons": 12}) for p in agent[0].find_peers("price")]
        result = await agent[0].fan_out(asks, **options)
        return answer(
            total=sum(r.data["price"] for r in result.answers),
            complete=result.complete,
            why=[r.reason for r in result.not_usable],
        )

    return handler


async def send(net, name, data=None, task_type="price", **options):
    return await net.client(name).send_message(
        task_type, data or {}, return_immediately=True, **options
    )


async def ended(net, name, task, client=None):
    client = client or net.client(name)
    for _ in range(500):
        now = await client.get_task(task.id)
        if now.status.state not in (TaskState.working, TaskState.auth_required):
            return now
        await asyncio.sleep(0.01)
    raise AssertionError(f"still {now.status.state}")


def said(task):
    return task.status.message.parts[0].root.text


def data_of(task):
    return task.artifacts[0].parts[0].root.data


class TestAnswersThatWaitForAPerson:
    async def wait(self, net, start, final=True):
        runs = []

        async def handler(task, data):
            runs.append(data)
            return await request_approval(answer(price=7), reason="over 5", final=final)

        agent = await start("gc", handler)
        task = await send(net, "gc", {"a": 1})
        await until(agent.pending_approvals)
        before = agent.pending_approvals()[0]
        await agent.server.pause()
        return handler, runs, task, before

    async def test_it_keeps_waiting_under_the_same_id(self, net, start, kept):
        handler, runs, task, before = await self.wait(net, start)
        agent = await start("gc", handler)
        await until(agent.pending_approvals)
        (after,) = agent.pending_approvals()
        for field in ("approval_id", "task_id", "content_hash", "reason", "commitment"):
            assert getattr(after, field) == getattr(before, field)
        assert (await net.client("gc").get_task(task.id)).status.state == TaskState.auth_required

        agent.approve(before.approval_id, person="Dana")
        done = await ended(net, "gc", task)
        assert done.status.state == TaskState.completed
        assert data_of(done) == {"price": 7}
        assert get_approval(done.artifacts[0]).person == "Dana"
        assert len(runs) == 1
        await until(lambda: not kept("gc"))

    async def test_a_person_can_say_no(self, net, start):
        handler, _, task, before = await self.wait(net, start)
        agent = await start("gc", handler)
        await until(agent.pending_approvals)
        agent.reject(before.approval_id, person="Dana", reason="too low")
        done = await ended(net, "gc", task)
        assert (done.status.state, said(done)) == (
            TaskState.failed,
            "The answer was not approved",
        )

    async def test_it_survives_many_restarts(self, net, start):
        handler, runs, task, before = await self.wait(net, start)
        for _ in range(8):
            agent = await start("gc", handler)
            await until(agent.pending_approvals)
            await agent.server.pause()
        agent = await start("gc", handler)
        await until(agent.pending_approvals)
        agent.approve(before.approval_id, person="Dana")
        assert (await ended(net, "gc", task)).status.state == TaskState.completed
        assert len(runs) == 1

    async def test_the_caller_can_cancel_it(self, net, start, kept):
        handler, _, task, _ = await self.wait(net, start)
        agent = await start("gc", handler)
        canceled = await net.client("gc").cancel_task(task.id)
        assert canceled.status.state == TaskState.canceled
        assert not agent.pending_approvals()
        await until(lambda: not kept("gc"))

    async def test_more_may_come_after_it_unless_it_is_final(self, net, start, caplog):
        handler, _, task, _ = await self.wait(net, start, final=False)
        agent = await start("gc", handler)
        done = await ended(net, "gc", task)
        assert done.status.state == TaskState.failed
        assert "restarted" in said(done) and "Send the request again" in said(done)
        assert not agent.pending_approvals()
        assert "final=True" in caplog.text

    async def test_a_final_answer_cannot_be_swapped(self, net, start):
        async def handler(task, data):
            await request_approval(answer(price=7), final=True)
            return answer(price=8)

        agent = await start("gc", handler)
        task = await send(net, "gc")
        await until(agent.pending_approvals)
        agent.approve(agent.pending_approvals()[0].approval_id, person="Dana")
        assert (await ended(net, "gc", task)).status.state == TaskState.failed

    async def test_a_rejected_answer_does_not_come_back(self, net, start):
        async def handler(task, data):
            try:
                return await request_approval(answer(price=7), final=True)
            except ApprovalRejected:
                return await request_approval(answer(price=9))

        agent = await start("gc", handler)
        task = await send(net, "gc")
        await until(agent.pending_approvals)
        agent.reject(agent.pending_approvals()[0].approval_id, person="Dana", reason="low")
        await until(agent.pending_approvals)
        await agent.server.pause()
        agent = await start("gc", handler)
        assert (await ended(net, "gc", task)).status.state == TaskState.failed
        assert not agent.pending_approvals()

    @pytest.mark.parametrize("gives_up", [False, True])
    async def test_a_handler_may_answer_otherwise_after_a_no(self, net, start, gives_up):
        async def handler(task, data):
            asking = request_approval(answer(price=7), final=True)
            try:
                return await asyncio.wait_for(asking, 0.1 if gives_up else None)
            except (ApprovalRejected, asyncio.TimeoutError):
                return answer(price=None)

        agent = await start("gc", handler)
        task = await send(net, "gc")
        await until(agent.pending_approvals)
        if not gives_up:
            agent.reject(agent.pending_approvals()[0].approval_id, person="Dana", reason="low")
        done = await ended(net, "gc", task)
        assert (done.status.state, data_of(done)) == (TaskState.completed, {"price": None})

    async def test_an_approval_just_before_the_stop_counts(self, net, start):
        async def handler(task, data):
            return await request_approval(answer(price=7), final=True)

        for restarts in (0, 1):  # also one that waited since before a restart
            agent = await start("gc", handler)
            task = await send(net, "gc")
            await until(agent.pending_approvals)
            for _ in range(restarts):
                await agent.server.pause()
                agent = await start("gc", handler)
                await until(agent.pending_approvals)
            agent.approve(agent.pending_approvals()[0].approval_id, person="Dana")
            await agent.server.pause()
            assert (await net.client("gc").get_task(task.id)).status.state == TaskState.completed


class TestWorkInProgress:
    async def test_it_fails_with_a_reason_and_stops_the_others(self, net, start, kept):
        supplier, me = Supplier(), []
        net.add("supplier", supplier)
        me[:] = [await start("gc", total(me), peers=["supplier"], task_type="estimate")]
        task = await send(net, "gc", task_type="estimate")
        await until(lambda: supplier.asked)
        await until(lambda: kept("gc")[task.id].get("asked"))
        await me[0].server.pause()
        await asyncio.sleep(0.1)
        assert supplier.canceled == 0  # it might still be needed

        me[:] = [await start("gc", total(me), peers=["supplier"], task_type="estimate")]
        done = await ended(net, "gc", task)
        assert done.status.state == TaskState.failed
        assert "restarted" in said(done)
        await until(lambda: supplier.canceled == 1)
        await until(lambda: not kept("gc"))

    @pytest.mark.parametrize("answered_meanwhile", [True, False])
    async def test_it_runs_again_and_asks_nobody_twice(self, net, start, kept, answered_meanwhile):
        supplier, me = Supplier(), []
        net.add("supplier", supplier)
        options = {"peers": ["supplier"], "task_type": "estimate", "run_again": True}
        me[:] = [await start("gc", total(me, deadline=20), **options)]
        task = await send(net, "gc", task_type="estimate")
        await until(lambda: kept("gc").get(task.id, {}).get("asked"))
        await me[0].server.pause()
        if answered_meanwhile:
            supplier.go.set()
            await asyncio.sleep(0.1)
        me[:] = [await start("gc", total(me, deadline=20), **options)]
        await asyncio.sleep(0.1)
        supplier.go.set()
        done = await ended(net, "gc", task)
        assert data_of(done) == {"total": 100, "complete": True, "why": []}
        assert len(supplier.asked) == 1
        assert supplier.canceled == 0

    async def test_who_failed_before_is_asked_again(self, net, start, kept):
        calls, me = [], []

        async def supplier(task, data):
            calls.append(data)
            if len(calls) == 1:
                raise ValueError("no")
            return answer(price=5)

        async def slow_total(task, data):
            result = await total(me, deadline=20)(task, data)
            if len(calls) == 1:
                await asyncio.sleep(30)
            return result

        net.add("supplier", supplier)
        options = {"peers": ["supplier"], "task_type": "estimate", "run_again": True}
        me[:] = [await start("gc", slow_total, **options)]
        task = await send(net, "gc", task_type="estimate")
        await until(lambda: kept("gc").get(task.id, {}).get("asked"))
        await asyncio.sleep(0.2)
        await me[0].server.pause()
        me[:] = [await start("gc", slow_total, **options)]
        assert data_of(await ended(net, "gc", task))["total"] == 5
        assert len(calls) == 2

    async def test_another_question_cancels_the_old_one(self, net, start, kept):
        supplier, me, tons = Supplier(), [], [12]

        async def handler(task, data):
            (peer,) = me[0].find_peers("price")
            result = await me[0].fan_out([Ask(peer, "price", {"tons": tons[0]})], deadline=20)
            return answer(complete=result.complete)

        net.add("supplier", supplier)
        options = {"peers": ["supplier"], "task_type": "estimate", "run_again": True}
        me[:] = [await start("gc", handler, **options)]
        task = await send(net, "gc", task_type="estimate")
        await until(lambda: kept("gc").get(task.id, {}).get("asked"))
        await me[0].server.pause()
        tons[0] = 15
        me[:] = [await start("gc", handler, **options)]
        await until(lambda: len(supplier.asked) == 2)
        supplier.go.set()
        assert data_of(await ended(net, "gc", task)) == {"complete": True}
        assert [d["tons"] for d in supplier.asked] == [12, 15]

    async def test_the_old_question_is_canceled_before_a_person_is_asked(self, net, start, kept):
        me, tons, canceled = [], [12], []

        async def supplier(task, data):
            if data["tons"] == 15:
                return answer(price=5)
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                canceled.append(data["tons"])
                raise

        async def handler(task, data):
            (peer,) = me[0].find_peers("price")
            await me[0].fan_out([Ask(peer, "price", {"tons": tons[0]})], deadline=20)
            return await request_approval(answer(price=6), final=True)

        net.add("supplier", supplier)
        options = {"peers": ["supplier"], "task_type": "estimate", "run_again": True}
        me[:] = [await start("gc", handler, **options)]
        await send(net, "gc", task_type="estimate")
        await until(lambda: any(w.get("asked") for w in kept("gc").values()))
        await me[0].server.pause()
        tons[0] = 15
        me[:] = [await start("gc", handler, **options)]
        await until(me[0].pending_approvals)
        await until(lambda: canceled == [12])

    async def test_a_request_on_its_way_is_noted_before_the_stop(self, net, start, kept):
        supplier, me = Supplier(), []
        net.add("supplier", supplier)
        options = {"peers": ["supplier"], "task_type": "estimate", "run_again": True}
        me[:] = [await start("gc", total(me, deadline=20), **options)]
        client = me[0]._get_or_create_client(net.url("supplier"))
        send_now, sent = client.send_message, []

        async def slow(*args, **kwargs):
            result = await send_now(*args, **kwargs)
            sent.append(1)
            await asyncio.sleep(0.3)
            return result

        client.send_message = slow
        task = await send(net, "gc", task_type="estimate")
        await until(lambda: sent)
        await me[0].server.pause()
        assert len(kept("gc")[task.id]["asked"]) == 1
        supplier.go.set()
        me[:] = [await start("gc", total(me, deadline=20), **options)]
        assert data_of(await ended(net, "gc", task))["total"] == 100
        assert len(supplier.asked) == 1

    async def test_what_was_streamed_earlier_is_not_the_answer(self, net, start, kept):
        async def stream(task, data):
            yield make_data_part({"part": 1})
            raise InputRequired("Which floor?")

        async def handler(task, data):
            return await request_approval(answer(price=7), final=True)

        async def restart():
            agent = await start("gc", handler, resume=False)
            agent.register_streaming_handler("price", stream)
            await agent.server.resume()
            return agent

        agent = await restart()
        task_id = None
        async for event in net.client("gc").stream_message("price", {}):
            task_id = task_id or event["data"]["result"]["id"]
        await until(lambda: not kept("gc"))
        await send(net, "gc", {"floor": 3}, task_id=task_id)
        await until(agent.pending_approvals)
        await agent.server.pause()
        agent = await restart()
        await until(agent.pending_approvals)
        agent.approve(agent.pending_approvals()[0].approval_id, person="Dana")
        done = await ended(net, "gc", type("T", (), {"id": task_id}))
        assert [a.parts[0].root.data for a in done.artifacts][-1] == {"price": 7}

    async def test_rounds_are_not_asked_twice(self, net, start, kept):
        first, second, me = Supplier(), Supplier(), []
        first.go.set()

        async def handler(task, data):
            (a, b) = me[0].find_peers("price")

            def questions(answers):
                asks = [Ask(a, "price", {"n": 1})]
                return [*asks, Ask(b, "price", {"n": 2})] if answers else asks

            result = await me[0].coordinate(questions, deadline=20)
            return answer(rounds=result.rounds, complete=result.complete)

        net.add("a", first)
        net.add("b", second)
        options = {"peers": ["a", "b"], "task_type": "estimate", "run_again": True}
        me[:] = [await start("gc", handler, **options)]
        task = await send(net, "gc", task_type="estimate")
        await until(lambda: len(kept("gc").get(task.id, {}).get("asked", [])) == 2)
        await me[0].server.pause()
        me[:] = [await start("gc", handler, **options)]
        await asyncio.sleep(0.1)
        second.go.set()
        assert data_of(await ended(net, "gc", task)) == {"rounds": 2, "complete": True}
        assert (len(first.asked), len(second.asked)) == (1, 1)

    async def test_canceling_it_afterwards_stops_the_others(self, net, start, kept):
        supplier, me = Supplier(), []
        net.add("supplier", supplier)
        options = {"peers": ["supplier"], "task_type": "estimate", "run_again": True}
        me[:] = [await start("gc", total(me, deadline=20), **options)]
        task = await send(net, "gc", task_type="estimate")
        await until(lambda: kept("gc").get(task.id, {}).get("asked"))
        await me[0].server.pause()
        me[:] = [await start("gc", total(me, deadline=20), **options)]
        canceled = await net.client("gc").cancel_task(task.id)
        assert canceled.status.state == TaskState.canceled
        assert (supplier.canceled, len(supplier.asked)) == (1, 1)
        await until(lambda: not kept("gc"))

    async def test_not_after_the_deadline(self, net, start, kept):
        runs = []

        async def handler(task, data):
            runs.append(current_job())
            await asyncio.sleep(30)

        caller = net.add("caller", fine, peers=["gc"])
        agent = await start("gc", handler, run_again=True)
        limit = Deadline(0.3)
        job = asyncio.create_task(caller.fan_out(net.asks("caller"), deadline=limit))
        await until(lambda: runs)
        await limit.extend(0.4)
        await agent.server.pause()
        (work,) = kept("gc").values()
        moved = work["request"]["metadata"][swarm_module.SWARM_EXTENSION_URI]["job"]["deadline"]
        moved = datetime.fromisoformat(moved.replace("Z", "+00:00"))  # for Python 3.10
        assert abs(moved - limit.at) < timedelta(milliseconds=2)
        await asyncio.sleep(0.8)
        await start("gc", handler, run_again=True)
        await job
        assert len(runs) == 1
        assert datetime.now(timezone.utc) > limit.at

    async def test_not_when_it_keeps_bringing_the_agent_down(self, net, start, kept, tmp_path):
        runs = []

        async def handler(task, data):
            runs.append(1)
            await asyncio.sleep(30)

        agent = await start("gc", handler, run_again=True)
        task = await send(net, "gc")
        await until(lambda: runs)
        for crashes in range(1, 7):
            await agent.server.pause()
            path = tmp_path / "gc.work"  # as if it had died instead
            raw = json.loads(path.read_text())
            raw["work"][task.id]["paused"] = False
            path.write_text(json.dumps(raw))
            agent = await start("gc", handler, run_again=True)
            if crashes < 6:
                await until(lambda n=crashes: len(runs) == n + 1)
        done = await ended(net, "gc", task)
        assert "gave up" in said(done)
        assert len(runs) == 6

    async def test_an_answer_that_was_already_saved_is_kept(self, net, start, tmp_path, kept):
        runs = []

        async def handler(task, data):
            runs.append(1)
            await asyncio.sleep(30)

        agent = await start("gc", handler, run_again=True)
        task = await send(net, "gc")
        await until(lambda: runs)
        await agent.server.pause()
        store = agent.server._task_store
        saved = await store.get(task.id)
        from a2a.compat.v0_3 import conversions

        saved.artifacts.append(conversions.to_core_artifact(answer(price=3)))
        await store.save(saved)
        await start("gc", handler, run_again=True)
        done = await ended(net, "gc", task)
        assert (done.status.state, data_of(done)) == (TaskState.completed, {"price": 3})
        assert len(runs) == 1

    async def test_a_stream_is_not_started_again(self, net, start):
        async def handler(task, data):
            yield make_data_part({"n": 1})
            await asyncio.sleep(30)

        agent = await start("gc", fine, run_again=True)
        agent.register_streaming_handler("price", handler)
        got = []

        async def read():
            async for event in net.client("gc").stream_message("price", {}):
                got.append(event)

        job = asyncio.create_task(read())
        await until(lambda: len(agent.server._executor.work.open) == 1)
        (work,) = agent.server._executor.work.open.values()
        await asyncio.sleep(0.1)
        await agent.server.pause()
        job.cancel()
        agent = await start("gc", fine, run_again=True, resume=False)
        agent.register_streaming_handler("price", handler)
        await agent.server.resume()
        done = await ended(net, "gc", type("T", (), {"id": work.task_id}))
        assert done.status.state == TaskState.failed


class TestWhoAsked:
    async def test_the_task_still_belongs_to_its_caller(self, net, start, tmp_path):
        seen = []

        async def verify(token):
            scopes = frozenset({"taco:task:price"})
            claims = {"token": f"secret-{token}"}
            return AuthContext(token, scopes, claims) if token in TOKENS else None

        async def handler(task, data):
            seen.append(current_auth())
            if len(seen) == 1:
                await asyncio.sleep(30)
            return answer(price=1)

        def client(who):
            headers = {"Authorization": f"Bearer {who}"}
            return TacoClient(agent_url=net.url("gc"), http_client=net.http, headers=headers)

        agent = await start("gc", handler, run_again=True, token_verifier=verify)
        task = await client("ann").send_message("price", {}, return_immediately=True)
        await until(lambda: seen)
        await agent.server.pause()
        text = (tmp_path / "gc.work").read_text()
        assert "ann" in text and "secret" not in text and "Bearer" not in text
        assert os.stat(tmp_path / "gc.work").st_mode & 0o077 == 0

        await start("gc", handler, run_again=True, token_verifier=verify)
        done = await ended(net, "gc", task, client("ann"))
        assert done.status.state == TaskState.completed
        assert seen[1] == AuthContext("ann", frozenset({"taco:task:price"}))
        with pytest.raises(Exception, match="not found"):
            await client("bob").get_task(task.id)

    @pytest.mark.parametrize("known", [True, False])
    async def test_an_owner_can_come_from_a_claim(self, net, tmp_path, caplog, known):
        runs = []

        async def verify(token):
            return AuthContext(token, frozenset({"taco:task:price"}), {"org": "acme"})

        async def handler(task, data):
            runs.append(1)
            if len(runs) == 1:
                await asyncio.sleep(30)
            return answer(price=1)

        def owner(context):
            auth = auth_from_call_context(context)
            return auth.claims.get("org", "nobody") if auth else "nobody"

        class Unknown(JsonFileTaskStore):
            """One that does not say how it finds the owner."""

            _owner_resolver = property(lambda self: None, lambda self, value: None)

            async def get(self, task_id, context=None):
                self.__dict__["who"] = owner(context)
                return self._tasks.get(owner(context), {}).get(task_id)

            async def save(self, task, context=None):
                self._tasks.setdefault(owner(context), {})[task.id] = task

        tasks = JsonFileTaskStore if known else Unknown
        one = tasks(str(tmp_path / "tasks"), owner_resolver=owner)

        def start():
            work = JsonFileWorkStore(str(tmp_path / "work"))
            agent = net.add("gc", handler, task_store=one, work_store=work, token_verifier=verify)
            agent.register_handler("price", handler, run_again=True)
            return agent

        agent = start()
        headers = {"Authorization": "Bearer ann"}
        client = TacoClient(agent_url=net.url("gc"), http_client=net.http, headers=headers)
        task = await client.send_message("price", {}, return_immediately=True)
        await until(lambda: runs)
        await agent.server.pause()
        agent = start()
        await agent.server.resume()
        if known:
            done = await ended(net, "gc", task, client)
            assert done.status.state == TaskState.completed
        else:  # it cannot go on, but it says so and keeps what it has
            assert "other claims are not kept" in caplog.text
            assert task.id in (tmp_path / "work").read_text()


class TestWhatIsKept:
    async def test_nothing_once_a_task_is_done(self, net, start, kept):
        await start("gc", fine)
        for _ in range(3):
            await net.client("gc").send_message("price", {})
        await until(lambda: not kept("gc"))

    async def test_a_question_to_the_caller_is_not_open_work(self, net, start, kept):
        async def handler(task, data):
            if "floor" not in data:
                raise InputRequired("Which floor?")
            return answer(floor=data["floor"])

        agent = await start("gc", handler)
        task = await net.client("gc").send_message("price", {})
        await until(lambda: not kept("gc"))
        await agent.server.pause()
        await start("gc", handler)
        done = await net.client("gc").send_message("price", {"floor": 3}, task_id=task.id)
        assert data_of(done) == {"floor": 3}
        await until(lambda: not kept("gc"))

    async def test_what_is_left_of_a_finished_task_is_dropped(self, net, start, kept, tmp_path):
        agent = await start("gc", fine)
        task = await net.client("gc").send_message("price", {})
        await until(lambda: not kept("gc"))
        left = {"taskId": task.id, "taskType": "price", "owner": "", "request": {}}
        gone = {**left, "taskId": "gone"}
        both = {"version": 1, "work": {task.id: left, "gone": gone, "bad": {}}}
        await agent.server.pause()
        (tmp_path / "gc.work").write_text(json.dumps(both))
        await start("gc", fine)
        await until(lambda: set(kept("gc")) == {"bad"})
        now = await net.client("gc").get_task(task.id)
        assert now.status.state == TaskState.completed

    async def test_a_store_that_fails_does_not_fail_the_task(self, net, tmp_path, caplog):
        class Broken:
            async def load(self):
                return []

            async def save(self, work):
                raise OSError("disk full")

            async def delete(self, task_id):
                raise OSError("disk full")

        tasks = JsonFileTaskStore(str(tmp_path / "tasks"))
        net.add("gc", fine, task_store=tasks, work_store=Broken())
        done = await net.client("gc").send_message("price", {})
        assert done.status.state == TaskState.completed
        assert "would not survive a restart" in caplog.text

    async def test_a_canceled_save_does_not_undo_a_later_one(self, tmp_path):
        store = JsonFileWorkStore(str(tmp_path / "work"))
        write, slow = store._write, [True]

        def slow_write(text):
            if slow.pop() if slow else False:
                time.sleep(0.2)
            write(text)

        store._write = slow_write

        def work(name):
            return OpenWork(task_id=name, task_type="price", request={})

        first = asyncio.create_task(store.save(work("a")))
        await asyncio.sleep(0.05)
        first.cancel()
        await store.save(work("b"))
        await asyncio.sleep(0.3)
        again = JsonFileWorkStore(str(tmp_path / "work"))
        assert {w.task_id for w in await again.load()} == {"a", "b"}

    async def test_saving_before_loading_keeps_what_was_there(self, tmp_path):
        for name in ("a", "b"):
            store = JsonFileWorkStore(str(tmp_path / "work"))
            await store.save(OpenWork(task_id=name, task_type="price", request={}))
        assert {w.task_id for w in await store.load()} == {"a", "b"}

    async def test_an_unreadable_file_is_put_aside(self, tmp_path, caplog):
        path = tmp_path / "work"
        path.write_text("{")
        assert await JsonFileWorkStore(str(path)).load() == []
        assert (tmp_path / "work.unreadable").read_text() == "{"
        assert "open work is lost" in caplog.text

    def test_it_needs_a_task_store_that_survives_too(self, tmp_path):
        card = ConstructionAgentCard(name="x", url="http://x", trade="general", csi_divisions=[])
        with pytest.raises(ValueError, match="task_store"):
            A2AServer(card, work_store=JsonFileWorkStore(str(tmp_path / "w")))


class TestAskingAnAgentThatRestarts:
    async def test_it_may_be_away_for_a_while(self, net, start, monkeypatch):
        go = asyncio.Event()

        async def supplier(task, data):
            await go.wait()
            return answer(price=9)

        agent = await start("supplier", supplier, run_again=True)
        boss = net.add("boss", fine, peers=["supplier"], task_type="x")
        net.connect()
        notes = []
        monkeypatch.setattr(boss, "_note_job", lambda kind, **_: notes.append(kind))
        job = asyncio.create_task(boss.fan_out(net.asks("boss"), deadline=20))
        # Not before it knows its task, or there is nothing to come back to.
        await until(lambda: "sent" in notes)
        await agent.server.pause()
        key = httpx._utils.URLPattern(net.url("supplier"))

        def down(request):
            raise httpx.ConnectError("down", request=request)

        net.http._mounts[key] = httpx.MockTransport(down)
        await asyncio.sleep(1.5)  # five quick failures used to be enough
        assert not job.done(), job.result()
        go.set()
        await start("supplier", supplier, run_again=True)
        result = await job
        assert [r.data["price"] for r in result.answers] == [9]

    async def test_one_that_says_no_is_not_asked_again(self, net, monkeypatch):
        boss = net.add("boss", fine, peers=["supplier"], task_type="x")
        supplier = Supplier()
        net.add("supplier", supplier)
        net.connect()
        client = boss._get_or_create_client(net.url("supplier"))
        looks = []

        async def refuse(*args, **kwargs):
            looks.append(1)
            response = httpx.Response(401, request=httpx.Request("POST", "http://supplier"))
            raise httpx.HTTPStatusError("no", request=response.request, response=response)

        client.get_task = refuse
        result = await asyncio.wait_for(boss.fan_out(net.asks("boss"), deadline=20), 5)
        assert result.replies[0].reason == "lost contact: HTTPStatusError"
        assert len(looks) == 1

    async def test_one_that_never_answers_counts_as_away(self, net, monkeypatch):
        monkeypatch.setattr(swarm_module, "_LOST_AFTER", 0.5)
        boss = net.add("boss", fine, peers=["supplier"], task_type="x")
        net.add("supplier", Supplier())
        net.connect()

        async def hang(*args, **kwargs):
            await asyncio.sleep(30)

        boss._get_or_create_client(net.url("supplier")).get_task = hang
        result = await asyncio.wait_for(boss.fan_out(net.asks("boss"), deadline=20), 5)
        assert result.replies[0].reason == "lost contact: TimeoutError"

    async def test_one_that_forgot_the_task_is_not_waited_for(self, net):
        boss = net.add("boss", fine, peers=["supplier"], task_type="x")
        supplier = Supplier()
        net.add("supplier", supplier)
        net.connect()
        job = asyncio.create_task(boss.fan_out(net.asks("boss"), deadline=20))
        await until(lambda: supplier.asked)
        net.add("supplier", supplier)  # a new process that kept nothing
        result = await asyncio.wait_for(job, 5)
        assert result.replies[0].reason == "it no longer knows this task"


class TestStartAndStop:
    async def test_one_server_can_do_both_more_than_once(self, net, start):
        runs = []

        async def handler(task, data):
            runs.append(1)
            if len(runs) < 3:
                await asyncio.sleep(30)
            return answer(price=1)

        agent = await start("gc", handler, run_again=True)
        task = await send(net, "gc")
        for n in (1, 2):
            await until(lambda n=n: len(runs) == n)
            await agent.server.pause()
            await agent.server.resume()
        assert (await ended(net, "gc", task)).status.state == TaskState.completed

    async def test_starting_can_be_tried_again(self, net, start):
        async def handler(task, data):
            return await request_approval(answer(price=7), final=True)

        agent = await start("gc", handler)
        await send(net, "gc")
        await until(agent.pending_approvals)
        await agent.server.pause()
        agent = await start("gc", handler, resume=False)
        store = agent.server._executor.work._store
        load = store.load

        async def broken():
            raise OSError("the database is starting")

        store.load = broken
        with pytest.raises(OSError):
            await agent.server.resume()
        store.load = load
        await send(net, "gc")  # a new one that came in meanwhile is left alone
        await until(agent.pending_approvals)
        await agent.server.resume()
        await until(lambda: len(agent.pending_approvals()) == 2)

    async def test_a_slow_webhook_does_not_lose_the_result(self, net, start):
        agent = await start("gc", fine)
        heard = []

        async def slow(task_id, event):
            await asyncio.sleep(0.5)
            heard.append(event)

        agent.server._request_handler._push_sender = type("P", (), {"send_notification": slow})
        task = await send(net, "gc")
        await until(lambda: not agent.server._executor._running)
        await agent.server.pause()
        assert (await net.client("gc").get_task(task.id)).status.state == TaskState.completed
        assert len(heard) == 3  # the task, its answer and its end

    async def test_webhooks_hear_the_end(self, net, tmp_path):
        from a2a.server.tasks import InMemoryPushNotificationConfigStore

        got, hooks = [], InMemoryPushNotificationConfigStore()  # stands in for a database

        async def handler(task, data):
            return await request_approval(answer(price=7), final=True)

        def start():
            card = net.agents["model"].agent_card.to_a2a()
            server = A2AServer(
                card,
                task_store=JsonFileTaskStore(str(tmp_path / "tasks")),
                work_store=JsonFileWorkStore(str(tmp_path / "work")),
                push_config_store=hooks,
            )
            server.register_handler("price", handler)
            send_now = server._request_handler._push_sender.send_notification

            async def send(task_id, event):
                got.append(type(event).__name__)
                await send_now(task_id, event)

            server._request_handler._push_sender.send_notification = send
            net.http._mounts[httpx._utils.URLPattern("http://model")] = httpx.ASGITransport(
                app=server.app
            )
            return server

        net.add("model", handler)
        server = start()
        task = await send(net, "model")
        await until(server.pending_approvals)
        await server.pause()
        got.clear()
        server = start()
        await server.resume()
        await until(server.pending_approvals)
        server.approve(server.pending_approvals()[0].approval_id, person="Dana")
        await ended(net, "model", task)
        await until(lambda: len(got) == 3)  # approved, the answer, completed

    async def test_the_app_does_both_and_runs_startup_handlers(self, net, start):
        async def handler(task, data):
            return await request_approval(answer(price=7), final=True)

        agent = await start("gc", handler, resume=False)
        await send(net, "gc")
        await until(agent.pending_approvals)
        await agent.server.pause()
        for peers in ([], ["gc"]):  # with and without other agents to look for
            agent = await start("gc", handler, resume=False, peers=peers)
            agent._client_cls = agent._client_cls or TacoClient
            started = []
            agent.app.router.on_startup.append(lambda started=started: started.append(1))
            async with agent.app.router.lifespan_context(agent.app):
                await until(agent.pending_approvals)
                assert started == [1]
            assert not agent.server._executor._running


AGENT = """
import sys
import uvicorn
from taco import *

role, port, files, *peers = sys.argv[1:]
url = f"http://127.0.0.1:{port}"
kind = {"supplier": "price", "gc": "estimate"}[role]
skills = [ConstructionSkill(id=kind, task_type=kind, output_schema="quote-v1")]
card = ConstructionAgentCard(name=role, url=url, trade="general", csi_divisions=[], skills=skills)
agent = TacoAgent(
    card,
    task_store=JsonFileTaskStore(files + ".tasks"),
    work_store=JsonFileWorkStore(files + ".work"),
    peers=peers,
)


async def price(task, data):
    with open(files + ".asked", "a") as f:
        f.write("asked\\n")
    return await request_approval(
        make_artifact(parts=[make_data_part({"price": 100})], name="q"), final=True
    )


async def estimate(task, data):
    asks = [Ask(p, "price", {"tons": 12}) for p in agent.find_peers("price")]
    result = await agent.fan_out(asks, deadline=60, hop="subcontracted")
    (reply,) = result.replies
    parts = [make_data_part({**reply.data, "by": reply.approval.person})]
    return make_artifact(parts=parts, name="e")


agent.register_handler(kind, {"price": price, "estimate": estimate}[kind], run_again=True)


@agent.app.post("/approve")
async def approve():
    for waiting in agent.pending_approvals():
        agent.approve(waiting.approval_id, person="Dana")
        return True
    return False


uvicorn.run(agent.app, port=int(port), log_level="warning")
"""


@pytest.mark.parametrize("how", [signal.SIGKILL, signal.SIGTERM])
async def test_real_processes_that_are_all_stopped_and_started(tmp_path, how):
    """Both companies go down in the middle of a job. It ends as if nothing had happened."""
    script = tmp_path / "agent.py"
    script.write_text(textwrap.dedent(AGENT))
    sockets = [socket.socket() for _ in range(2)]
    for each in sockets:
        each.bind(("127.0.0.1", 0))
    ports = dict(zip(("supplier", "gc"), (s.getsockname()[1] for s in sockets), strict=True))
    for each in sockets:
        each.close()
    urls = {role: f"http://127.0.0.1:{port}" for role, port in ports.items()}
    running = {}

    async def start(role):
        peers = [urls["supplier"]] if role == "gc" else []
        command = [sys.executable, str(script), role, str(ports[role]), str(tmp_path / role)]
        running[role] = subprocess.Popen([*command, *peers])
        for _ in range(300):
            try:
                await http.get(f"{urls[role]}/health")
                return
            except httpx.TransportError:
                await asyncio.sleep(0.05)
        raise AssertionError(f"{role} did not start")

    async with httpx.AsyncClient() as http:
        try:
            await start("supplier")
            await start("gc")
            client = TacoClient(agent_url=urls["gc"])
            task = await client.send_message("estimate", {}, return_immediately=True)
            asked = tmp_path / "gc.work"
            await until(lambda: asked.exists() and '"asked": [{' in asked.read_text(), 10)
            waiting = tmp_path / "supplier.work"
            await until(lambda: '"waiting"' in waiting.read_text(), 10)
            for process in running.values():
                process.send_signal(how)
            for process in running.values():
                await asyncio.to_thread(process.wait, 10)
            await start("supplier")
            await start("gc")
            assert (await http.post(f"{urls['supplier']}/approve")).json() is True
            for _ in range(200):
                done = await client.get_task(task.id)
                if done.status.state != TaskState.working:
                    break
                await asyncio.sleep(0.05)
            assert data_of(done) == {"price": 100, "by": "Dana"}
            assert (tmp_path / "supplier.asked").read_text() == "asked\n"
        finally:
            for process in running.values():
                process.kill()
