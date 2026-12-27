"""Agents that talk to each other inside one test, without opening a port."""

from __future__ import annotations

import asyncio
import time

import httpx

from taco import (
    Ask,
    ConstructionAgentCard,
    ConstructionSkill,
    TacoAgent,
    TacoClient,
    make_artifact,
    make_data_part,
)
from taco.swarm import declare_swarm_extension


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
                card = declare_swarm_extension(peer.agent_card.to_a2a())  # as it is served
                agent.registry.register_card(url, card)
                agent._client_pool[url] = self.client(url.removeprefix("http://"))

    def asks(self, name: str, task_type="price", **data) -> list[Ask]:
        return [Ask(p, task_type, data) for p in self.agents[name].find_peers(task_type)]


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
