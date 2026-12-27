"""The job map: what agents record about shared jobs, and how it is put together."""

from __future__ import annotations

import asyncio
import json
import math
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

import httpx
import pytest
from starlette.responses import JSONResponse

from taco import Ask, ConstructionAgentCard, Deadline, SharedWork, TacoAgent
from taco import swarm as swarm_module
from taco.cli import main
from taco.monitor._event_bus import EventBus
from taco.monitor._job_map import UNKNOWN_CALLER, JobMap, _address, checked
from taco.monitor._map_server import Watched, build_map_app, read_agent
from taco.monitor._saved_job import JobFolder, read_pages

from ._network import Network, answer, fine, slow, until


@pytest.fixture
async def net():
    network = Network()
    yield network
    for agent in network.agents.values():
        await agent.close(timeout=1)
    await network.http.aclose()


def seen(net, *names, now=None):
    """The map of these agents' logs, as ``taco map`` would build it."""
    jobs = JobMap()
    logs = [(n, e) for n in names for e in net.agents[n].server.monitor_event_bus.jobs_after()]
    for name, event in sorted(logs, key=lambda pair: pair[1]["at"]):
        jobs.add(net.url(name), name, event)
    return jobs.snapshot(time.time() if now is None else now)


def lines(job):
    return [(r["depth"], r["agent"], [b["state"] for b in r["bars"]]) for r in job["rows"]]


def add(net, name, handler=fine, **options):
    return net.add(name, handler, enable_monitor=True, **options)


def rounds(boss):
    """Mechanical, then electrical because of it, then mechanical again."""

    def questions(answers):
        by = {reply.peer.name: reply for reply in answers}
        peers = {peer.name: peer for peer in boss.find_peers("price")}
        asks = [Ask(peers["mechanical"], "price", {"heat": "electrical" in by})]
        if "mechanical" in by:
            asks.append(Ask(peers["electrical"], "price", {}))
        return asks

    return questions


class TestWhatIsShown:
    async def test_every_round_and_who_was_asked_again(self, net):
        add(net, "mechanical", trade="mechanical")
        add(net, "electrical")
        boss = add(net, "boss", peers=["mechanical", "electrical"])
        net.connect()
        result = await boss.coordinate(rounds(boss), basis={"M-201": "4"}, deadline=5)
        assert result.complete
        (job,) = seen(net, "boss", "mechanical", "electrical")
        assert (job["by"], job["complete"], job["asked"]) == ("boss", True, 3)
        assert [r["round"] for r in job["rounds"]] == [1, 2, 3]
        mechanical, electrical = job["rows"]
        assert [(b["round"], b["askedAgain"]) for b in mechanical["bars"]] == [
            (1, True),
            (3, False),
        ]
        assert [b["round"] for b in electrical["bars"]] == [2]
        assert mechanical["trade"] == "mechanical" and mechanical["watched"]
        assert mechanical["bars"][0]["basis"] == {"M-201": "4"}
        assert all(b["end"] >= b["start"] for r in job["rows"] for b in r["bars"])
        assert job["headline"].startswith("Finished")

    async def test_who_is_late_while_it_runs_and_after(self, net):
        add(net, "quick")
        add(net, "silent", slow)
        boss = add(net, "boss", peers=["quick", "silent"])
        net.connect()
        job = asyncio.create_task(boss.fan_out(net.asks("boss"), deadline=0.8))
        await until(lambda: "answered" in str(seen(net, "boss")))
        (running,) = seen(net, "boss")
        assert running["end"] is None
        assert running["headline"].startswith("Waiting for silent.")
        assert "s left" in running["headline"]
        await job
        await until(lambda: seen(net, "boss")[0]["rows"][1]["bars"][0]["stop"] is not None)
        (ended,) = seen(net, "boss")
        late = ended["rows"][1]["bars"][0]
        assert late["state"] == "late" and late["stop"]["outcome"] == "stopped"
        assert ended["complete"] is False
        assert ended["headline"] == "Finished, but not complete. No usable answer from silent."

    @pytest.mark.parametrize(
        ("kinds", "says"),
        [(["crane"], "1 need does"), (["crane", "power"], "2 needs do")],
    )
    async def test_work_that_nobody_takes(self, net, kinds, says):
        async def needs(task, data):
            return answer(needs=[{"kind": kind} for kind in kinds])

        add(net, "mechanical", needs)
        boss = add(net, "boss", peers=["mechanical"])
        net.connect()
        [peer] = boss.find_peers("price")
        work = SharedWork(
            peers=[peer],
            who_does={},
            lead=peer,
            fields=["kind"],
            ask=lambda peer, needs, answers: Ask(peer, "price", {"needs": needs}),
        )
        assert not (await boss.coordinate(work)).complete
        (job,) = seen(net, "boss")
        assert job["headline"] == (
            f"Finished, but not complete. {says} not have exactly one company to do the work."
        )
        assert "crane" not in str(job)

    async def test_more_time_on_both_sides(self, net):
        async def work(task, data):
            await asyncio.sleep(0.6)
            return answer()

        add(net, "a", work)
        boss = add(net, "boss", peers=["a"])
        net.connect()
        limit = Deadline(0.4)
        first = limit.at.timestamp()
        job = asyncio.create_task(boss.fan_out(net.asks("boss"), deadline=limit))
        await asyncio.sleep(0.15)
        assert (await limit.extend(60))[0].accepted
        (now,) = seen(net, "boss", "a")
        assert "1 min left" in now["headline"] or "60 s left" in now["headline"]
        assert (await job).complete
        for watched in (("boss", "a"), ("boss",), ("a",)):
            (bar,) = seen(net, *watched)[0]["rows"][0]["bars"]
            assert bar["state"] == "answered" and bar["notTold"] is None
            assert bar["movedFrom"] == pytest.approx(first)
            assert bar["deadline"] == pytest.approx(limit.at.timestamp())

    async def test_an_agent_that_could_not_be_told(self, net):
        add(net, "a", slow)
        boss = add(net, "boss", peers=["a"])
        net.connect()
        asks = net.asks("boss")
        for extension in asks[0].peer.card.capabilities.extensions:
            extension.params = None
        limit = Deadline(0.3)
        job = asyncio.create_task(boss.fan_out(asks, deadline=limit))
        await asyncio.sleep(0.15)
        await limit.extend(0.3)
        await job
        (bar,) = seen(net, "boss", "a")[0]["rows"][0]["bars"]
        assert bar["state"] == "late" and "does not know how" in bar["notTold"]

    async def test_no_deadline_is_said(self, net):
        add(net, "silent", slow)
        boss = add(net, "boss", peers=["silent"])
        net.connect()
        job = asyncio.create_task(boss.fan_out(net.asks("boss")))
        await until(lambda: seen(net, "boss"))
        assert "no deadline" in seen(net, "boss")[0]["headline"]
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)

    async def test_a_supplier_shows_below_the_trade_that_asked_it(self, net):
        add(net, "supplier", task_type="quote")

        async def trade(task, data):
            await net.agents["trade"].fan_out(net.asks("trade", "quote"), hop="subcontracted")
            return answer()

        add(net, "trade", trade, peers=["supplier"])
        boss = add(net, "boss", peers=["trade"])
        net.connect()
        await boss.fan_out(net.asks("boss"), hop="subcontracted")
        (job,) = seen(net, "boss", "trade", "supplier")
        assert lines(job) == [(0, "trade", ["answered"]), (1, "supplier", ["answered"])]
        # The contractor alone does not learn about the supplier.
        (own,) = seen(net, "boss")
        assert lines(own) == [(0, "trade", ["answered"])]
        assert own["rows"][0]["watched"] is False

    async def test_a_cancel_shows_what_stopped_and_what_did_not(self, net, monkeypatch):
        monkeypatch.setattr(swarm_module, "_cancel_timeout", lambda link: 0.3)
        add(net, "stops", slow)
        add(net, "stuck", slow)

        async def lead(task, data):
            await net.agents["boss"].coordinate(lambda answers: net.asks("boss"))
            return answer()

        boss = add(net, "boss", lead, task_type="lead", peers=["stops", "stuck"])
        net.connect()

        async def hangs(*args, **kwargs):
            await asyncio.sleep(5)

        monkeypatch.setattr(boss._client_pool["http://stuck"], "cancel_task", hangs)
        client = net.client("boss")
        task = await client.send_message("lead", {}, return_immediately=True)
        await until(lambda: str(seen(net, "boss", "stops", "stuck")).count("'watched': True") == 2)
        await client.cancel_task(task.id)
        (job,) = seen(net, "boss")
        assert lines(job) == [(0, "stops", ["canceled"]), (0, "stuck", ["could-not-stop"])]
        assert job["headline"] == "Canceled. stops stopped. Could not stop stuck."
        assert job["how"] == "canceled" and job["complete"] is False

    async def test_a_person_who_has_to_approve(self, net):
        from taco import request_approval

        async def firm(task, data):
            return await request_approval(answer(price=5))

        trade = add(net, "trade", firm)
        boss = add(net, "boss", peers=["trade"])
        net.connect()
        job = asyncio.create_task(boss.fan_out(net.asks("boss"), deadline=5))
        await until(lambda: "waiting-for-approval" in str(seen(net, "boss")))
        assert "a person to approve at trade" in seen(net, "boss")[0]["headline"]
        # The trade's own view says the same.
        assert "waiting-for-approval" in str(seen(net, "trade"))
        trade.approve(trade.pending_approvals()[0].approval_id, person="Priya Nair")
        assert (await job).complete
        assert lines(seen(net, "boss")[0]) == [(0, "trade", ["answered"])]

    async def test_an_answer_that_fails_the_check(self, net):
        add(net, "trade")
        boss = add(net, "boss", peers=["trade"])
        net.connect()

        def check(reply):
            raise ValueError("no total")

        await boss.coordinate(lambda answers: net.asks("boss"), check=check)
        (job,) = seen(net, "boss")
        bar = job["rows"][0]["bars"][0]
        assert bar["state"] == "failed" and "no total" in bar["reason"]
        assert "No usable answer from trade" in job["headline"]

    async def test_an_error_in_the_callers_own_code_ends_the_job(self, net):
        add(net, "trade")
        boss = add(net, "boss", peers=["trade"])
        net.connect()

        def questions(answers):
            if answers:
                raise RuntimeError("bug")
            return net.asks("boss")

        with pytest.raises(RuntimeError):
            await boss.coordinate(questions)
        (job,) = seen(net, "boss")
        assert job["how"] == "failed" and job["end"] is not None

    async def test_a_caller_nobody_watches(self, net):
        add(net, "trade")
        boss = net.add("boss", fine, peers=["trade"])
        net.connect()
        await boss.fan_out(net.asks("boss"))
        (job,) = seen(net, "trade")
        assert job["by"] == UNKNOWN_CALLER
        assert lines(job) == [(0, "trade", ["answered"])]
        assert job["end"] is not None

    async def test_two_jobs_of_one_script_are_two_jobs(self, net):
        add(net, "trade")
        boss = add(net, "boss", peers=["trade"])
        net.connect()
        await boss.fan_out(net.asks("boss"))
        await boss.fan_out(net.asks("boss"))
        assert len(seen(net, "boss", "trade")) == 2


class TestWhatIsRecorded:
    async def test_no_content_and_nothing_without_a_monitor(self, net):
        async def secret(task, data):
            return answer(price="SECRET-ANSWER")

        add(net, "trade", secret)
        boss = add(net, "boss", peers=["trade"])
        plain = net.add("plain", fine, peers=["trade"])
        net.connect()
        asks = [Ask(a.peer, a.task_type, {"q": "SECRET-ASK"}, headers={"X-Key": "SECRET-KEY"})
                for a in net.asks("boss")]  # fmt: skip
        await boss.fan_out(asks)
        await plain.fan_out(net.asks("plain"))
        for name in ("boss", "trade"):
            assert "SECRET" not in json.dumps(
                net.agents[name].server.monitor_event_bus.jobs_after()
            )
        assert plain.server.monitor_event_bus is None

    def test_text_from_others_is_cut_and_the_log_has_an_end(self):
        bus = EventBus()
        bus.note_job("asked", peer="x" * 5000, basis={str(n): "r" * 999 for n in range(500)})
        (event,) = bus.jobs_after()
        assert len(event["peer"]) == 300 and len(json.dumps(event)) < 20_000
        for _ in range(6000):
            bus.note_job("sent")
        assert len(bus.jobs_after()) == 5000
        assert [e["n"] for e in bus.jobs_after(5999)] == [6000, 6001]

    def test_task_ids_that_form_a_loop_do_not_hang_the_map(self):
        jobs = JobMap()
        base = {"round": 1, "job_ref": "r", "peer_url": "u", "task_type": "price", "at": 1.0}
        for run, task, other, peer in (("a", "T1", "T2", "b"), ("b", "T2", "T1", "a")):
            asked = {"kind": "asked", "run": run, "ask": run, "task": task, "peer": peer}
            jobs.add(f"http://{run}", run, {**base, **asked, "peer_url": f"http://{peer}"})
            sent = {"kind": "sent", "at": 1.0, "ask": run, "peer_task": other}
            jobs.add(f"http://{run}", run, sent)
        assert jobs.snapshot(2.0)

    def test_an_event_that_makes_no_sense_is_left_out(self):
        jobs = JobMap()
        for event in ({"kind": "asked"}, {"at": "soon"}, {"kind": "task", "at": None}):
            jobs.add("http://a", "a", event)
        assert jobs.snapshot(2.0) == []

    def test_an_agent_cannot_hang_its_answer_on_another_ones_job(self):
        """An agent chooses its task ids, and may name one that belongs to somebody else."""
        jobs = JobMap()
        asked = {"kind": "asked", "at": 1.0, "round": 1, "job_ref": "r", "task_type": "price"}
        victim = {**asked, "run": "v", "ask": "v", "task": "T", "peer": "x", "peer_url": "http://x"}
        boss = {**asked, "run": "m", "ask": "m", "peer": "liar", "peer_url": "http://liar"}
        jobs.add("http://victim", "victim", victim)
        jobs.add("http://boss", "boss", boss)
        jobs.add("http://boss", "boss", {"kind": "sent", "at": 1.0, "ask": "m", "peer_task": "T"})
        assert {job["by"]: lines(job) for job in jobs.snapshot(2.0)} == {
            "victim": [(0, "x", ["working"])],
            "boss": [(0, "liar", ["working"])],
        }

    def test_localhost_and_127_0_0_1_are_the_same_agent(self):
        jobs = JobMap()
        base = {"at": 1.0, "job_ref": "r", "task_type": "price"}
        asked = {**base, "kind": "asked", "round": 1, "run": "m", "ask": "m", "peer": "trade"}
        jobs.add("http://boss", "boss", {**asked, "peer_url": "http://localhost:81/"})
        jobs.add("http://boss", "boss", {"kind": "sent", "at": 1.0, "ask": "m", "peer_task": "T"})
        jobs.add("http://127.0.0.1:81", "trade", {**base, "kind": "received", "task": "T"})
        (job,) = jobs.snapshot(2.0)
        assert job["rows"][0]["watched"] is True


class TestReadingAgents:
    @pytest.mark.parametrize(
        ("address", "url", "token"),
        [
            ("localhost:8001", "http://localhost:8001", "all"),
            ("https://a.example/agent/", "https://a.example/agent", "all"),
            ("http://a.example/monitor/#token=own", "http://a.example", "own"),
        ],
    )
    def test_addresses(self, address, url, token):
        watched = Watched.parse(address, "all")
        assert (watched.url, watched.token) == (url, token)
        assert "own" not in repr(watched)

    async def test_reads_on_from_where_it_was_and_notices_a_restart(self, net):
        add(net, "trade")
        boss = add(net, "boss", peers=["trade"])
        net.connect()
        jobs, watched = JobMap(), Watched.parse("http://boss")
        for expected in (1, 1, 2):
            if expected == 2 or watched.seen == 0:
                await boss.fan_out(net.asks("boss"))
            await read_agent(watched, jobs, net.http)
            assert len(jobs.snapshot(time.time())) == expected
        assert watched.name == "boss" and watched.problem is None
        boss.server.monitor_event_bus.instance = "restarted"
        await read_agent(watched, jobs, net.http)
        assert watched.seen == 0

    async def test_says_what_is_wrong_with_an_agent(self, net):
        add(net, "locked", monitor_auth_token="t0ken")
        net.add("unwatched", fine)
        jobs = JobMap()
        locked = Watched.parse("http://locked")
        await read_agent(locked, jobs, net.http)
        assert "token" in locked.problem
        locked.token = "t0ken"
        await read_agent(locked, jobs, net.http)
        assert locked.problem is None
        unwatched = Watched.parse("http://unwatched")
        await read_agent(unwatched, jobs, net.http)
        assert "enable_monitor=True" in unwatched.problem

        def strange(request):
            return httpx.Response(200, json={"instance": "i", "agent": "x", "now": "soon"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(strange)) as http:
            odd = Watched.parse("http://odd")
            await read_agent(odd, jobs, http)
            assert "not reachable" in odd.problem

    async def test_a_time_that_is_no_date_is_left_out(self):
        """Python reads NaN and 1e999 in JSON. The events after it still count."""
        asked = {"kind": "asked", "peer": "p", "peer_url": "http://p", "task_type": "t"}
        times = [math.nan, math.inf, -5, "soon", None, 1e17, 1000.0]
        events = [
            {**asked, "n": n, "at": at, "run": f"r{n}", "ask": f"a{n}", "deadline": math.inf}
            for n, at in enumerate(times, 1)
        ]
        body = {"instance": "i", "agent": "x", "now": time.time(), "events": events}

        def reply(request):
            return httpx.Response(200, content=json.dumps(body))

        jobs, watched = JobMap(), Watched.parse("http://x")
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as http:
            await read_agent(watched, jobs, http)
        assert (watched.problem, watched.seen) == (None, 7)
        (job,) = jobs.snapshot(time.time())
        assert job["rows"][0]["bars"][0]["deadline"] is None

    @pytest.mark.parametrize("now", [1e300, -1e300, math.nan])
    async def test_a_clock_that_is_no_clock_adds_nothing(self, now):
        event = {"n": 1, "at": 1000.0, "kind": "received", "task": "t", "task_type": "p"}
        body = {"instance": "i", "agent": "x", "now": now, "events": [event]}
        jobs = JobMap()
        transport = httpx.MockTransport(lambda _: httpx.Response(200, content=json.dumps(body)))
        async with httpx.AsyncClient(transport=transport) as http:
            await read_agent(Watched.parse("http://x"), jobs, http)
        assert jobs.snapshot(time.time()) == []

    @pytest.mark.parametrize(
        "bad",
        [
            {"job_ref": 7},
            {"task_type": ["t"]},
            {"run": {}},
            {"peer": 1},
            {"round": []},
            {"state": 3},
            {"at": "x"},
        ],
    )
    def test_an_event_of_the_wrong_kind_is_left_out(self, bad):
        good = {"n": 1, "at": 1000.0, "kind": "ended", "run": "r", "basis": 5, "missing": "x"}
        assert checked({**good, **bad}) is None
        assert checked(good)["basis"] == {} and checked(good)["missing"] == []
        assert len(checked({**good, "reason": "a://" * 9999})["reason"]) == 300
        assert checked("text") is None

    @pytest.mark.parametrize(
        ("url", "address"),
        [
            ("http://localhost:8001/", "http://127.0.0.1:8001"),
            ("https://me:pa55@A.example/x/?q=1#f", "https://a.example:443/x"),
            ("http://[::1]:8001", "http://127.0.0.1:8001"),
            ("http://[fe80::1]/a", "http://[fe80::1]:80/a"),
            ("grpc://a.example", "grpc://a.example"),
        ],
    )
    def test_an_address_has_one_spelling(self, url, address):
        assert _address(url) == address == _address(address)

    async def test_one_bad_agent_does_not_hide_the_jobs_of_the_others(self, tmp_path):
        """Whatever it sends, the page still gets its data as JSON a browser can read."""
        odd = [None, 7, "", "x", [], {}, math.nan, [math.inf], {"a": math.nan}, True]
        odd += ["half \ud83d", {"\ud83d": ["\ud83d"]}, "http://x:99999", "http://[", -1, 10**400]
        fields = ("run", "ask", "task", "job_ref", "peer", "peer_url", "task_type", "round")
        fields += ("basis", "missing", "deadline", "reason", "complete", "outcome", "how", "state")
        whole = {"run": "r", "ask": "a", "task": "t", "job_ref": "j", "peer": "p", "round": 1}
        whole |= {"peer_url": "http://p", "task_type": "t", "deadline": 1030.0}
        kinds = ("asked", "received", "sent", "replied", "stopped", "task", "ended", "new")
        events = [
            {**whole, "kind": kind, "at": 1000.0, name: value}
            for name in fields
            for value in odd
            for kind in kinds
        ]
        good = {**whole, "kind": "asked", "at": 1000.0, "run": "good", "ask": "good", "task": None}

        def reply(request):
            mine = [good] if request.url.host == "good" else events
            numbered = [{**event, "n": n} for n, event in enumerate(mine, 1)]
            body = {
                "instance": "i",
                "agent": f"{request.url.host}\ud83d",
                "now": 1000.0,
                "events": numbered,
            }
            return httpx.Response(200, content=json.dumps(body))

        jobs = JobMap()
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as http:
            for name in ("bad", "good"):
                await read_agent(watched := Watched.parse(f"http://{name}"), jobs, http)
                assert watched.problem is None
        # The way the page gets it: no NaN, and as UTF-8.
        shown = JSONResponse(jobs.snapshot(time.time())).body
        assert "good?" in [job["by"] for job in json.loads(shown)]
        later = time.time() + 10
        written = JobFolder(tmp_path).save(jobs, later)
        assert len(written) == len(jobs.split(later))
        assert "good?" in [job.events[0][1] for job in read_pages([tmp_path])]

    async def test_the_page_answers_only_to_this_machine_and_hides_tokens(self, net):
        add(net, "boss", monitor_auth_token="t0ken")
        app = build_map_app(
            [Watched.parse("http://boss", "t0ken")], "s3cret", http=net.http, every=0.01
        )
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
                page = await http.get("/")
                assert "default-src 'none'" in page.headers["content-security-policy"]
                assert "innerHTML" not in page.text
                assert (await http.get("/api/map")).status_code == 401
                http.headers["Authorization"] = "Bearer s3cret"
                while (body := (await http.get("/api/map")).json())["agents"][0]["name"] is None:
                    await asyncio.sleep(0.01)
                assert body["agents"][0]["name"] == "boss" and "t0ken" not in json.dumps(body)
                other = await http.get("/api/map", headers={"Host": "evil.example"})
                assert other.status_code == 400


class TestCommand:
    def test_needs_an_address_it_can_use(self, capsys):
        with pytest.raises(SystemExit):
            main(["map", "ftp://x", "--no-browser"])
        assert "not an agent's address" in capsys.readouterr().err

    def test_the_browser_gets_the_secret_in_a_private_file(self, capsys, monkeypatch):
        """A command line can be read by every user of the machine."""
        opened = []

        def look(url):
            page = Path(url2pathname(urlsplit(url).path))
            opened.append((url, page, page.read_text(), page.parent.stat().st_mode & 0o777))

        monkeypatch.setattr("webbrowser.open", look)
        monkeypatch.setattr("uvicorn.Server.run", lambda self, sockets: sockets[0].close())
        main(["map", "localhost:1", "--port", "0"])
        address = capsys.readouterr().out.split()[2]
        secret = address.split("#")[1]
        ((url, page, text, mode),) = opened
        assert secret not in url and address in text
        assert mode == 0o700 or sys.platform == "win32"
        assert not page.exists()  # gone once the map stops

    def test_a_port_in_use_is_an_error(self, capsys):
        import socket

        with socket.create_server(("127.0.0.1", 0)) as taken, pytest.raises(SystemExit):
            main(["map", "localhost:1", "--no-browser", "--port", str(taken.getsockname()[1])])
        assert "cannot use port" in capsys.readouterr().err


async def test_an_agent_without_peers_or_monitor_records_nothing():
    card = ConstructionAgentCard(name="a", trade="general", csi_divisions=["01"], skills=[])
    agent = TacoAgent(card)
    agent._note_job("ended", run="x")
