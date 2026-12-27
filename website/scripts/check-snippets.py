#!/usr/bin/env python3
"""Run the code on the homepage, in SKILL.md and in the "Jobs across companies" guide.

Every homepage snippet runs as its own file against two small agents. The
main blocks of the guide run after each other, the way the guide says, and the
agent in SKILL.md has to give the three results that the file promises. CI runs
this against the SDK in the repo, so an example that breaks fails the pull
request. Run it from website/ with taco-agent[server,client] installed:

    python scripts/check-snippets.py
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import inspect
import io
import json
import re
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx
import uvicorn
from taco import (
    Ask,
    ConstructionAgentCard,
    ConstructionSkill,
    TacoAgent,
    TacoClient,
    extract_structured_data,
    make_artifact,
    make_data_part,
)
from taco.schemas import get_schema_model

SITE = Path(__file__).resolve().parent.parent
CHANGE = "change-order-analysis"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def snippets() -> dict[str, str]:
    module = (SITE / "src/data/home-snippets.js").as_uri()
    code = f"import('{module}').then((m) => console.log(JSON.stringify({{...m}})))"
    found = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True)
    return json.loads(found.stdout)


def blocks(path: str) -> list[str]:
    text = (SITE / path).read_text()
    return re.findall(r"```python\n(.*?)```", text, re.S)


@contextlib.asynccontextmanager
async def serving(app):
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{port}/"
    finally:
        server.should_exit = True
        await task


def trade(name: str, division: str, answer) -> TacoAgent:
    skill = ConstructionSkill(id=CHANGE, task_type=CHANGE, output_schema="change-order-v1")
    agent = TacoAgent(
        ConstructionAgentCard(
            name=name, url="http://127.0.0.1", trade=name, csi_divisions=[division], skills=[skill]
        )
    )

    async def handler(task, data):
        return make_artifact(parts=[make_data_part(answer(data))])

    agent.register_handler(CHANGE, handler)
    return agent


def mechanical(data):
    more = 14_300 if data.get("needs") else 0
    needs = [{"trade": "electrical", "kind": "power", "amount": 84}]
    return {"totalCostImpact": 118_900 + more, "needs": needs}


def takes_power(data):
    """Electrical as the guide's part on finding who does the work describes it."""
    mine = [need for need in data["needs"] if need["kind"] == "power"]
    return {"totalCostImpact": 41_000 if mine else 0, "needs": [], "needsIncluded": mine}


def needs_power(data):
    needs = [{"kind": k, "amount": n, "unit": u} for k, n, u in (("power", 60, "A"), CRANE)]
    return {"totalCostImpact": 118_900, "needs": needs, "needsIncluded": []}


CRANE = ("crane", 1, "each")


def takes_nothing(data):
    return {"totalCostImpact": 0, "needs": [], "needsIncluded": []}


def electrical(data):
    needs = [{"trade": "mechanical", "kind": "heat", "amount": 18}]
    return {"totalCostImpact": 41_000, "needs": needs}


def at(code: str, mech: str, elec: str) -> str:
    assert "https://mech.example/" in code and "https://elec.example/" in code
    return code.replace("https://mech.example/", mech).replace("https://elec.example/", elec)


async def run_file(code: str) -> str:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "snippet.py"
        path.write_text(code)
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            str(path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await asyncio.wait_for(process.communicate(), 60)
    assert process.returncode == 0, err.decode()
    return out.decode()


def load(code: str) -> dict:
    """The module as an import would see it, without its ``__main__`` part."""
    names = {"__name__": "snippet"}
    exec(compile(code, "snippet.py", "exec", dont_inherit=True), names)
    return names


async def ask(url: str, data: dict | None = None) -> object:
    async with TacoClient(agent_url=url) as client:
        sent = client.send_message(CHANGE, data or {"drawing": "M-201"})
        return await asyncio.wait_for(sent, 20)


async def run_inside(code: str, names: dict) -> None:
    """Code that the docs put inside an async function."""
    compiled = compile(code, "docs", "exec", ast.PyCF_ALLOW_TOP_LEVEL_AWAIT, dont_inherit=True)
    ran = eval(compiled, names)
    if inspect.isawaitable(ran):
        await ran


async def find_who_does_the_work() -> None:
    """The guide's list, but with plumbing on it for power: electrical has to be found."""
    [code] = [b for b in blocks("docs/jobs-across-companies.md") if "SharedWork(" in b]
    async with (
        serving(trade("mechanical", "23", needs_power).app) as mech,
        serving(trade("electrical", "26", takes_power).app) as elec,
        serving(trade("plumbing", "22", takes_nothing).app) as plumb,
    ):
        agent = TacoAgent(
            trade("general", "01", takes_nothing).agent_card, peers=[mech, elec, plumb]
        )
        await agent.discover_peers()
        for listed in ("electrical", "plumbing"):
            names = {"agent": agent, "change": {"drawing": "M-201"}}
            shown = io.StringIO()
            with contextlib.redirect_stdout(shown):
                right = '"power": "electrical"'
                assert right in code
                await run_inside(code.replace(right, f'"power": "{listed}"'), names)
            assert shown.getvalue().startswith("{'kind': 'crane'"), shown.getvalue()
            assert shown.getvalue().endswith("nobody has taken it\n"), shown.getvalue()
            result = names["result"]
            assert not result.complete and len(result.open_needs) == 1
            assert sum(r.data["totalCostImpact"] for r in result.answers) == 159_900, listed
        await agent.close()


async def main() -> None:
    code = snippets()
    down = f"http://127.0.0.1:{free_port()}/"

    async with serving(load(code["SERVE"])["agent"].app) as url:
        task = await ask(url)
        assert extract_structured_data(task.artifacts[0].parts[0])["totalCostImpact"] == 118_900
        async with httpx.AsyncClient() as http:
            card = (await http.get(f"{url}.well-known/agent-card.json")).json()
        assert "0.0.0.0" not in json.dumps(card), "nobody can reach 0.0.0.0"
    print("ok    homepage: serve an agent")

    async with (
        serving(trade("mechanical", "23", mechanical).app) as mech,
        serving(trade("electrical", "26", electrical).app) as elec,
    ):
        out = await run_file(at(code["ASK"], mech, elec))
        assert out == "mechanical 118900\nelectrical 41000\n", out
        out = await run_file(at(code["ASK"], mech, down))
        assert out == f"mechanical 118900\n{down} could not be reached\n", out
        print("ok    homepage: ask several, and one that is down")

        out = await run_file(at(code["ROUNDS"], mech, elec))
        assert out == "Total 174200\n", out
        out = await run_file(at(code["ROUNDS"], mech, down))
        assert out.startswith("No total yet") and down in out, out
        print("ok    homepage: ask in rounds, and one that is down")

        first, more_time, rounds = blocks("docs/jobs-across-companies.md")[:3]
        names = {"card": load(code["SERVE"])["card"], "change": {"drawing": "M-201"}}
        shown = io.StringIO()
        with contextlib.redirect_stdout(shown):
            await run_inside(at(first, mech, elec), names)
            names["asks"] = [Ask(peer, CHANGE, names["change"]) for peer in names["trades"]]
            await run_inside(more_time, names)
            assert names["result"].complete and names["limit"].seconds_left > 170
            await run_inside(rounds, names)
        assert "mechanical" in shown.getvalue() and names["total"] == 174_200, shown.getvalue()
        await names["agent"].close()
        print("ok    guide: ask several, give more time, ask in rounds")

        await find_who_does_the_work()
        print("ok    guide: find who does the work")

        served, asking = blocks("static/SKILL.md")
        skill = load(served)
        async with serving(skill["agent"].app) as url:
            task = await ask(url, {"projectId": "PRJ-1"})
            assert task.status.state.value == "completed", task
            price = extract_structured_data(task.artifacts[0].parts[0])
            get_schema_model("change-order-v1").model_validate(price)
            task = await ask(url, {"projectId": "PRJ-1", "firm": True})
            assert task.status.state.value == "auth-required", task
            task = await ask(url)
            assert task.status.state.value == "failed", task
            assert "projectId is required" in task.status.model_dump_json(), task
        names = {"card": skill["card"], "TacoAgent": TacoAgent}
        await run_inside(at(asking, mech, down), names)
        assert len(names["result"].answers) == 1 and names["result"].missing_peers == [down]
        await names["agent"].close()
        print("ok    SKILL.md: the three checks, a missing input, and asking others")

    module = load(code["APPROVE"])
    async with serving(module["agent"].app) as url, TacoClient(agent_url=url) as client:
        task = await client.send_message(CHANGE, {"drawing": "M-201"})
        assert task.status.state.value == "auth-required" and not task.artifacts, task
        [waiting] = module["agent"].pending_approvals()
        module["approve"](waiting.approval_id, "Priya Nair")
        while task.status.state.value != "completed":
            await asyncio.sleep(0.02)
            task = await client.get_task(task.id)
        assert "Priya Nair" in task.artifacts[0].model_dump_json()
    print("ok    homepage: wait for a person")


asyncio.run(asyncio.wait_for(main(), 120))
