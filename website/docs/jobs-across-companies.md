---
title: Jobs across companies
description: Ask several agents at once, cancel the whole job, keep every branch inside its limits, and make sure nothing binds your company without a person's approval.
sidebar_position: 7
---

# Jobs across companies

A drawing changes. The general contractor's agent asks six trades, and two of them ask their suppliers. This page shows how to run such a job so that it can be stopped, stays inside its limits and never commits a company by accident.

:::note Proposed
This is an optional A2A extension, [`x-swarm`](./decisions/swarm-layer). It is new and may still change. Agents that do not know it keep working.
:::

## Ask several agents

```python
from taco import Ask, TacoAgent

agent = TacoAgent(card, peers=["https://mech.example/", "https://elec.example/"])

# In a handler, or any time after the agent has started and found its peers:
trades = agent.find_peers("change-order")  # every match, in the order of peers=
result = await agent.fan_out(
    [Ask(peer, "change-order", change) for peer in trades],
    deadline=60,                  # seconds; late agents are canceled
    basis={"M-201": "4"},         # the drawing revision to work from
    hop="subcontracted",          # they are other companies
)

for reply in result.answers:
    print(reply.peer.name, reply.data)
for reply in result.not_usable:   # nobody goes missing silently
    print(reply.peer.name, reply.state, reply.reason)
```

`result.complete` says whether everyone answered. Pass `need=3` to stop after three usable answers.

| State | Meaning |
|---|---|
| `answered` | Use it |
| `failed` | The agent said no, broke, or could not be reached |
| `late` | No answer before the deadline |
| `waiting-for-approval` | The deadline came while a person there was still deciding |
| `out-of-date` | Based on a revision that is no longer current |
| `not-approved` | Claims to be binding, but no person approved this content |
| `not-needed` | Enough others had answered |

Drawings can change while agents work. Pass a function, `basis=lambda: register.current()`, and each answer is checked against the revisions that are current when it arrives.

## Delegated or subcontracted

Choose per request. The difference is what the other agent learns.

| It gets | `delegated` | `subcontracted` |
|---|---|---|
| Deadline, revisions, how many more times the job may be passed on | yes | yes |
| Your task ids | yes | no, only an opaque reference |
| Your budget for this branch | yes | no |

Use `delegated` for agents that work for you, and `subcontracted` for another company.

## Stay inside your limits

```python
from taco import Budget, Cost, current_job

async def price_change(task, data):
    job = current_job()      # None when the caller sent no job
    if job and job.budget:
        slices = job.budget.split(len(suppliers))
```

A budget is what a branch may spend on doing the work, not the price of the work. When your job has one, every `Ask` needs its own slice, and slices that add up to more than you have raise `JobLimitError`. Deadlines and depth are passed on for you and only get tighter. The depth limit is also what ends a loop between two agents.

## Cancel the whole job

Cancel the task you started. Every request made with `fan_out` inside its handler is canceled too, all the way down.

```python
from taco import get_all_stopped, get_cancel_report

task = await client.cancel_task(task_id)
print(get_all_stopped(task))          # True, False, or None when it does not say
for branch in get_cancel_report(task) or []:
    print(branch.agent, branch.outcome, branch.all_stopped)
```

The outcome is `stopped`, `already-finished` or `could-not-stop`. `all_stopped` is `None` when the agent does not say what happened below it.

By default a caller only learns whether everything stopped, so it cannot find out who your agents and suppliers are. The report with names needs `TacoAgent(share_cancel_report=True)`. Set that only on agents that nobody outside your company can call. A request made with `send_to_peer` is not part of the job and is not canceled.

## Nothing binds without a person

Every answer is `information` unless it says otherwise. To send a firm price, ask for approval in the handler:

```python
from taco import request_approval

async def quote(task, data):
    artifact = build_quote(data)
    return await request_approval(artifact, commitment="firm-offer")
```

The task waits in A2A's `auth-required` state. Your own tool shows the person what is waiting and passes on their decision:

```python
for item in agent.pending_approvals():
    show(item.artifact, item.reason)

agent.approve(item.approval_id, person="Priya Nair")
agent.reject(item.approval_id, person="Priya Nair", reason="margin too low")  # reason stays with you
```

- The approval covers exactly what was shown, including the name and description. If the handler changes any of it afterwards, the task fails.
- `request_approval` does not work in a streaming handler, because its parts have already been sent.
- No A2A message can approve anything. Put `approve` behind your own login, and check who the person is.
- The receiving side reads it with `reply.commitment` and `reply.approval.person`.

An approval is the other company's statement. It is not signed, and TACO does not say whether it is legally binding.

## Say what an answer was based on

Answers inside a job carry the agent's name, the revisions it was asked to use and a hash of its input: `reply.source`. If your agent really used something else, say so:

```python
from taco import with_basis

return with_basis(artifact, {"M-201": "3"})
```

The server adds the agent's name itself. If you pass on an answer you got from a supplier, the supplier's name and source are removed first.

## Limits of this version

- Pending approvals and running jobs are kept in memory. A restart loses them.
- Another company's agent can ignore a budget or a cancel. You will see `could-not-stop`, or a late answer.
- Credentials are up to you: give each request its own with `Ask(..., headers={...})`. Never pass on your caller's token ([security](./security#token-delegation)).

## On the wire

For agents that do not use the Python SDK. Everything is optional and lives in `metadata`, under the key `https://taco.construction/extensions/x-swarm/v1`.

| Where | Field | Content |
|---|---|---|
| Request | `job` | `hop`, `jobRef`, `depth`, `maxDepth`, `deadline` (with time zone), `basis`, and for delegated work `rootTaskId`, `parentTaskId`, `budget` |
| Artifact | `commitment` | `information`, `proposal`, `firm-offer` or `accepted` |
| Artifact | `approval` | `person`, `contentHash`, `approvedAt` |
| Artifact | `source` | `agent`, `basis`, `inputHash` |
| Canceled task | `allStopped` | Whether everything below stopped. Left out when unknown |
| Canceled task | `cancelReport` | Only if the agent's owner shares it. A list of `agent`, `outcome`, `detail`, `allStopped`, `branches` |

```json
{
  "metadata": {
    "taskType": "change-order",
    "https://taco.construction/extensions/x-swarm/v1": {
      "job": {
        "hop": "subcontracted",
        "jobRef": "9f2c41d07ab35e68",
        "depth": 1,
        "maxDepth": 5,
        "deadline": "2026-12-24T15:04:05Z",
        "basis": { "M-201": "4" }
      }
    }
  }
}
```

`contentHash` is the SHA-256 of the artifact's parts as JSON: sorted keys, no spaces, whole numbers written without a decimal point, and part metadata left out.

An agent must refuse a job whose `depth` is above its `maxDepth` or whose `maxDepth` is above 32, and must not pass on a higher `maxDepth`, a later `deadline` or a larger `budget` than it was given.

## Does it work?

The [benchmark](https://github.com/pelles-ai/taco/tree/main/benchmarks) breaks things on purpose and counts what happens. The pattern without this layer passes 2 of 8 checks; with it, all 8. These checks use scripted agents. Results with real language models are not in yet.
