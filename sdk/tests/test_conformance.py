"""What A2A's official test kit (a2a-tck) asks of a server, over both versions.

The kit itself runs in CI (``sdk/tests/tck``). These tests pin the same rules
down where they are quick to run and to read, and cover what the kit does not.
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from datetime import date

import httpx
import pytest
import uvicorn
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import a2a_pb2 as pb

from taco import (
    A2AServer,
    AuthContext,
    ConstructionAgentCard,
    ConstructionSkill,
    InputRequired,
    TacoAgent,
    TacoClient,
    all_input,
    make_artifact,
    make_data_part,
    make_text_part,
)
from taco.push import TacoPushNotificationSender
from taco.swarm import SWARM_EXTENSION_URI, JobLink, current_job
from taco.types import AgentSkill, Artifact, Task, TaskState

from ._wire import WIRE_VERSIONS, Wire, WireError

UNSUPPORTED = -32005
NOT_FOUND = -32001
INTERNAL = -32603  # a2a-sdk 1.1 reports every error on v0.3 with this code


def _card(**kwargs):
    skills = [ConstructionSkill(id="price", task_type="price", output_schema="estimate-v1")]
    return ConstructionAgentCard(
        name="Electrical",
        url="http://test",
        trade="electrical",
        csi_divisions=["26"],
        skills=skills,
        **kwargs,
    )


def _streaming_card():
    card = _card().to_a2a()
    card.capabilities.streaming = True
    return card


async def price(task: Task, data: dict) -> Artifact:
    """Asks for the voltage once, then prices with everything it was told."""
    known = all_input(task)
    if "voltage" not in known:
        raise InputRequired("Is the unit 208 V or 480 V?", data={"missing": ["voltage"]})
    return make_artifact(parts=[make_data_part({"answer": data, "known": known})])


def _server(card=None, **kwargs) -> A2AServer:
    server = A2AServer(card or _card(), **kwargs)
    server.register_handler("price", price)
    return server


def _http(server: A2AServer, **kwargs) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=server.app)
    return httpx.AsyncClient(transport=transport, base_url="http://test", **kwargs)


@pytest.fixture(params=WIRE_VERSIONS, ids=lambda v: f"v{v}")
def wire(request: pytest.FixtureRequest) -> Wire:
    return Wire(request.param)


async def _call(http: httpx.AsyncClient, wire: Wire, name: str, params: dict) -> dict:
    response = await http.post("/", json=wire.body(name, params), headers=wire.headers())
    # A refused v0.3 stream is one event that carries the error.
    reply = json.loads(response.text.removeprefix("data:"))
    if "error" in reply:
        raise WireError(reply["error"])
    return reply["result"]


def _codes(wire: Wire, code: int) -> set[int]:
    return {code} if wire.v1 else {code, INTERNAL}


def _file(wire: Wire, media_type: str | None) -> dict:
    if wire.v1:
        part = {"raw": "dGNr", "filename": "M-201"}
        return part | ({"mediaType": media_type} if media_type else {})
    file = {"bytes": "dGNr", "name": "M-201"} | ({"mimeType": media_type} if media_type else {})
    return {"kind": "file", "file": file}


def _with_file(wire: Wire, media_type: str | None) -> dict:
    params = wire.send_params("price", {"voltage": 480})
    params["message"]["parts"].append(_file(wire, media_type))
    return params


class TestQuestions:
    async def test_the_caller_is_asked_and_the_same_task_goes_on(self, wire: Wire):
        async with _http(_server()) as http:
            first = wire.sent_task(
                await _call(http, wire, "send", wire.send_params("price", {"amps": 84}))
            )
            assert first.status.state == TaskState.input_required
            question, data = first.status.message.parts
            assert question.root.text == "Is the unit 208 V or 480 V?"
            assert data.root.data == {"missing": ["voltage"]}
            assert not first.artifacts

            params = wire.send_params("price", {"voltage": 480})
            params["message"]["taskId"] = first.id
            second = wire.sent_task(await _call(http, wire, "send", params))
        assert second.id == first.id
        assert second.status.state == TaskState.completed
        assert second.artifacts[0].parts[0].root.data == {
            "answer": {"voltage": 480},
            "known": {"amps": 84, "voltage": 480},
        }

    async def test_a_waiting_task_can_be_canceled(self, wire: Wire):
        async with _http(_server()) as http:
            task = wire.sent_task(await _call(http, wire, "send", wire.send_params("price", {})))
            canceled = wire.task(await _call(http, wire, "cancel", {"id": task.id}))
            assert canceled.status.state == TaskState.canceled
            params = wire.send_params("price", {"voltage": 480})
            params["message"]["taskId"] = task.id
            with pytest.raises(WireError):
                await _call(http, wire, "send", params)

    @pytest.mark.parametrize("protocol", ["0.3", "1.0"])
    async def test_taco_client_answers_with_task_id(self, protocol: str):
        async with _http(_server(_streaming_card())) as http:
            client = TacoClient(agent_url="http://test", http_client=http, protocol=protocol)
            asked = await client.send_message("price", {"amps": 84})
            done = await client.send_message("price", {"voltage": 208}, task_id=asked.id)
            again = await client.send_message("price", {"amps": 84})
            events = client.stream_message("price", {"voltage": 208}, task_id=again.id)
            streamed = [event["data"]["result"] async for event in events]
        assert streamed[-1]["taskId"] == again.id
        assert streamed[-1]["status"]["state"] == "completed"
        assert asked.status.state == TaskState.input_required
        assert (done.id, done.status.state) == (asked.id, TaskState.completed)

    async def test_a_streaming_handler_can_ask(self, wire: Wire):
        server = A2AServer(_card())

        async def stream(task: Task, data: dict):
            yield make_text_part("Reading the panel schedule")
            raise InputRequired("Which panel?")

        server.register_streaming_handler("price", stream)
        async with _http(server) as http:
            task = wire.sent_task(await _call(http, wire, "send", wire.send_params("price", {})))
        assert task.status.state == TaskState.input_required

    async def test_another_caller_cannot_answer(self, wire: Wire):
        tokens = {
            name: AuthContext(subject=name, scopes=frozenset({"taco:task:price"}))
            for name in ("asker", "stranger")
        }

        async def verify(token: str) -> AuthContext | None:
            return tokens.get(token)

        server = _server(token_verifier=verify)
        async with _http(server, headers={"Authorization": "Bearer asker"}) as http:
            task = wire.sent_task(await _call(http, wire, "send", wire.send_params("price", {})))
        params = wire.send_params("price", {"voltage": 480})
        params["message"]["taskId"] = task.id
        async with _http(server, headers={"Authorization": "Bearer stranger"}) as http:
            with pytest.raises(WireError) as refused:
                await _call(http, wire, "send", params)
        assert refused.value.code in _codes(wire, NOT_FOUND)
        assert "does not exist" in refused.value.message

    async def test_an_answer_needs_no_task_type(self, wire: Wire):
        """A plain A2A client does not know ``metadata.taskType``."""
        server = _server()
        server.register_handler("other", price)
        async with _http(server) as http:
            task = wire.sent_task(await _call(http, wire, "send", wire.send_params("price", {})))
            params = wire.send_params("other", {"voltage": 480})
            params["message"]["taskId"] = task.id
            with pytest.raises(WireError, match="of type price, not other"):
                await _call(http, wire, "send", params)
            del params["metadata"]
            done = wire.sent_task(await _call(http, wire, "send", params))
        assert done.status.state == TaskState.completed

    async def test_an_answer_without_a_type_still_needs_the_scope(self, wire: Wire):
        scopes = {"full": {"taco:task:price"}, "narrow": {"taco:task:other"}}

        async def verify(token: str) -> AuthContext | None:
            return AuthContext(subject="asker", scopes=frozenset(scopes[token]))

        server = _server(token_verifier=verify)
        server.register_handler("other", price)
        async with _http(server) as http:
            http.headers["Authorization"] = "Bearer full"
            task = wire.sent_task(await _call(http, wire, "send", wire.send_params("price", {})))
            params = wire.send_params("price", {"voltage": 480})
            params["message"]["taskId"] = task.id
            del params["metadata"]
            http.headers["Authorization"] = "Bearer narrow"
            with pytest.raises(WireError, match="lacks scope taco:task:price"):
                await _call(http, wire, "send", params)
            http.headers["Authorization"] = "Bearer full"
            done = wire.sent_task(await _call(http, wire, "send", params))
        assert done.status.state == TaskState.completed


class TestFollowing:
    """Someone who follows a task that waits sees how it ends."""

    async def _follow(self, http, wire: Wire, task_id: str, seen: list, joined: asyncio.Event):
        method = "SubscribeToTask" if wire.v1 else "tasks/resubscribe"
        body = {"jsonrpc": "2.0", "id": "f", "method": method, "params": {"id": task_id}}
        async with http.stream("POST", "/", json=body, headers=wire.headers()) as response:
            async for line in response.aiter_lines():
                if line.startswith("data:"):
                    event = wire.stream_event(json.loads(line[5:])["result"])
                    seen.append(getattr(getattr(event, "status", None), "state", None))
                    joined.set()

    @pytest.fixture
    async def served(self):
        """A real server: httpx's in-process transport cannot stream."""
        server = _server(_streaming_card())
        running = uvicorn.Server(
            uvicorn.Config(server.app, port=0, log_level="error", timeout_graceful_shutdown=1)
        )
        job = asyncio.create_task(running.serve())
        while not running.started:
            await asyncio.sleep(0.01)
        port = running.servers[0].sockets[0].getsockname()[1]
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=5) as http:
            yield server, http
        running.should_exit = True
        await job

    @pytest.mark.parametrize("ending", ["answered", "canceled"])
    async def test_a_waiting_task_is_followed_to_its_end(self, wire: Wire, served, ending: str):
        server, http = served
        task = wire.sent_task(await _call(http, wire, "send", wire.send_params("price", {})))
        seen: list = []
        joined = asyncio.Event()
        follower = asyncio.create_task(self._follow(http, wire, task.id, seen, joined))
        await asyncio.wait_for(joined.wait(), 5)

        if ending == "canceled":
            await _call(http, wire, "cancel", {"id": task.id})
        else:  # an answer that leads to the same question, then the right one
            for answer in ({"amps": 84}, {"voltage": 480}):
                params = wire.send_params("price", answer)
                params["message"]["taskId"] = task.id
                await _call(http, wire, "send", params)
        await asyncio.wait_for(follower, 5)

        states = [state for state in seen if state is not None]
        asked, working = TaskState.input_required, TaskState.working
        if ending == "canceled":
            assert states == [asked, TaskState.canceled]
        else:
            assert states == [asked, working, asked, working, TaskState.completed]
        assert not server._executor._followers
        assert not server._executor._asked

    async def test_a_follower_who_leaves_is_forgotten(self, wire: Wire, served):
        server, http = served
        task = wire.sent_task(await _call(http, wire, "send", wire.send_params("price", {})))
        joined = asyncio.Event()
        follower = asyncio.create_task(self._follow(http, wire, task.id, [], joined))
        await asyncio.wait_for(joined.wait(), 5)
        follower.cancel()
        for _ in range(100):
            if not server._executor._followers:
                break
            await asyncio.sleep(0.02)
        assert not server._executor._followers


class SlowStore(InMemoryTaskStore):
    """Saves like a database: not at once."""

    async def save(self, task, context=None) -> None:
        await asyncio.sleep(0.01)
        await super().save(task, context)


async def two_questions(task: Task, data: dict) -> Artifact:
    known = all_input(task)
    for name in ("voltage", "phase"):
        if name not in known:
            raise InputRequired(f"Which {name}?")
    return make_artifact(parts=[make_data_part(known)])


@pytest.mark.parametrize("store", [InMemoryTaskStore, SlowStore])
class TestTiming:
    """The next message can come before the last run is saved."""

    def _answer(self, wire: Wire, task_id: str, data: dict) -> dict:
        params = wire.send_params("price", data)
        params["message"]["taskId"] = task_id
        return params

    async def _ask(self, http, wire: Wire) -> Task:
        return wire.sent_task(await _call(http, wire, "send", wire.send_params("price", {})))

    async def test_an_answer_right_after_the_question_counts(self, wire: Wire, store):
        server = _server(task_store=store())
        server.register_handler("price", two_questions)
        async with _http(server) as http:
            task = await self._ask(http, wire)
            with server._executor.follow(task.id) as events:
                first = asyncio.create_task(
                    _call(http, wire, "send", self._answer(wire, task.id, {"voltage": 480}))
                )
                state = None
                while state != "TASK_STATE_INPUT_REQUIRED":  # before a2a-sdk has saved it
                    event = await asyncio.wait_for(events.get(), 5)
                    if hasattr(event, "status"):
                        state = pb.TaskState.Name(event.status.state)
                second = await _call(http, wire, "send", self._answer(wire, task.id, {"phase": 3}))
            assert wire.sent_task(await first).status.state == TaskState.input_required
            done = wire.sent_task(second)
        assert done.status.state == TaskState.completed
        assert done.artifacts[0].parts[0].root.data == {"voltage": 480, "phase": 3}
        assert not server._request_handler._open
        assert not server._executor.starting

    @pytest.mark.parametrize("cancel_first", [True, False])
    async def test_a_cancel_and_an_answer_do_not_mix(self, wire: Wire, store, cancel_first: bool):
        server = _server(task_store=store())
        async with _http(server) as http:
            for _ in range(8):
                task = await self._ask(http, wire)
                cancel = _call(http, wire, "cancel", {"id": task.id})
                answer = _call(http, wire, "send", self._answer(wire, task.id, {"voltage": 480}))
                calls = [cancel, answer] if cancel_first else [answer, cancel]
                results = await asyncio.gather(*calls, return_exceptions=True)
                canceled = results[0 if cancel_first else 1]
                stored = wire.task(await _call(http, wire, "get", {"id": task.id})).status.state
                if isinstance(canceled, WireError):
                    assert stored == TaskState.completed
                else:
                    assert stored == wire.task(canceled).status.state == TaskState.canceled

    async def test_a_cancel_just_after_the_handler_returned_is_refused(self, wire: Wire, store):
        server = _server(task_store=store())
        cancels: list[asyncio.Task] = []

        async def cancel_as_it_returns(task: Task, data: dict) -> Artifact:
            answer = await price(task, data)
            await asyncio.sleep(0.03)  # until a2a-sdk only waits for what comes next
            cancels.append(asyncio.create_task(_call(http, wire, "cancel", {"id": task.id})))
            return answer

        server.register_handler("price", cancel_as_it_returns)
        async with _http(server) as http:
            task = await self._ask(http, wire)
            await _call(http, wire, "send", self._answer(wire, task.id, {"voltage": 480}))
            with pytest.raises(WireError):
                await asyncio.wait_for(cancels[0], 5)
            stored = wire.task(await _call(http, wire, "get", {"id": task.id}))
        assert stored.status.state == TaskState.completed

    async def test_a_cancel_just_after_the_answer_counts(self, wire: Wire, store):
        """What the stopped handler reported before is not saved over the cancel."""
        server = _server(task_store=store())

        async def slow(task: Task, data: dict) -> Artifact:
            answer = await price(task, data)
            await asyncio.sleep(30)
            return answer

        server.register_handler("price", slow)
        async with _http(server) as http:
            for steps in range(10):  # of the event loop, between the answer and the cancel
                task = await self._ask(http, wire)
                params = self._answer(wire, task.id, {"voltage": 480})
                answer = asyncio.create_task(_call(http, wire, "send", params))
                for _ in range(steps):
                    await asyncio.sleep(0)
                canceled = wire.task(await _call(http, wire, "cancel", {"id": task.id}))
                await asyncio.wait([answer], timeout=5)
                stored = wire.task(await _call(http, wire, "get", {"id": task.id}))
                assert canceled.status.state == stored.status.state == TaskState.canceled

    async def test_following_a_task_that_just_ended_ends(self, wire: Wire, store):
        server = _server(_streaming_card(), task_store=store())
        async with _http(server) as http:
            for delay in (0, 0.002, 0.005, 0.01, 0.02, 0.03):
                task = await self._ask(http, wire)
                answer = asyncio.create_task(
                    _call(http, wire, "send", self._answer(wire, task.id, {"voltage": 480}))
                )
                await asyncio.sleep(delay)
                method = "SubscribeToTask" if wire.v1 else "tasks/resubscribe"
                body = {"jsonrpc": "2.0", "id": "f", "method": method, "params": {"id": task.id}}
                reply = await asyncio.wait_for(http.post("/", json=body, headers=wire.headers()), 5)
                await answer
                # Its last event, or an error that says the task is over.
                last = reply.text.strip().splitlines()[-1].lower()
                assert "completed" in last or "terminal state" in last
        assert not server._executor._followers

    async def test_a_webhook_may_answer_before_it_returns(self, wire: Wire, store, monkeypatch):
        card = _card().to_a2a()
        card.capabilities.push_notifications = True
        server = _server(card, task_store=store())
        answers: list = []
        async with _http(server) as http:

            async def webhook(self, task_id, event) -> None:
                if (
                    getattr(getattr(event, "status", None), "state", 0)
                    == pb.TASK_STATE_INPUT_REQUIRED
                ):
                    params = answering._answer(wire, task_id, {"voltage": 480})
                    answers.append(wire.sent_task(await _call(http, wire, "send", params)))

            answering = self
            monkeypatch.setattr(TacoPushNotificationSender, "send_notification", webhook)
            task = await asyncio.wait_for(self._ask(http, wire), 5)
            assert task.status.state == TaskState.input_required
            for _ in range(200):
                if answers:
                    break
                await asyncio.sleep(0.01)
        assert answers[0].status.state == TaskState.completed


class TestQuestionDetails:
    async def test_data_that_is_not_json_fails_the_task(self, wire: Wire):
        server = _server()

        async def ask(task: Task, data: dict) -> Artifact:
            raise InputRequired("When?", data={"options": [date(2026, 1, 1)]})

        server.register_handler("price", ask)
        async with _http(server) as http:
            task = wire.sent_task(await _call(http, wire, "send", wire.send_params("price", {})))
        assert task.status.state == TaskState.failed
        assert "error id" in task.status.message.parts[0].root.text

    async def test_the_second_run_has_the_same_job(self, wire: Wire):
        server = _server()
        seen: list = []

        async def handler(task: Task, data: dict) -> Artifact:
            seen.append(current_job())
            return await price(task, data)

        server.register_handler("price", handler)
        link = JobLink(
            hop="subcontracted", job_ref="job-1", depth=2, max_depth=2, basis={"E-101": "rev 3"}
        )
        params = wire.send_params("price", {})
        params["metadata"][SWARM_EXTENSION_URI] = {
            "job": link.model_dump(mode="json", by_alias=True, exclude_none=True)
        }
        async with _http(server) as http:
            task = wire.sent_task(await _call(http, wire, "send", params))
            answer = wire.send_params("price", {"voltage": 480})
            answer["message"]["taskId"] = task.id
            await _call(http, wire, "send", answer)
        assert len(seen) == 2
        assert (seen[1].depth, seen[1].max_depth, seen[1].basis) == (2, 2, {"E-101": "rev 3"})


class TestProjects:
    """A handler can read every part, so the token must cover every project."""

    async def _refused(
        self, wire: Wire, parts: list, *, follow_up: bool, scope: str = "P1", kind=None
    ):
        async def verify(token: str) -> AuthContext | None:
            scopes = {"taco:task:price", f"taco:project:{token}:write"}
            return AuthContext(subject="asker", scopes=frozenset(scopes))

        server = _server(token_verifier=verify, require_project_scope=True)
        async with _http(server, headers={"Authorization": "Bearer P1"}) as http:
            params = wire.send_params("price", {"projectId": "P1"})
            if follow_up:
                task = wire.sent_task(await _call(http, wire, "send", params))
                params["message"] = {**params["message"], "messageId": "2", "taskId": task.id}
            template = params["message"]["parts"][0]
            params["message"]["parts"] = [{**template, "data": data} for data in parts]
            if kind:
                params["message"]["parts"][-1] |= {"kind": kind, "text": "hello"}
            http.headers["Authorization"] = f"Bearer {scope}"
            with pytest.raises(WireError) as refused:
                await _call(http, wire, "send", params)
        return refused.value.message

    @pytest.mark.parametrize("follow_up", [False, True])
    async def test_a_second_part_cannot_name_another_project(self, wire: Wire, follow_up: bool):
        parts = [{"projectId": "P1"}, {"projectId": "P2"}]
        message = await self._refused(wire, parts, follow_up=follow_up)
        assert "taco:project:P2:write" in message

    @pytest.mark.parametrize("follow_up", [False, True])
    async def test_a_part_cannot_hide_its_data(self, wire: Wire, follow_up: bool):
        """v0.3 drops the data of a text part, so it must not count as a project."""
        parts = [{"projectId": "P1"}, {"projectId": "P2"}]
        message = await self._refused(wire, parts, follow_up=follow_up, kind="text")
        assert "of kind data" in message

    async def test_a_project_id_has_to_be_text(self, wire: Wire):
        message = await self._refused(wire, [{"projectId": ["P2"]}], follow_up=True)
        assert "has to be text" in message

    async def test_an_answer_needs_the_scope_of_the_tasks_project(self, wire: Wire):
        message = await self._refused(wire, [{"voltage": 480}], follow_up=True, scope="P2")
        assert "taco:project:P1:write" in message


class TestInputTypes:
    async def test_a_type_the_card_does_not_list_is_refused(self, wire: Wire):
        async with _http(_server()) as http:
            for name in ("send", "stream"):
                with pytest.raises(WireError) as refused:
                    await _call(http, wire, name, _with_file(wire, "application/pdf"))
                assert refused.value.code in _codes(wire, UNSUPPORTED)
                assert "application/pdf" in refused.value.message
                assert "application/json" in refused.value.message

    @pytest.mark.parametrize(
        ("modes", "sent"),
        [
            (["application/json", "application/pdf"], "Application/PDF; version=1.7"),
            (["image/*"], "image/png"),
            (["image"], "image/png"),
            (["*/*"], "application/x-dwg"),
            (["application/json"], None),
        ],
    )
    async def test_a_listed_or_unstated_type_is_taken(self, wire: Wire, modes, sent):
        async with _http(_server(_card(default_input_modes=modes))) as http:
            task = wire.sent_task(await _call(http, wire, "send", _with_file(wire, sent)))
        assert task.status.state == TaskState.completed

    async def test_a_skill_can_add_types(self, wire: Wire):
        card = _card().to_a2a()
        card.skills.append(
            AgentSkill(id="read", name="r", description="d", input_modes=["application/pdf"])
        )
        async with _http(_server(card)) as http:
            result = await _call(http, wire, "send", _with_file(wire, "application/pdf"))
        assert wire.sent_task(result).status.state == TaskState.completed

    async def test_it_can_be_turned_off(self, wire: Wire):
        agent = TacoAgent(_card(), check_input_types=False)
        agent.register_handler("price", price)
        transport = httpx.ASGITransport(app=agent.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            result = await _call(http, wire, "send", _with_file(wire, "application/pdf"))
        assert wire.sent_task(result).status.state == TaskState.completed


class TestTimes:
    async def test_every_status_says_when(self, wire: Wire):
        async with _http(_server()) as http:
            raw = await _call(http, wire, "send", wire.send_params("price", {"voltage": 480}))
        task = raw["task"] if wire.v1 else raw
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z", task["status"]["timestamp"])


class TestCardCaching:
    async def test_an_unchanged_card_is_not_sent_again(self):
        server = _server()
        path = "/.well-known/agent-card.json"
        async with _http(server) as http:
            first = await http.get(path)
            etag = first.headers["etag"]
            assert "max-age" in first.headers["cache-control"]
            for known in (etag, f"W/{etag}", f'"other", {etag}', "*"):
                again = await http.get(path, headers={"If-None-Match": known})
                assert (again.status_code, again.content) == (304, b"")
                assert again.headers["etag"] == etag
            server.agent_card.description = f"Changed {uuid.uuid4()}"
            changed = await http.get(path, headers={"If-None-Match": etag})
        assert changed.status_code == 200
        assert changed.headers["etag"] != etag
