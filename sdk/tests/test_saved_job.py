"""Saved jobs: the page, what it plays, and what is read back from it."""

from __future__ import annotations

import asyncio
import json
import math
import sys
import time

import httpx
import pytest

from taco import Deadline
from taco.cli import main
from taco.monitor._job_map import JobMap
from taco.monitor._map_server import Watched, build_map_app
from taco.monitor._saved_job import (
    _PAGE,
    JobFolder,
    SavedJob,
    file_name,
    jobs_of,
    read_page,
    read_pages,
    saved_page,
)

from ._network import answer, slow
from .test_job_map import add, lines, net, rounds  # noqa: F401  (net is a fixture)


def job_map(net, *names):  # noqa: F811
    """The logs in the order in which ``taco map`` reads them: agent by agent."""
    jobs = JobMap()
    for name in names:
        for event in net.agents[name].server.monitor_event_bus.jobs_after():
            jobs.add(net.url(name), name, event)
    return jobs


def content(page):
    return json.loads(_PAGE.search(page)[1])


def replayed(net, *names):  # noqa: F811
    ((_, saved),) = jobs_of(job_map(net, *names), time.time())
    return content(saved_page([saved]))["jobs"][0]


async def supplied(net):  # noqa: F811
    """The boss asks a trade, which asks its own supplier."""
    add(net, "supplier", task_type="quote")

    async def trade(task, data):
        await net.agents["trade"].fan_out(net.asks("trade", "quote"), hop="subcontracted")
        return answer()

    add(net, "trade", trade, peers=["supplier"])
    boss = add(net, "boss", peers=["trade"])
    net.connect()
    await boss.fan_out(net.asks("boss"), hop="subcontracted")


def made_up(run="r1", *, start=1000.0, who="boss", reason=None, state="answered"):
    """A job of one question that takes ten seconds."""
    url = "http://boss:80"
    asked = {
        "n": 1, "at": start, "kind": "asked", "run": run, "ask": f"{run}-a", "round": 1,
        "peer": "trade", "peer_url": "http://user:pa55@trade/x?key=k3y", "task_type": "price",
        "job_ref": run, "deadline": start + 30,
    }  # fmt: skip
    replied = {
        "n": 2, "at": start + 10, "kind": "replied", "ask": f"{run}-a", "state": state,
        "reason": reason,
    }  # fmt: skip
    ended = {"n": 3, "at": start + 10, "kind": "ended", "run": run, "how": "settled"}
    return [(url, who, asked), (url, who, replied), (url, who, {**ended, "complete": True})]


class TestReplay:
    async def test_every_step_is_there_and_the_last_one_is_the_live_map(self, net):  # noqa: F811
        add(net, "mechanical")
        add(net, "electrical")
        boss = add(net, "boss", peers=["mechanical", "electrical"])
        net.connect()
        await boss.coordinate(rounds(boss), deadline=5)
        names = ("boss", "mechanical", "electrical")
        (live,) = job_map(net, *names).snapshot(time.time())
        one = replayed(net, *names)
        assert lines(one["job"]) == lines(live)
        assert one["says"][0][1]["headline"].startswith("Waiting for mechanical.")
        assert one["says"][-1][1]["headline"] == live["headline"]
        first, again = one["job"]["rows"][0]["bars"]
        states = [(now["state"], now["askedAgain"]) for _, now in one["history"][first["id"]]]
        assert states == [("working", False), ("answered", False), ("answered", True)]
        assert one["history"][again["id"]][0][0] == again["start"]
        for bars in (row["bars"] for row in one["job"]["rows"]):
            for bar in bars:
                assert {**bar, **one["history"][bar["id"]][-1][1]} == bar

    async def test_when_the_deadline_moved(self, net):  # noqa: F811
        async def work(task, data):
            await asyncio.sleep(0.5)
            return answer()

        add(net, "trade", work)
        boss = add(net, "boss", peers=["trade"])
        net.connect()
        limit = Deadline(0.4)
        job = asyncio.create_task(boss.fan_out(net.asks("boss"), deadline=limit))
        await asyncio.sleep(0.15)
        await limit.extend(5)
        await job
        one = replayed(net, "boss", "trade")
        (changes,) = one["history"].values()
        seen = [(now["state"], now["deadline"] - limit.at.timestamp()) for _, now in changes]
        assert [state for state, _ in seen] == ["working", "working", "answered"]
        assert [round(left, 2) for _, left in seen] == [-5, 0, 0]

    async def test_a_supplier_is_never_a_job_of_its_own(self, net):  # noqa: F811
        """The trade learns the supplier's task id only with the reply."""
        await supplied(net)
        one = replayed(net, "boss", "trade", "supplier")
        assert lines(one["job"]) == [(0, "trade", ["answered"]), (1, "supplier", ["answered"])]
        shown = {bar["id"] for row in one["job"]["rows"] for bar in row["bars"]}
        assert set(one["history"]) == shown

    def test_the_seconds_left_count_down_between_the_steps(self):
        one = content(saved_page([SavedJob(made_up(), 1010.0)]))["jobs"][0]
        left = [now["headline"].split(". ")[1] for _, now in one["says"][:-1]]
        assert left[0] == "30 s left." and "25 s left." in left and left[-1] == "20 s left."

    def test_a_long_job_has_fewer_steps_but_ends_the_same(self):
        events = made_up()[:1]
        url, who, asked = events[0]
        for n in range(1500):
            at = 1000.0 + n
            events.append((url, who, {"n": n, "at": at, "kind": "waiting", "ask": "r1-a",
                                      "for_approval": n % 2}))  # fmt: skip
        events += [(url, who, {**e, "at": 3000.0}) for _, _, e in made_up()[1:]]
        began = time.monotonic()
        one = content(saved_page([SavedJob(events, 3000.0)]))["jobs"][0]
        assert time.monotonic() - began < 20
        (known,) = one["history"].values()
        assert len(known) <= 400 and known[-1][1]["state"] == "answered"


class TestPage:
    def test_text_from_agents_cannot_leave_the_data(self):
        bad = "</script><script>alert(1)</script><!--SAVED-->"
        events = made_up(who=bad, reason=bad, state="failed")
        page = saved_page([SavedJob(events, 1010.0)])
        assert bad not in page and page.count("</script>") == 2
        assert content(page)["jobs"][0]["job"]["by"] == bad

    def test_loads_and_sends_nothing(self):
        page = saved_page([SavedJob(made_up(), 1010.0)])
        assert "default-src 'none'" in page and "connect-src" not in page

    def test_a_password_in_an_address_is_not_saved(self):
        ((_, saved),) = jobs_of(JobMap(made_up()), 1010.0)
        page = saved_page([saved])
        assert "http://trade:80/x" in page and "pa55" not in page and "k3y" not in page

    def test_a_login_or_token_in_a_reason_is_not_saved(self):
        reason = "HTTPStatusError: 401 for url 'https://me:pa55@trade.example/a?key=k3y' (see docs)"
        events = made_up(reason=reason, state="failed")
        events[2][2].update(missing=["http://me:pa55@late.example/#token=k3y"], new_field="k3y")
        ((_, saved),) = jobs_of(JobMap(events), 1010.0)
        page = saved_page([saved])
        assert "pa55" not in page and "k3y" not in page
        assert "401 for url 'https://trade.example/a (see docs)" in page
        assert "http://late.example/" in page

    def test_file_names_are_only_names(self):
        job = {"by": "../../Étage & Co. <x>", "start": 0.0}
        assert file_name(job, "ab").endswith("-tage-co-x-ab.html")
        assert file_name({"by": "建設", "start": 0.0}).endswith("-job.html")


class TestFolder:
    def test_saves_once_it_is_quiet_and_again_when_it_goes_on(self, tmp_path):
        folder, jobs = JobFolder(tmp_path / "jobs"), JobMap(made_up()[:1])
        assert folder.save(jobs, 1001.0) == []
        (path,) = folder.save(jobs, 1003.0)
        assert folder.save(jobs, 1004.0) == []
        (one,) = read_page(path)
        assert one.at == 1003.0 and len(one.events) == 1
        assert content(path.read_text())["jobs"][0]["until"] == 1003.0
        for event in made_up()[1:]:
            jobs.add(*event)
        assert folder.save(jobs, 1020.0) == [path]
        assert content(path.read_text())["jobs"][0]["job"]["complete"] is True
        assert list(folder.folder.iterdir()) == [path]
        assert path.stat().st_mode & 0o777 == 0o600 or sys.platform == "win32"

    def test_a_later_map_does_not_forget_what_is_saved(self, tmp_path):
        """An agent keeps only its newest events, and each read shifts its clock a little."""
        (path,) = JobFolder(tmp_path).save(JobMap(made_up()), 1020.0)
        partly = [(u, a, {**e, "at": e["at"] + 0.004}) for u, a, e in made_up()[:1]]
        assert JobFolder(tmp_path).save(JobMap(partly), 1020.0) == [path]
        (one,) = read_page(path)
        assert [e["kind"] for _, _, e in one.events] == ["asked", "replied", "ended"]

    def test_a_job_that_cannot_be_saved_is_said_once_and_stops_nothing(self, tmp_path, caplog):
        jobs = JobMap([*made_up("bad", reason=math.nan), *made_up("good", start=2000.0)])
        folder = JobFolder(tmp_path)
        assert len(folder.save(jobs, 3000.0)) == 1
        assert folder.save(jobs, 3001.0) == []
        assert caplog.text.count("Could not save the job of boss") == 1
        assert not list(tmp_path.glob(".saving*"))

    @pytest.mark.parametrize("address", [7, None, "http://trade:port/"])
    def test_an_address_nobody_can_read_does_not_stop_the_others(self, address, tmp_path):
        url, who, asked = made_up("bad")[0]
        jobs = JobMap([(url, who, {**asked, "peer_url": address}), *made_up("good", start=2000.0)])
        written = JobFolder(tmp_path).save(jobs, 3000.0)
        assert any(len(read_page(path)[0].events) == 3 for path in written)

    def test_a_time_that_is_no_date_does_not_stop_the_others(self, tmp_path, caplog):
        jobs = JobMap([*made_up("bad", start=1e17), *made_up("good", start=2000.0)])
        assert len(JobFolder(tmp_path).save(jobs, 3000.0, quiet=-math.inf)) == 1
        assert "Could not save the job of boss" in caplog.text

    async def test_the_map_saves_by_itself_and_at_the_end(self, net, tmp_path):  # noqa: F811
        add(net, "silent", slow)
        boss = add(net, "boss", peers=["silent"])
        net.connect()
        asking = asyncio.create_task(boss.fan_out(net.asks("boss")))
        app = build_map_app(
            [Watched.parse("http://boss")],
            "s3cret",
            http=net.http,
            every=0.01,
            folder=JobFolder(tmp_path),
        )
        auth = {"Authorization": "Bearer s3cret"}
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
                while not (jobs := (await http.get("/api/map", headers=auth)).json()["jobs"]):
                    await asyncio.sleep(0.01)
                job = {"job": jobs[0]["id"]}
                assert (await http.get("/api/saved", params=job)).status_code == 401
                none = await http.get("/api/saved", params={"job": "x"}, headers=auth)
                assert none.status_code == 404
                got = (await http.get("/api/saved", params=job, headers=auth)).json()
                assert got["name"].endswith("-boss.html")
                assert content(got["page"])["jobs"][0]["job"]["end"] is None
        (path,) = tmp_path.iterdir()
        assert content(path.read_text())["jobs"][0]["job"]["end"] is None
        asking.cancel()
        await asyncio.gather(asking, return_exceptions=True)


class TestReplayCommand:
    def test_puts_a_folder_on_one_page(self, tmp_path, capsys, monkeypatch):
        opened = []
        monkeypatch.setattr("webbrowser.open", opened.append)
        jobs = JobMap([*made_up("one"), *made_up("two", start=2000.0)[:1]])
        assert len(JobFolder(tmp_path).save(jobs, 2005.0)) == 2
        out = tmp_path / "out" / "both.html"
        out.parent.mkdir()
        main(["replay", str(tmp_path), "-o", str(out)])
        assert opened == [out.as_uri()] and str(out) in capsys.readouterr().out
        assert out.stat().st_mode & 0o777 == 0o600 or sys.platform == "win32"
        two, one = content(out.read_text())["jobs"]
        assert (two["job"]["start"], one["job"]["start"]) == (2000.0, 1000.0)
        # Reading the combined page next to the single ones shows each job once.
        assert len(read_pages([tmp_path, out])) == 2

    def test_one_damaged_page_does_not_spoil_the_folder(self, tmp_path, caplog):
        JobFolder(tmp_path).save(JobMap(made_up()), 1020.0)
        (tmp_path / "other.html").write_text("<p>notes</p>")
        assert len(read_pages([tmp_path])) == 1
        assert "other.html is not a saved job" in caplog.text

    def test_a_running_job_ends_when_it_was_saved_not_when_the_other_one_was(self, tmp_path):
        JobFolder(tmp_path).save(JobMap(made_up("one")[:1]), 1005.0)
        JobFolder(tmp_path).save(JobMap(made_up("two", start=9000.0)), 9500.0)
        assert [job.at for job in read_pages([tmp_path])] == [9500.0, 1005.0]

    @pytest.mark.parametrize(
        ("text", "said"),
        [
            ("<p>hello</p>", "is not a saved job"),
            ('<script type="application/json" id="saved">{"jobs":[]}</script>', "is damaged"),
            ('<script type="application/json" id="saved">{]</script>', "Error"),
            (
                '<script type="application/json" id="saved">'
                '{"tacoJobs":2,"savedBy":"taco-agent 9.0"}</script>',
                "later version: taco-agent 9.0",
            ),
        ],
    )
    def test_says_what_it_cannot_read(self, text, said, tmp_path, capsys):
        page = tmp_path / "x.html"
        page.write_text(text)
        with pytest.raises(SystemExit):
            main(["replay", str(page), "--no-browser"])
        assert said in capsys.readouterr().err

    def test_says_what_to_install(self, capsys, monkeypatch):
        monkeypatch.setitem(sys.modules, "taco.monitor._saved_job", None)
        with pytest.raises(SystemExit):
            main(["replay", "x.html"])
        assert "taco-agent[all]" in capsys.readouterr().err

    def test_an_empty_folder_and_a_missing_file_are_errors(self, tmp_path, capsys):
        for path in (tmp_path, tmp_path / "missing.html"):
            with pytest.raises(SystemExit):
                main(["replay", str(path), "--no-browser"])
        err = capsys.readouterr().err
        assert "no saved job there" in err and "missing.html" in err


async def test_the_map_names_who_did_not_answer_in_time(net):  # noqa: F811
    add(net, "silent", slow)
    boss = add(net, "boss", peers=["silent"])
    net.connect()
    await boss.coordinate(lambda answers: net.asks("boss"), deadline=0.3)
    (job,) = job_map(net, "boss").snapshot(time.time())
    assert job["headline"] == "Stopped: out of time. silent did not answer."
