"""The same agents, built with the swarm layer (``taco.swarm``, ADR-0011)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from taco import (
    Artifact,
    Ask,
    BranchReport,
    Budget,
    Commitment,
    Cost,
    TacoAgent,
    Task,
    current_job,
    get_cancel_report,
    make_data_part,
    request_approval,
    with_commitment,
)

from .faults import Gathered, Handler, Kit, _artifact
from .net import card


class SwarmKit(Kit):
    name = "swarm"

    def agent(
        self, name: str, url: str, task_type: str, handler: Handler, peers: list[str] | None = None
    ) -> TacoAgent:
        agent = TacoAgent(
            card(name, url, task_type),
            peers=peers,
            peer_retry_attempts=200,
            peer_retry_delay=0.05,
            share_cancel_report=True,  # the checks read which branch did what
        )
        agent.register_handler(task_type, handler)
        return agent

    async def ask_all(
        self,
        agent: TacoAgent,
        task_type: str,
        data: dict[str, Any],
        *,
        deadline: float | None = None,
        budget: float | None = None,
        revision: Callable[[], str] | None = None,
        other_company: bool = False,
    ) -> Gathered:
        peers = agent.find_peers(task_type)
        slices: list[Budget | None] = [None] * len(peers)
        if budget is not None:
            slices = [*Budget(cost=Cost(amount=budget)).split(len(peers))]
        got = await agent.fan_out(
            [Ask(p, task_type, data, s) for p, s in zip(peers, slices, strict=True)],
            deadline=deadline,
            basis=(lambda: {"M-201": revision()}) if revision else None,
            hop="subcontracted" if other_company else "delegated",
        )
        return Gathered(
            answers={r.peer.name: r.data for r in got.answers},
            firm={
                r.peer.name: r.approval.person
                for r in got.answers
                if r.commitment.binding and r.approval
            },
            not_usable=[r.peer.name for r in got.not_usable],
        )

    async def firm_price(
        self, agent: TacoAgent, data: dict[str, Any], *, ask: bool, then_change: bool
    ) -> Artifact:
        artifact = _artifact(data)
        if not ask:
            return with_commitment(artifact, Commitment.firm_offer)
        artifact = await request_approval(artifact)
        if then_change:
            artifact.parts = [make_data_part({**data, "price": data["price"] * 2})]
        return artifact

    async def approve(self, agent: TacoAgent, person: str) -> bool:
        waiting = agent.pending_approvals()
        for item in waiting:
            agent.approve(item.approval_id, person=person)
        return bool(waiting)

    def told(self, task: Task) -> dict[str, Any]:
        job = current_job()
        if job is None:
            return {}
        cost = job.budget.cost.amount if job.budget and job.budget.cost else None
        return {"budget": cost, "deadline": job.deadline}

    def cancel_report(self, task: Task) -> dict[str, str]:
        found: dict[str, str] = {}

        def walk(branches: list[BranchReport]) -> None:
            for branch in branches:
                found[branch.agent] = branch.outcome
                walk(branch.branches)

        walk(get_cancel_report(task) or [])
        return found
