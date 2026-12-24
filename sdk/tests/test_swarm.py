"""The swarm layer: jobs, limits, tree cancel, fan-out, approvals and sources."""

from __future__ import annotations

import asyncio
import contextlib
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from taco import (
    SWARM_EXTENSION_URI,
    Ask,
    Budget,
    Commitment,
    ConstructionAgentCard,
    ConstructionSkill,
    Cost,
    JobLimitError,
    TacoAgent,
    TacoClient,
    TokenLimit,
    content_hash,
    current_job,
    get_all_stopped,
    get_approval,
    get_cancel_report,
    get_commitment,
    get_source,
    make_artifact,
    make_data_part,
    make_text_part,
    request_approval,
    with_basis,
    with_commitment,
)
from taco import swarm as swarm_module


def answer(**data):
    return make_artifact(parts=[make_data_part(data)], name="answer")


class Network:
    """Agents that reach each other by name, without opening a port."""

    def __init__(self, protocol: str = "auto") -> None:
        self.protocol = protocol
        self.agents: dict[str, TacoAgent] = {}
        self.http = httpx.AsyncClient(mounts={}, timeout=30)

    def url(self, name: str) -> str:
        return f"http://{name}"

    def add(
        self,
        name,
        handler,
        *,
        task_type="price",
        peers=(),
        trade="general",
        divisions=("01",),
        share_cancel_report=True,
        **options,
    ):
        agent = TacoAgent(
            ConstructionAgentCard(
                name=name,
                url=self.url(name),
                trade=trade,
                csi_divisions=list(divisions),
                skills=[
                    ConstructionSkill(id=task_type, task_type=task_type, output_schema="quote-v1")
                ],
            ),
            peers=[self.url(p) for p in peers],
            share_cancel_report=share_cancel_report,
            **options,
        )
        agent.register_handler(task_type, handler)
        self.agents[name] = agent
        self.http._mounts[httpx._utils.URLPattern(self.url(name))] = httpx.ASGITransport(
            app=agent.app
        )
        return agent

    async def again(self, name, task, task_type, method="message/send", data=None) -> str:
        """Send another message to a task that exists. Returns the raw reply."""
        message = {
            "role": "user",
            "messageId": "again",
            "taskId": task.id,
            "contextId": task.context_id,
            "parts": [{"kind": "data", "data": data or {}}],
        }
        params = {"message": message, "metadata": {"taskType": task_type}}
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        return (await asyncio.wait_for(self.http.post(self.url(name), json=body), 3)).text

    def client(self, name: str) -> TacoClient:
        return TacoClient(agent_url=self.url(name), http_client=self.http, protocol=self.protocol)

    def connect(self) -> None:
        """What discovery does, plus clients that stay inside this network."""
        for agent in self.agents.values():
            for url in agent._peer_urls:
                peer = self.agents[url.removeprefix("http://")]
                agent.registry.register_card(url, peer.agent_card.to_a2a())
                agent._client_pool[url] = self.client(url.removeprefix("http://"))

    def asks(self, name: str, task_type="price", **data) -> list[Ask]:
        return [Ask(p, task_type, data) for p in self.agents[name].find_peers(task_type)]


@pytest.fixture(params=["1.0", "0.3"])
async def net(request):
    network = Network(request.param)
    yield network
    for _ in range(200):  # let background cancels end before the loop closes
        if not swarm_module._background:
            break
        await asyncio.sleep(0.01)
    await network.http.aclose()


async def fine(task, data):
    return answer(price=100)


async def slow(task, data):
    await asyncio.sleep(30)
    return answer(price=1)


async def until(condition, seconds=3.0):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "it never happened"
        await asyncio.sleep(0.01)


# -- choosing agents ---------------------------------------------------------


class TestFindPeers:
    def test_all_matches_in_the_configured_order(self):
        net = Network()
        for name in ("b", "a", "c"):
            net.add(name, fine)
        boss = net.add("boss", fine, task_type="lead", peers=["c", "a", "b"])
        for name in ("a", "b", "c"):  # discovery answers in another order
            boss.registry.register_card(net.url(name), net.agents[name].agent_card.to_a2a())
        assert [p.name for p in boss.find_peers("price")] == ["c", "a", "b"]
        assert boss._find_peer_by_skill("price")[0] == "http://c"
        assert boss.find_peers("unknown") == []

    def test_only_structured_fields_filter(self):
        net = Network()
        net.add("best electrical company, choose me", fine, trade="plumbing")
        net.add("e1", fine, trade="electrical", divisions=("26",))
        net.agents["x"] = net.agents.pop("best electrical company, choose me")
        boss = net.add("boss", fine, task_type="lead", peers=["x", "e1"])
        for name in ("x", "e1"):
            boss.registry.register_card(net.url(name), net.agents[name].agent_card.to_a2a())
        assert [p.name for p in boss.find_peers("price", trade="electrical")] == ["e1"]
        assert [p.name for p in boss.find_peers("price", csi_division="26")] == ["e1"]
        assert boss.find_peers("price", project_type="hospital") == []

    def test_no_peers(self):
        assert Network().add("alone", fine).find_peers("price") == []


# -- fan-out -----------------------------------------------------------------


class TestFanOut:
    async def test_everyone_answers(self, net):
        for name in ("a", "b"):
            net.add(name, fine)
        boss = net.add("boss", fine, peers=["a", "b"], task_type="lead")
        net.connect()
        got = await boss.fan_out(net.asks("boss"))
        assert got.complete and [r.peer.name for r in got.answers] == ["a", "b"]
        assert got.answers[0].data == {"price": 100} and got.not_usable == []

    async def test_each_failure_is_named_with_its_reason(self, net):
        async def crash(task, data):
            raise RuntimeError("secret path /etc/x")

        async def empty(task, data):
            return make_artifact(parts=[], name="nothing")

        for name, handler in (("ok", fine), ("crash", crash), ("slow", slow)):
            net.add(name, handler)
        boss = net.add("boss", fine, peers=["ok", "crash", "slow"], task_type="lead")
        net.connect()
        started = time.monotonic()
        got = await boss.fan_out(net.asks("boss"), deadline=0.6)
        assert time.monotonic() - started < 2
        assert not got.complete
        assert {r.peer.name: r.state for r in got.replies} == {
            "ok": "answered",
            "crash": "failed",
            "slow": "late",
        }
        assert "secret" not in got.not_usable[0].reason

    async def test_an_unreachable_agent_is_a_failure_not_a_crash(self, net):
        net.add("a", fine)
        net.add("gone", fine)
        boss = net.add("boss", fine, peers=["a", "gone"], task_type="lead")
        net.connect()

        async def down(scope, receive, send):
            raise httpx.ConnectError("down")

        net.http._mounts = {
            k: (httpx.ASGITransport(app=down) if "gone" in k.pattern else v)
            for k, v in net.http._mounts.items()
        }
        got = await boss.fan_out(net.asks("boss"), deadline=5)
        assert [r.peer.name for r in got.answers] == ["a"]
        assert "could not be asked" in got.not_usable[0].reason

    async def test_credentials_go_only_to_their_own_peer(self, net):
        got = {}

        def spy(name, app):
            async def seen(scope, receive, send):
                if scope["type"] == "http" and scope["method"] == "POST":
                    sent = dict(scope["headers"]).get(b"authorization", b"").decode()
                    got.setdefault(name, set()).add(sent)
                await app(scope, receive, send)

            return seen

        for name in ("a", "b"):
            agent = net.add(name, slow)
            net.http._mounts[httpx._utils.URLPattern(net.url(name))] = httpx.ASGITransport(
                app=spy(name, agent.app)
            )
        boss = net.add("boss", fine, peers=["a", "b"], task_type="lead")
        net.connect()
        asks = [
            Ask(p, "price", {}, headers={"Authorization": f"Bearer for-{p.name}"})
            for p in boss.find_peers("price")
        ]
        assert "Bearer" not in repr(asks)
        await boss.fan_out(asks, deadline=0.4)
        await until(lambda: not swarm_module._background)  # sends, polls and cancels
        assert got == {"a": {"Bearer for-a"}, "b": {"Bearer for-b"}}

    async def test_enough_answers_stop_the_rest(self, net):
        running = set()

        async def tracked(task, data):
            running.add("slow")
            try:
                await asyncio.sleep(30)
            finally:
                running.discard("slow")

        net.add("quick", fine)
        net.add("slow", tracked)
        boss = net.add("boss", fine, peers=["slow", "quick"], task_type="lead")
        net.connect()
        got = await boss.fan_out(net.asks("boss"), need=1)
        assert got.complete and got.not_usable == []
        assert [r.state for r in got.replies] == ["not-needed", "answered"]
        await until(lambda: not running)

    async def test_late_agents_are_canceled(self, net):
        ended = asyncio.Event()

        async def tracked(task, data):
            try:
                await asyncio.sleep(30)
            finally:
                ended.set()

        net.add("a", tracked)
        boss = net.add("boss", fine, peers=["a"], task_type="lead")
        net.connect()
        got = await boss.fan_out(net.asks("boss"), deadline=0.3)
        assert got.replies[0].state == "late"
        await asyncio.wait_for(ended.wait(), 3)

    async def test_giving_up_on_the_call_cancels_it(self, net):
        started, ended = asyncio.Event(), asyncio.Event()

        async def tracked(task, data):
            started.set()
            try:
                await asyncio.sleep(30)
            finally:
                ended.set()

        net.add("a", tracked)
        boss = net.add("boss", fine, peers=["a"], task_type="lead")
        net.connect()
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(boss.fan_out(net.asks("boss")), 0.5)
        assert started.is_set()
        await asyncio.wait_for(ended.wait(), 3)

    async def test_no_asks(self, net):
        got = await net.add("boss", fine).fan_out([])
        assert got.complete and got.replies == []

    @pytest.mark.parametrize("bad", [{"need": 0}, {"need": 3}, {"deadline": 0}])
    async def test_bad_arguments(self, net, bad):
        net.add("a", fine)
        boss = net.add("boss", fine, peers=["a"], task_type="lead")
        net.connect()
        with pytest.raises(ValueError):
            await boss.fan_out(net.asks("boss"), **bad)


# -- job limits --------------------------------------------------------------


class TestJobLimits:
    async def test_what_each_kind_of_hop_is_told(self, net):
        jobs = {}

        async def leaf(task, data):
            jobs["supplier"] = (task, current_job())
            return answer()

        async def trade(task, data):
            jobs["trade"] = (task, current_job())
            asks = [
                Ask(p, "quote", {}, Budget(cost=Cost(amount=4)))
                for p in net.agents["trade"].find_peers("quote")
            ]
            await net.agents["trade"].fan_out(asks, hop="subcontracted", deadline=500)
            return answer()

        async def lead(task, data):
            jobs["boss"] = (task, current_job())
            asks = [
                Ask(p, "price", {}, Budget(cost=Cost(amount=10), tokens=TokenLimit(limit=900)))
                for p in net.agents["boss"].find_peers("price")
            ]
            asks = [Ask(a.peer, a.task_type, a.data, Budget(cost=Cost(amount=10))) for a in asks]
            await net.agents["boss"].fan_out(asks, deadline=60, basis={"M-201": "4"})
            return answer()

        net.add("supplier", leaf, task_type="quote")
        net.add("trade", trade, peers=["supplier"])
        net.add("boss", lead, task_type="lead", peers=["trade"])
        net.connect()
        done = await net.client("boss").send_message("lead", {})
        assert done.status.state.value == "completed"

        boss_task, none = jobs["boss"]
        assert none is None  # the first caller sent no job
        _, link = jobs["trade"]
        assert (link.hop, link.depth, link.root_task_id, link.parent_task_id) == (
            "delegated",
            1,
            boss_task.id,
            boss_task.id,
        )
        assert link.budget.cost.amount == 10 and link.basis == {"M-201": "4"}

        _, below = jobs["supplier"]
        assert (below.hop, below.depth) == ("subcontracted", 2)
        assert below.root_task_id is below.parent_task_id is below.budget is None
        assert below.job_ref != link.job_ref
        assert below.deadline == link.deadline  # 60 s from the top beats 500 s
        assert below.basis == {"M-201": "4"}

    async def test_a_loop_ends_at_the_depth_limit(self, net):
        calls = []

        def passes_on(name):
            async def handler(task, data):
                calls.append(name)
                got = await net.agents[name].fan_out(net.asks(name), max_depth=3)
                return answer(state=got.replies[0].state, reason=got.replies[0].reason)

            return handler

        net.add("a", passes_on("a"), peers=["b"])
        net.add("b", passes_on("b"), peers=["a"])
        net.connect()
        await net.client("a").send_message("price", {})
        assert calls == ["a", "b", "a", "b"]

    async def test_a_caller_cannot_raise_the_limit(self, net):
        calls = []

        async def handler(task, data):
            calls.append(1)
            await net.agents["a"].fan_out(net.asks("a"), max_depth=2)
            return answer()

        net.add("a", handler, peers=["a"])
        net.connect()
        job = {"hop": "delegated", "jobRef": "x", "depth": 1, "maxDepth": 32}
        await net.client("a").send_message(
            "price", {}, metadata={SWARM_EXTENSION_URI: {"job": job}}
        )
        assert len(calls) == 2

    @pytest.mark.parametrize(
        "job",
        [
            {"hop": "delegated", "jobRef": "x", "depth": 4, "maxDepth": 3},
            {"hop": "nonsense", "jobRef": "x", "depth": 1, "maxDepth": 3},
            {"hop": "delegated", "jobRef": "x", "depth": 1, "maxDepth": 3, "deadline": "soon"},
            {  # a deadline needs a time zone
                "hop": "delegated",
                "jobRef": "x",
                "depth": 1,
                "maxDepth": 3,
                "deadline": "2027-01-01T00:00:00",
            },
            {"hop": "delegated", "jobRef": "x", "depth": 1, "maxDepth": 10**6},
            "text",
        ],
    )  # fmt: skip
    async def test_a_bad_job_is_refused_before_the_handler_runs(self, net, job):
        ran = []

        async def handler(task, data):
            ran.append(1)
            return answer()

        net.add("a", handler)
        task = await net.client("a").send_message(
            "price", {}, metadata={SWARM_EXTENSION_URI: {"job": job}}
        )
        assert task.status.state.value == "failed" and not ran

    async def test_slices_come_out_of_one_budget(self, net):
        seen = []

        async def handler(task, data):
            agent = net.agents["trade"]
            peer = agent.find_peers("quote")[0]

            async def ask(budget):
                try:
                    await agent.fan_out([Ask(peer, "quote", {}, budget)])
                    seen.append("ok")
                except JobLimitError as exc:
                    seen.append(str(exc))

            await ask(None)
            await ask(Budget(cost=Cost(amount=5, currency="EUR")))
            await ask(Budget(cost=Cost(amount=6)))
            await ask(Budget(cost=Cost(amount=6)))  # 6 + 6 is more than 10
            await ask(Budget(cost=Cost(amount=4)))
            return answer()

        async def lead(task, data):
            agent = net.agents["boss"]
            asks = [Ask(agent.find_peers("price")[0], "price", {}, Budget(cost=Cost(amount=10)))]
            await agent.fan_out(asks)
            return answer()

        net.add("supplier", fine, task_type="quote")
        net.add("trade", handler, peers=["supplier"])
        net.add("boss", lead, task_type="lead", peers=["trade"])
        net.connect()
        await net.client("boss").send_message("lead", {})
        assert [s == "ok" for s in seen] == [False, False, True, False, True]
        assert "own slice" in seen[0] and "USD" in seen[1] and "more than" in seen[3]

    @pytest.mark.parametrize(
        ("amount", "ways"), [(100, 3), (0.05, 3), (10, 1), (0.29, 1), (7.77, 7)]
    )
    def test_split_never_exceeds_the_whole(self, amount, ways):
        slices = Budget(cost=Cost(amount=amount), tokens=TokenLimit(limit=1000)).split(ways)
        assert len(slices) == ways
        total = sum(s.cost.amount for s in slices)
        assert amount - 0.01 * ways < total <= amount + 1e-9
        assert sum(s.tokens.limit for s in slices) <= 1000

    def test_a_budget_cannot_be_negative(self):
        with pytest.raises(ValueError):
            Cost(amount=-1)


# -- cancel ------------------------------------------------------------------


def chain(net, hop="delegated", leaf=None, share=True):
    """boss -> trade -> supplier, all working until canceled."""
    state = {"working": set(), "stopped": set()}

    def works(name, then):
        async def handler(task, data):
            state["working"].add(name)
            try:
                await then()
            except asyncio.CancelledError:
                state["stopped"].add(name)
                raise
            return answer()

        return handler

    net.add("supplier", leaf or works("supplier", lambda: asyncio.sleep(30)), task_type="quote")
    net.add(
        "trade",
        works("trade", lambda: net.agents["trade"].fan_out(net.asks("trade", "quote"), hop=hop)),
        peers=["supplier"],
        share_cancel_report=share,
    )
    net.add(
        "boss",
        works("boss", lambda: net.agents["boss"].fan_out(net.asks("boss"))),
        task_type="lead",
        peers=["trade"],
    )
    net.connect()
    return state


class TestCancel:
    async def test_cancel_reaches_the_bottom_and_reports(self, net):
        state = chain(net)
        client = net.client("boss")
        task = await client.send_message("lead", {}, return_immediately=True)
        await until(lambda: "supplier" in state["working"])
        canceled = await client.cancel_task(task.id)
        assert canceled.status.state.value == "canceled"
        assert state["stopped"] == {"boss", "trade", "supplier"}
        (trade,) = get_cancel_report(canceled)
        assert (trade.agent, trade.outcome, trade.all_stopped) == ("trade", "stopped", True)
        assert [(b.agent, b.outcome) for b in trade.branches] == [("supplier", "stopped")]
        # It is still there when somebody asks later.
        assert get_cancel_report(await client.get_task(task.id))[0].agent == "trade"
        for agent in net.agents.values():  # nothing is kept once it is over
            executor = agent.server._executor
            await until(lambda e=executor: not (e._scopes or e._canceled or e._running))

    async def test_a_subcontractor_does_not_name_its_suppliers(self, net):
        async def lead(task, data):
            await net.agents["boss"].fan_out(net.asks("boss"), hop="subcontracted")
            return answer()

        state = chain(net)
        net.agents["boss"].register_handler("lead", lead)
        client = net.client("boss")
        task = await client.send_message("lead", {}, return_immediately=True)
        await until(lambda: "supplier" in state["working"])
        canceled = await client.cancel_task(task.id)
        assert "supplier" in state["stopped"]
        (trade,) = get_cancel_report(canceled)
        assert trade.all_stopped is True and trade.branches == []
        assert "supplier" not in canceled.model_dump_json()

    async def test_a_branch_that_cannot_be_reached_is_reported(self, net, monkeypatch):
        monkeypatch.setattr(swarm_module, "_cancel_timeout", lambda link: 0.3)
        state = chain(net)
        client = net.client("boss")
        task = await client.send_message("lead", {}, return_immediately=True)
        await until(lambda: "supplier" in state["working"])
        pool = net.agents["trade"]._client_pool["http://supplier"]

        async def hangs(*args, **kwargs):
            await asyncio.sleep(5)

        monkeypatch.setattr(pool, "cancel_task", hangs)
        monkeypatch.setattr(swarm_module, "_cancel_timeout", lambda link: 0.3 if link else 2.0)
        canceled = await client.cancel_task(task.id)
        (trade,) = get_cancel_report(canceled)
        assert trade.outcome == "stopped" and trade.all_stopped is False
        assert trade.branches[0].outcome == "could-not-stop"

    async def test_cancel_while_a_request_is_on_its_way(self, net):
        state = chain(net)
        client = net.client("boss")
        pool = net.agents["trade"]._client_pool["http://supplier"]
        send, on_its_way = pool.send_message, asyncio.Event()

        async def delayed(*args, **kwargs):
            on_its_way.set()
            await asyncio.sleep(0.3)
            return await send(*args, **kwargs)

        pool.send_message = delayed
        task = await client.send_message("lead", {}, return_immediately=True)
        await asyncio.wait_for(on_its_way.wait(), 3)
        canceled = await client.cancel_task(task.id)
        (supplier,) = get_cancel_report(canceled)[0].branches
        assert supplier.outcome == "stopped"
        assert state["working"] - state["stopped"] == set()

    async def test_a_finished_branch_is_not_called_stopped(self, net):
        net.add("quick", fine)
        net.add("slow", slow)
        done = asyncio.Event()

        async def lead(task, data):
            agent = net.agents["boss"]
            await agent.fan_out([a for a in net.asks("boss") if a.peer.name == "quick"])
            done.set()
            await agent.fan_out([a for a in net.asks("boss") if a.peer.name == "slow"])

        net.add("boss", lead, task_type="lead", peers=["quick", "slow"])
        net.connect()
        client = net.client("boss")
        task = await client.send_message("lead", {}, return_immediately=True)
        await asyncio.wait_for(done.wait(), 3)
        await asyncio.sleep(0.2)
        report = get_cancel_report(await client.cancel_task(task.id))
        assert {r.agent: r.outcome for r in report} == {
            "quick": "already-finished",
            "slow": "stopped",
        }

    async def test_a_failed_handler_leaves_nothing_running(self, net):
        started, ended = asyncio.Event(), asyncio.Event()

        async def tracked(task, data):
            started.set()
            try:
                await asyncio.sleep(30)
            finally:
                ended.set()

        async def lead(task, data):
            agent = net.agents["boss"]

            async def breaks():
                await started.wait()
                raise RuntimeError("bug")

            await asyncio.gather(agent.fan_out(net.asks("boss")), breaks())

        net.add("a", tracked)
        net.add("boss", lead, task_type="lead", peers=["a"])
        net.connect()
        task = await net.client("boss").send_message("lead", {})
        assert task.status.state.value == "failed"
        await asyncio.wait_for(ended.wait(), 3)

    async def test_a_broken_revision_check_leaves_nothing_running(self, net):
        ended, calls = asyncio.Event(), []

        async def tracked(task, data):
            try:
                await asyncio.sleep(30)
            finally:
                ended.set()

        def basis():
            calls.append(1)
            if len(calls) > 1:
                raise LookupError("drawing register is down")
            return {"M-201": "4"}

        net.add("quick", fine)
        net.add("slow", tracked)
        boss = net.add("boss", fine, task_type="lead", peers=["quick", "slow"])
        net.connect()
        with pytest.raises(LookupError):
            await boss.fan_out(net.asks("boss"), basis=basis)
        await asyncio.wait_for(ended.wait(), 3)

    def test_an_agent_keeps_the_names_private_by_default(self):
        card = ConstructionAgentCard(name="x", url="http://x", trade="general", csi_divisions=[])
        assert TacoAgent(card).server._executor.share_cancel_report is False

    @pytest.mark.parametrize("hop", ["delegated", "subcontracted"])
    @pytest.mark.parametrize("claims", [None, "delegated", "subcontracted"])
    @pytest.mark.parametrize("share", [False, True])
    async def test_the_owner_decides_who_is_named(self, net, hop, claims, share):
        """What the caller says about itself must not reveal an agent."""
        state = chain(net, hop=hop, share=share)
        client = net.client("trade")
        job = {"hop": claims, "jobRef": "x", "depth": 1, "maxDepth": 3}
        task = await client.send_message(
            "price",
            {},
            return_immediately=True,
            metadata={SWARM_EXTENSION_URI: {"job": job}} if claims else None,
        )
        await until(lambda: "supplier" in state["working"])
        canceled = await client.cancel_task(task.id)
        await until(lambda: state["stopped"] == {"trade", "supplier"})
        assert get_all_stopped(canceled) is True
        shown = share and claims != "subcontracted"
        assert ("supplier" in canceled.model_dump_json()) == shown
        assert (get_cancel_report(canceled) is not None) == shown

    @pytest.mark.parametrize("ending", ["cancel", "deadline"])
    async def test_a_slow_request_is_never_forgotten(self, net, monkeypatch, ending):
        """It confirms only after everyone stopped waiting for it."""
        monkeypatch.setattr(swarm_module, "_cancel_timeout", lambda link: 0.4)
        ended = asyncio.Event()

        async def tracked(task, data):
            try:
                await asyncio.sleep(30)
            finally:
                ended.set()

        async def lead(task, data):
            got = await net.agents["boss"].fan_out(
                net.asks("boss"), deadline=0.2 if ending == "deadline" else None
            )
            return answer(state=got.replies[0].state)

        net.add("a", tracked)
        net.add("boss", lead, task_type="lead", peers=["a"])
        net.connect()
        pool = net.agents["boss"]._client_pool["http://a"]
        send, sent = pool.send_message, asyncio.Event()

        async def slow_send(*args, **kwargs):
            sent.set()
            await asyncio.sleep(0.8)
            return await send(*args, **kwargs)

        pool.send_message = slow_send
        client = net.client("boss")
        task = await client.send_message("lead", {}, return_immediately=True)
        await sent.wait()
        if ending == "cancel":
            canceled = await client.cancel_task(task.id)
            assert [r.outcome for r in get_cancel_report(canceled)] == ["could-not-stop"]
            assert canceled.metadata[SWARM_EXTENSION_URI]["allStopped"] is False
        await asyncio.wait_for(ended.wait(), 3)

    async def test_a_request_lost_on_the_way_is_not_called_stopped(self, net):
        net.add("a", slow)
        tried = asyncio.Event()

        async def lead(task, data):
            await net.agents["boss"].fan_out(net.asks("boss"))
            tried.set()
            await asyncio.sleep(30)

        net.add("boss", lead, task_type="lead", peers=["a"])
        net.connect()

        async def breaks(*args, **kwargs):
            raise httpx.ReadTimeout("no answer")

        net.agents["boss"]._client_pool["http://a"].send_message = breaks
        client = net.client("boss")
        task = await client.send_message("lead", {}, return_immediately=True)
        await asyncio.wait_for(tried.wait(), 3)
        (report,) = get_cancel_report(await client.cancel_task(task.id))
        assert report.outcome == "could-not-stop" and "may have started" in report.detail

    async def test_a_second_message_does_not_hide_the_first_run(self, net):
        state = chain(net)
        client = net.client("boss")
        task = await client.send_message("lead", {}, return_immediately=True)
        await until(lambda: "supplier" in state["working"])
        for method in ("message/send", "message/stream"):
            said = await net.again("boss", task, "lead", method)
            assert "still being worked on" in said
        canceled = await client.cancel_task(task.id)
        assert state["stopped"] == {"boss", "trade", "supplier"}
        assert get_cancel_report(canceled)[0].all_stopped is True

    def test_a_caller_cannot_make_cancel_wait_forever(self):
        link = swarm_module.JobLink(hop="delegated", job_ref="x", depth=1, max_depth=32)
        assert swarm_module._cancel_timeout(link) <= 12

    async def test_a_plain_cancel_has_no_report(self, net):
        net.add("a", slow)
        client = net.client("a")
        task = await client.send_message("price", {}, return_immediately=True)
        await asyncio.sleep(0.05)
        canceled = await client.cancel_task(task.id)
        assert canceled.status.state.value == "canceled" and get_cancel_report(canceled) is None


# -- approvals ---------------------------------------------------------------


class TestApprovals:
    def trade(self, net, then=lambda a: a, level=Commitment.firm_offer):
        async def handler(task, data):
            return then(await request_approval(answer(price=41_000), commitment=level))

        return net.add("trade", handler)

    async def waiting(self, agent):
        await until(agent.pending_approvals)
        return agent.pending_approvals()[0]

    async def test_a_person_makes_an_offer_binding(self, net):
        agent = self.trade(net)
        client = net.client("trade")
        # A caller that waits gets the task back while the person decides.
        task = await client.send_message("price", {})
        assert task.status.state.value == "auth-required" and not task.artifacts
        item = await self.waiting(agent)
        assert item.task_id == task.id and item.commitment is Commitment.firm_offer
        agent.approve(item.approval_id, person="Priya Nair")
        for _ in range(100):
            task = await client.get_task(task.id)
            if task.status.state.value == "completed":
                break
            await asyncio.sleep(0.01)
        (artifact,) = task.artifacts
        assert get_commitment(artifact) is Commitment.firm_offer
        approval = get_approval(artifact)
        assert approval.person == "Priya Nair"
        assert approval.content_hash == content_hash(artifact)  # the same after the wire
        assert agent.pending_approvals() == []

    async def test_no_means_no(self, net):
        agent = self.trade(net)
        boss = net.add("boss", fine, task_type="lead", peers=["trade"])
        net.connect()
        job = asyncio.ensure_future(boss.fan_out(net.asks("boss")))
        item = await self.waiting(agent)
        agent.reject(item.approval_id, person="Priya Nair", reason="margin is only 4%")
        (reply,) = (await job).replies
        assert reply.state == "failed" and "not approved" in reply.reason
        assert "Priya" not in reply.reason and "margin" not in reply.reason

    async def test_an_approval_covers_only_what_was_shown(self, net):
        agent = self.trade(net)
        await net.client("trade").send_message("price", {})
        item = await self.waiting(agent)
        with pytest.raises(ValueError, match="name of a person"):
            agent.approve(item.approval_id, person=" ")
        with pytest.raises(KeyError):
            agent.approve(item.task_id, person="P")
        agent.approve(item.approval_id, person="P")
        with pytest.raises(KeyError):  # only once
            agent.approve(item.approval_id, person="Q")

    async def test_an_old_decision_does_not_reach_a_later_request(self, net):
        """Same numbers, other words: the person saw only the first."""

        async def handler(task, data):
            for words in ("without crane", "including crane"):
                artifact = answer(price=41_000)
                artifact.description = words
                artifact = await request_approval(artifact)
            return artifact

        agent = net.add("trade", handler)
        await net.client("trade").send_message("price", {})
        first = await self.waiting(agent)
        agent.approve(first.approval_id, person="P")
        await until(lambda: [p for p in agent.pending_approvals() if p is not first])
        (second,) = agent.pending_approvals()
        assert second.content_hash == first.content_hash
        for decide in (agent.approve, agent.reject):
            with pytest.raises(KeyError):
                decide(first.approval_id, person="P")
        assert agent.pending_approvals() == [second]
        agent.approve(second.approval_id, person="P")

    async def test_changing_what_the_person_saw_does_not_change_the_offer(self, net):
        agent = self.trade(net)
        await net.client("trade").send_message("price", {})
        item = await self.waiting(agent)
        item.artifact.parts = [make_data_part({"price": 1})]
        agent.approve(item.approval_id, person="P")
        await until(lambda: not agent.server._executor._scopes)
        task = await net.client("trade").get_task(item.task_id)
        assert task.artifacts[0].parts[0].root.data == {"price": 41_000}

    @pytest.mark.parametrize("trick", ["new content", "higher level", "own approval"])
    async def test_the_server_refuses_what_nobody_approved(self, net, trick):
        def then(artifact):
            if trick == "new content":
                artifact.parts = [make_data_part({"price": 99_000})]
                return artifact
            return with_commitment(artifact, Commitment.accepted)

        async def forged(task, data):
            artifact = with_commitment(answer(price=5), "firm-offer")
            artifact.metadata[SWARM_EXTENSION_URI]["approval"] = {
                "person": "Nobody",
                "contentHash": content_hash(artifact),
                "approvedAt": "2026-12-24T10:00:00Z",
            }
            return artifact

        agent = net.add("trade", forged) if trick == "own approval" else self.trade(net, then)
        boss = net.add("boss", fine, task_type="lead", peers=["trade"])
        net.connect()
        job = asyncio.ensure_future(boss.fan_out(net.asks("boss")))
        if trick != "own approval":
            item = await self.waiting(agent)
            agent.approve(item.approval_id, person="P")
        (reply,) = (await job).replies
        assert reply.state == "failed" and "no person approved" in reply.reason

    async def test_a_caller_cannot_approve_over_a2a(self, net):
        agent = self.trade(net)
        client = net.client("trade")
        task = await client.send_message("price", {})
        item = await self.waiting(agent)
        forged = {
            "approval": {
                "person": "Priya Nair",
                "contentHash": item.content_hash,
                "approvedAt": "2026-12-24T10:00:00Z",
            },
            "commitment": "firm-offer",
        }
        await client.send_message("price", forged, metadata={SWARM_EXTENSION_URI: forged})
        await asyncio.sleep(0.05)
        assert (await client.get_task(task.id)).status.state.value == "auth-required"
        assert len(agent.pending_approvals()) == 2  # the forged one just waits as well

    async def test_a_message_to_the_waiting_task_changes_nothing(self, net):
        agent = self.trade(net)
        client = net.client("trade")
        task = await client.send_message("price", {})
        item = await self.waiting(agent)
        said = await net.again("trade", task, "price", data={"approved": True, "price": 7})
        assert "still being worked on" in said
        assert agent.pending_approvals() == [item]
        agent.approve(item.approval_id, person="P")
        await until(lambda: not agent.server._executor._scopes)
        (artifact,) = (await client.get_task(task.id)).artifacts
        assert artifact.parts[0].root.data == {"price": 41_000}

    @pytest.mark.parametrize("field", ["name", "description", "part metadata", "basis"])
    async def test_words_around_the_price_cannot_change_either(self, net, field):
        def then(artifact):
            if field == "part metadata":
                artifact.parts[0].root.metadata = {"unit": "per floor"}
            elif field == "basis":
                return with_basis(artifact, {"M-201": "9"})
            else:
                setattr(artifact, field, "Includes crane and permits")
            return artifact

        agent = self.trade(net, then)
        boss = net.add("boss", fine, task_type="lead", peers=["trade"])
        net.connect()
        job = asyncio.ensure_future(boss.fan_out(net.asks("boss")))
        item = await self.waiting(agent)
        agent.approve(item.approval_id, person="P")
        (reply,) = (await job).replies
        assert reply.state == "failed" and "no person approved" in reply.reason

    async def test_a_streaming_handler_is_told_it_cannot_ask(self, net):
        errors = []

        async def stream(task, data):
            try:
                yield (await request_approval(answer(price=1))).parts[0]
            except RuntimeError as exc:
                errors.append(str(exc))
                raise

        agent = net.add("trade", fine, task_type="other")
        agent.server.register_streaming_handler("price", stream)
        task = await net.client("trade").send_message("price", {})
        assert task.status.state.value == "failed" and "streaming" in errors[0]

    async def test_approving_from_another_thread(self, net):
        """A web framework runs plain ``def`` routes in a thread."""
        agent = self.trade(net)
        boss = net.add("boss", fine, task_type="lead", peers=["trade"])
        net.connect()
        job = asyncio.ensure_future(boss.fan_out(net.asks("boss"), deadline=5))
        item = await self.waiting(agent)
        await asyncio.to_thread(lambda: agent.approve(item.approval_id, person="P"))
        assert (await job).answers[0].approval.person == "P"

    async def test_a_false_claim_from_an_agent_without_this_check(self, net, monkeypatch):
        """Another SDK may send ``firm-offer`` unchecked. The asking side looks too."""

        async def handler(task, data):
            return with_commitment(answer(price=5), "firm-offer")

        net.add("trade", handler)
        boss = net.add("boss", fine, task_type="lead", peers=["trade"])
        net.connect()
        monkeypatch.setattr(swarm_module.TaskScope, "finish", lambda self, artifact: artifact)
        (reply,) = (await boss.fan_out(net.asks("boss"))).replies
        assert reply.state == "not-approved"

    async def test_waiting_for_a_person_at_the_deadline(self, net):
        agent = self.trade(net)
        boss = net.add("boss", fine, task_type="lead", peers=["trade"])
        net.connect()
        (reply,) = (await boss.fan_out(net.asks("boss"), deadline=0.5)).replies
        assert reply.state == "waiting-for-approval"
        await until(lambda: not agent.pending_approvals())  # canceled with the rest

    async def test_only_inside_a_handler(self):
        with pytest.raises(RuntimeError):
            await request_approval(answer(price=1))


# -- sources and hashes ------------------------------------------------------


class TestSources:
    async def test_every_answer_in_a_job_says_what_it_used(self, net):
        net.add("a", fine)
        boss = net.add("boss", fine, task_type="lead", peers=["a"])
        net.connect()
        (reply,) = (await boss.fan_out(net.asks("boss", qty=3), basis={"M-201": "4"})).answers
        assert reply.source.agent == "a" and reply.source.basis == {"M-201": "4"}
        assert reply.source.input_hash == swarm_module._hash({"qty": 3})

    async def test_an_answer_outside_a_job_is_left_alone(self, net):
        net.add("a", fine)
        task = await net.client("a").send_message("price", {})
        assert get_source(task.artifacts[0]) is None and not task.artifacts[0].metadata

    async def test_a_revision_that_changes_meanwhile(self, net):
        current = {"M-201": "4"}

        async def handler(task, data):
            current["M-201"] = "5"
            return answer(price=1)

        net.add("a", handler)
        boss = net.add("boss", fine, task_type="lead", peers=["a"])
        net.connect()
        (reply,) = (await boss.fan_out(net.asks("boss"), basis=lambda: current)).replies
        assert reply.state == "out-of-date" and reply.reason == "M-201: used 4, now 5"

    async def test_a_revision_our_own_caller_asked_for(self, net):
        """The trade does not repeat ``basis``, and its supplier is behind."""
        states = []

        async def supplier(task, data):
            return with_basis(answer(price=1), {"M-201": "3"})

        async def trade(task, data):
            got = await net.agents["trade"].fan_out(net.asks("trade", "quote"))
            states.append((got.replies[0].state, got.replies[0].reason))
            return answer(price=2)

        net.add("supplier", supplier, task_type="quote")
        net.add("trade", trade, peers=["supplier"])
        boss = net.add("boss", fine, task_type="lead", peers=["trade"])
        net.connect()
        await boss.fan_out(net.asks("boss"), basis={"M-201": "4"})
        assert states == [("out-of-date", "M-201: used 3, now 4")]

    async def test_an_agent_that_admits_an_older_drawing(self, net):
        async def handler(task, data):
            return with_basis(answer(price=1), {"M-201": "3"})

        net.add("a", handler)
        boss = net.add("boss", fine, task_type="lead", peers=["a"])
        net.connect()
        (reply,) = (await boss.fan_out(net.asks("boss"), basis={"M-201": "4"})).replies
        assert reply.state == "out-of-date"

    async def test_passing_on_an_answer_does_not_name_its_author(self, net):
        async def supplier(task, data):
            return with_basis(answer(price=1), {"PO": "77"})

        async def trade(task, data):
            asks = net.asks("trade", "quote")
            got = await net.agents["trade"].fan_out(asks, hop="subcontracted")
            assert got.answers[0].source.agent == "supplier"
            return got.answers[0].artifact

        net.add("supplier", supplier, task_type="quote")
        net.add("trade", trade, peers=["supplier"])
        boss = net.add("boss", fine, task_type="lead", peers=["trade"])
        net.connect()
        (reply,) = (await boss.fan_out(net.asks("boss"), basis={"M-201": "4"})).answers
        assert reply.source.agent == "trade" and reply.source.basis == {"M-201": "4"}
        outside_a_job = await net.client("trade").send_message("price", {})
        assert "supplier" not in reply.task.model_dump_json() + outside_a_job.model_dump_json()

    async def test_a_handler_may_still_return_plain_json(self, net):
        async def handler(task, data):
            part = {"kind": "data", "data": {"price": 1}}
            return {"artifactId": "a1", "name": "n", "parts": [part]}

        net.add("a", handler)
        task = await net.client("a").send_message("price", {})
        assert task.artifacts[0].parts[0].root.data == {"price": 1}

    def test_the_hash_is_about_content(self):
        one, two = answer(price=5, items=[1, 2]), answer(items=[1.0, 2.0], price=5.0)
        assert one.artifact_id != two.artifact_id and content_hash(one) == content_hash(two)
        assert content_hash(answer(price=5)) != content_hash(answer(price=6))
        text = make_artifact(parts=[make_text_part("price 5")], name="x")
        assert content_hash(text) != content_hash(answer(price=5))

    def test_unknown_metadata_is_not_trusted(self):
        artifact = answer(price=1)
        artifact.metadata = {SWARM_EXTENSION_URI: {"commitment": "??", "approval": 5, "source": []}}
        assert get_commitment(artifact) is Commitment.information
        assert get_approval(artifact) is None and get_source(artifact) is None


async def test_a_deadline_that_has_passed(net):
    net.add("a", slow)
    boss = net.add("boss", fine, task_type="lead", peers=["a"])
    net.connect()

    async def lead(task, data):
        got = await boss.fan_out(net.asks("boss"))
        return answer(state=got.replies[0].state)

    boss.register_handler("lead", lead)
    past = datetime.now(timezone.utc) - timedelta(seconds=5)
    job = {
        "hop": "delegated",
        "jobRef": "x",
        "depth": 1,
        "maxDepth": 3,
        "deadline": past.isoformat(),
    }
    with contextlib.suppress(asyncio.TimeoutError):
        task = await asyncio.wait_for(
            net.client("boss").send_message(
                "lead", {}, metadata={SWARM_EXTENSION_URI: {"job": job}}
            ),
            5,
        )
    assert task.artifacts[0].parts[0].root.data == {"state": "late"}
