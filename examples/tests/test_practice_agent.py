"""The practice supplier: every situation over real HTTP, and what strangers may try."""

from __future__ import annotations

import asyncio
import copy
import inspect
import json
import re
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

import httpx
import pytest
from a2a.types.a2a_pb2 import Task as WireTask
from conftest import EXAMPLES_DIR, free_port
from taco import TacoClient
from taco.schemas import BOMV1, QuoteV1

from practice_agent.agent import EXAMPLE_BOM, MAX_LINES, SITUATIONS, PracticeSupplier, web_server
from practice_agent.guard import Guard, ShortMemory

TASK = "material-procurement"
CARD = "/.well-known/agent-card.json"
PLENTY = {"per_minute": 100_000, "per_minute_all": 100_000}


@contextmanager
def serving(**options) -> Iterator[str]:
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    agent = PracticeSupplier(url, **options)
    server = web_server(agent.app, host="127.0.0.1", port=port)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        give_up = time.monotonic() + 20
        while not server.started:
            assert time.monotonic() < give_up, "the agent did not start"
            time.sleep(0.02)
        yield url
    finally:
        server.should_exit = True
        thread.join(10)


@pytest.fixture(scope="module")
def supplier() -> Iterator[str]:
    with serving(slow=1.0, approval=0.3, **PLENTY) as url:
        yield url


def bom(situation: str | None = None, **more) -> dict:
    sent = copy.deepcopy(EXAMPLE_BOM) | more
    return sent | {"practice": situation} if situation else sent


def send(url: str, data: dict, **options):
    async def go():
        async with TacoClient(agent_url=url) as client:
            return await client.send_message(TASK, data, **options)

    return asyncio.run(go())


def finished(url: str, task_id: str):
    async def go():
        async with TacoClient(agent_url=url) as client:
            for _ in range(100):
                task = await client.get_task(task_id)
                if task.status.state.value in ("completed", "failed", "canceled"):
                    return task
                await asyncio.sleep(0.05)
        raise AssertionError(f"still {task.status.state.value}")

    return asyncio.run(go())


def said(task) -> str:
    return task.status.message.parts[0].root.text


def quote_of(task) -> dict:
    return task.artifacts[0].parts[0].root.data


def rpc(url: str, method: str, params: dict, **options) -> httpx.Response:
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    return httpx.post(url + "/", json=body, **options)


def message(data: dict, **more) -> dict:
    parts = [{"kind": "data", "data": data}]
    return {
        "message": {"kind": "message", "role": "user", "messageId": "m1", "parts": parts, **more},
        "metadata": {"taskType": TASK},
    }


# -- What it is for -----------------------------------------------------------


def test_quotes_every_line_and_says_it_is_made_up(supplier):
    BOMV1.model_validate(EXAMPLE_BOM)
    quote = quote_of(send(supplier, bom()))
    QuoteV1.model_validate(quote)
    assert [line["bomItemId"] for line in quote["lineItems"]] == ["1", "2", "3"]
    assert "not a real company" in quote["supplierName"]
    assert {line["notes"] for line in quote["lineItems"]} == {"Made-up price."}
    total = sum(line["extendedPrice"] for line in quote["lineItems"])
    summary = quote["summary"]
    assert summary["subtotal"] == pytest.approx(total)
    assert summary["total"] == pytest.approx(total * 1.08 + 250, abs=0.02)


@pytest.mark.parametrize("protocol", ["0.3", "1.0"])
def test_answers_both_a2a_versions(supplier, protocol):
    async def go():
        async with TacoClient(agent_url=supplier, protocol=protocol) as client:
            return await client.send_message(TASK, bom())

    assert asyncio.run(go()).status.state.value == "completed"


def test_slow_can_be_canceled(supplier):
    began = time.monotonic()
    task = send(supplier, bom("slow"), return_immediately=True)
    assert task.status.state.value == "working"

    async def cancel():
        async with TacoClient(agent_url=supplier) as client:
            return await client.cancel_task(task.id)

    assert asyncio.run(cancel()).status.state.value == "canceled"
    assert time.monotonic() - began < 1.0
    assert send(supplier, bom("slow")).status.state.value == "completed"


def test_question_waits_for_a_usable_answer(supplier):
    asked = send(supplier, bom("question"))
    assert asked.status.state.value == "input-required"
    assert "neededOnSite" in said(asked)
    again = send(supplier, {"neededOnSite": "soon"}, task_id=asked.id)
    assert again.status.state.value == "input-required"
    done = send(supplier, {"neededOnSite": "2020-01-01"}, task_id=asked.id)
    assert done.status.state.value == "completed"
    assert "Later than you need it" in quote_of(done)["lineItems"][0]["notes"]


def test_question_is_not_asked_for_ever(supplier):
    task = send(supplier, bom("question"))
    for _ in range(10):
        if task.status.state.value != "input-required":
            break
        task = send(supplier, {}, task_id=task.id)
    assert task.status.state.value == "failed"


def test_approval_and_no(supplier):
    waiting = send(supplier, bom("approval"))
    assert waiting.status.state.value == "auth-required"
    done = finished(supplier, waiting.id)
    assert done.status.state.value == "completed"
    QuoteV1.model_validate(quote_of(done))
    assert "firm-offer" in json.dumps(done.artifacts[0].metadata)
    no = finished(supplier, send(supplier, bom("rejected")).id)
    assert no.status.state.value == "failed" and not no.artifacts


def test_answers_that_are_not_right(supplier):
    assert said(send(supplier, bom("fails"))) == "We do not deliver to this area"
    short = quote_of(send(supplier, bom("incomplete")))
    QuoteV1.model_validate(short)
    assert [line["bomItemId"] for line in short["lineItems"]] == ["1", "2"]
    wrong = send(supplier, bom("invalid"))
    assert wrong.status.state.value == "completed"
    with pytest.raises(ValueError):
        QuoteV1.model_validate(quote_of(wrong))


def test_says_what_is_wrong_with_the_list(supplier):
    text = said(send(supplier, {"projectId": "SECRET-7", "trade": "SECRET-8"}))
    assert "lineItems: missing" in text and "trade: not as bom-v1 says" in text
    assert "SECRET" not in text
    assert "slow" in said(send(supplier, bom("dance")))
    many = bom(lineItems=[EXAMPLE_BOM["lineItems"][0]] * (MAX_LINES + 1))
    assert str(MAX_LINES) in said(send(supplier, many))
    for quantity in (0, -1, 1e300):
        line = EXAMPLE_BOM["lineItems"][0] | {"quantity": quantity}
        assert "lineItems.0.quantity" in said(send(supplier, bom(lineItems=[line])))


def test_pages_for_people(supplier):
    page = httpx.get(supplier).text
    assert all(name in page for name in SITUATIONS) and supplier in page
    assert httpx.get(supplier + "/example-bom.json").json() == EXAMPLE_BOM
    card = httpx.get(supplier + CARD, headers={"Origin": "https://example.com"})
    assert card.headers["access-control-allow-origin"] == "*"
    assert all(name in card.json()["description"] for name in SITUATIONS)


# -- What it must not do ------------------------------------------------------


@pytest.mark.parametrize("method,name", [("ListTasks", "1.0"), ("tasks/list", "0.3")])
def test_lists_nobody_elses_tasks(supplier, method, name):
    send(supplier, bom(projectId="SOMEBODY-ELSE"))
    answer = rpc(supplier, method, {}, headers={"A2A-Version": name})
    assert "error" in answer.json() and "SOMEBODY-ELSE" not in answer.text


def test_calls_no_webhook(supplier):
    with socket.socket() as hook:
        hook.bind(("127.0.0.1", 0))
        hook.listen()
        hook.settimeout(1.0)
        address = {"url": f"http://127.0.0.1:{hook.getsockname()[1]}/hook"}
        params = message(bom()) | {"configuration": {"pushNotificationConfig": address}}
        sent = rpc(supplier, "message/send", params).json()
        task_id = sent.get("result", {}).get("id", "x")
        config = {"taskId": task_id, "pushNotificationConfig": address}
        assert "error" in rpc(supplier, "tasks/pushNotificationConfig/set", config).json()
        with pytest.raises(TimeoutError):
            hook.accept()


@pytest.mark.parametrize(
    "path", ["/docs", "/openapi.json", "/redoc", "/monitor", "/admin/skills", "//", "/health/"]
)
def test_serves_nothing_else(supplier, path):
    assert httpx.get(supplier + path).status_code == 404


def test_only_expected_methods(supplier):
    assert httpx.put(supplier + "/", json={}).status_code == 405
    assert httpx.post(supplier + "/health", json={}).status_code == 405


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"nonsense",
        b"[]",
        b"\xff\xfe",
        b"[" * 60_000,
        b'{"a":' * 10_000 + b"1" + b"}" * 10_000,
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": 5}).encode(),
    ],
)
def test_survives_nonsense(supplier, body):
    answer = httpx.post(supplier + "/", content=body)
    assert answer.status_code < 500 and "Traceback" not in answer.text
    assert httpx.get(supplier + "/health").json()["status"] == "ok"


def test_survives_deep_and_odd_values(supplier):
    deep: dict = {}
    for _ in range(300):
        deep = {"a": deep}
    for data in (deep, {"practice": {"a": 1}}, {"practice": ["slow"]}, {"lineItems": "x"}):
        answer = rpc(supplier, "message/send", message(data))
        assert answer.status_code == 200, answer.text[:300]
        assert "Something went wrong" not in answer.text
    line = json.dumps(message(bom())).replace('"quantity": 2', '"quantity": NaN')
    body = f'{{"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": {line}}}'
    odd = httpx.post(supplier + "/", content=body.encode())
    assert odd.status_code == 200 and '"completed"' not in odd.text


def test_refuses_big_bodies():
    with serving(max_body=5_000, **PLENTY) as url:
        assert httpx.post(url + "/", content=b"x" * 5_001).status_code == 413
        in_pieces = httpx.post(url + "/", content=(b"x" * 1_000 for _ in range(6)))
        assert in_pieces.status_code == 413
        assert httpx.post(url + "/", content=b"x" * 5_000).status_code == 200


def test_refuses_a_flood_of_tiny_values(supplier):
    assert rpc(supplier, "message/send", message({"a": [[]] * 9_000})).status_code == 413
    longest = bom()
    longest["lineItems"] = [
        {**longest["lineItems"][0], "id": str(n), "notes": "a, b, [c]"} for n in range(MAX_LINES)
    ]
    assert send(supplier, longest).status.state.value == "completed"


def test_does_not_wait_for_a_body_that_never_comes():
    with serving(body_seconds=0.3, **PLENTY) as url:
        port = int(url.rsplit(":", 1)[1])
        with socket.create_connection(("127.0.0.1", port), timeout=5) as slow:
            slow.sendall(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 100\r\n\r\n{")
            assert b" 408 " in slow.recv(200)


def test_ends_long_calls_but_not_the_task():
    with serving(slow=1.5, call_seconds=0.5, **PLENTY) as url:
        sent = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "message/stream",
            "params": message(bom("slow")),
        }
        began = time.monotonic()
        with httpx.stream("POST", url + "/", json=sent, timeout=5) as stream:
            events = [line for line in stream.iter_lines() if line.startswith("data:")]
        assert time.monotonic() - began < 1.3
        task_id = json.loads(events[0][5:])["result"]["id"]
        assert rpc(url, "message/send", message(bom("slow"))).status_code == 504
        assert finished(url, task_id).status.state.value == "completed"


def test_limits_each_caller():
    with serving(address_header="x-from", per_minute=3, per_minute_all=8) as url:

        def ask(address: str) -> int:
            return httpx.get(url + CARD, headers={"X-From": address}).status_code

        while time.monotonic() % 60 > 57:  # the count starts again each minute
            time.sleep(0.2)
        assert [ask("203.0.113.1") for _ in range(4)] == [200, 200, 200, 429]
        assert [ask(f"2001:db8:1:2::{n}") for n in range(4)] == [200, 200, 200, 429]
        assert [ask(f"198.51.100.{n}") for n in range(3)] == [200, 200, 503]


def test_ignores_an_address_a_caller_made_up():
    with serving(per_minute=2) as url:
        while time.monotonic() % 60 > 57:
            time.sleep(0.2)
        codes = [
            httpx.get(url + CARD, headers={"X-Forwarded-For": f"203.0.113.{n}"}).status_code
            for n in range(3)
        ]
        assert codes == [200, 200, 429]


def test_limits_calls_at_the_same_time():
    async def go(url: str) -> list[int]:
        async with httpx.AsyncClient(timeout=10) as client:
            sent = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "message/send",
                "params": message(bom("slow")),
            }
            answers = await asyncio.gather(*(client.post(url + "/", json=sent) for _ in range(5)))
            return sorted(answer.status_code for answer in answers)

    with serving(slow=0.6, at_once=3, **PLENTY) as url:
        assert asyncio.run(go(url)) == [200, 200, 200, 429, 429]
        assert send(url, bom()).status.state.value == "completed"  # all three were let go


def test_memory_is_short_and_bounded():
    now = [0.0]

    async def go():
        memory = ShortMemory(seconds=10, max_tasks=3, max_bytes=10_000, clock=lambda: now[0])
        for name in "abcd":
            await memory.save(WireTask(id=name))
        assert await memory.get("a") is None and (await memory.get("d")).id == "d"
        await memory.save(WireTask(id="b", context_id="x"))  # b is now the newest
        await memory.save(WireTask(id="e"))
        assert await memory.get("c") is None and (await memory.get("b")).context_id == "x"
        await memory.save(WireTask(id="big", context_id="x" * 9_990))
        assert list(memory._tasks) == ["big"]
        now[0] = 11.0
        assert await memory.get("big") is None and not memory._tasks
        assert memory._bytes == 0
        # What is counted is what is held, whatever shape the task has.
        await memory.save(WireTask(id="packed"))
        assert [type(kept) for _, kept in memory._tasks.values()] == [bytes]
        assert memory._bytes == len(memory._tasks["packed"][1])

    asyncio.run(go())


def test_guard_refuses_websockets():
    sent = []

    async def go():
        async def send_(message):
            sent.append(message)

        await Guard(None)({"type": "websocket", "path": "/", "headers": []}, None, send_)

    asyncio.run(go())
    assert sent == [{"type": "websocket.close", "code": 1008}]


def test_logs_kinds_and_no_contents(caplog):
    with caplog.at_level("INFO"), serving(slow=0.1, **PLENTY) as url:
        send(url, bom("slow", projectId="SECRET-1"))
        send(url, {"projectId": "SECRET-2"})
        send(url, bom("SECRET-3"))
    logged = [r.getMessage() for r in caplog.records if r.name == "practice_agent"]
    assert logged == ["practice=slow answered", "practice=none refused"]
    assert "SECRET" not in caplog.text


def test_can_be_followed_live(supplier):
    async def go():
        async with TacoClient(agent_url=supplier) as client:
            return [event async for event in client.stream_message(TASK, bom("slow"))]

    seen = json.dumps(asyncio.run(go()))
    assert "working" in seen.lower() and "completed" in seen.lower()
    assert "practice-quote" in seen


@pytest.mark.parametrize(
    "situation,result",
    [
        ("", "Quote for $"),
        ("slow", "Quote for $"),
        ("question", "Quote for $"),
        ("approval", "Quote for $"),
        ("rejected", "No quote: The answer was not approved"),
        ("fails", "No quote: We do not deliver to this area"),
        ("incomplete", "Incomplete: no price for line 3"),
        ("invalid", "Not a usable quote: "),
    ],
)
def test_the_buyer_in_the_guide(supplier, tmp_path, situation, result):
    guide = EXAMPLES_DIR.parent / "website/docs/getting-started/practice-agent.md"
    code = guide.read_text().split("```python\n")[1].split("```")[0]
    assert "http://127.0.0.1:8090" in code
    program = tmp_path / "buyer.py"
    program.write_text(code.replace("http://127.0.0.1:8090", supplier))
    done = subprocess.run(
        [sys.executable, str(program), *situation.split()],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[-1].startswith(result), done.stdout


def test_the_guide_and_the_agent_agree():
    guide = (EXAMPLES_DIR.parent / "website/docs/getting-started/practice-agent.md").read_text()
    listed = re.findall(r'^\| `"(\w+)"` \|', guide, re.M)
    assert listed == ["practice", *SITUATIONS]
    limits = inspect.signature(Guard).parameters
    assert f"Up to {limits['per_minute'].default} requests a minute" in guide
    assert f"and {limits['at_once'].default} at the same time" in guide
    assert f"{MAX_LINES} lines and {limits['max_body'].default // 1000} KB" in guide
