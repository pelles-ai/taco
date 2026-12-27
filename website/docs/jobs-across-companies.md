---
title: Jobs across companies
description: Ask several agents at once, cancel the whole job, keep every branch inside its limits, and make sure nothing binds your company without a person's approval.
sidebar_position: 7
---

# Jobs across companies

A drawing changes. The general contractor's agent asks six trades, and two of them ask their suppliers. We call that a **shared job**. This page shows how to run one so that it can be stopped, stays inside its limits and never commits a company by accident.

:::note Experimental
This is an optional A2A extension, [`x-swarm`](./decisions/swarm-layer). The Python methods may still change in a minor version. Agents that do not know the extension keep working.
:::

To see one first, [follow a recorded job](pathname:///how-it-works). It shows round by round who asks whom, and what each answer changes. Or [break one](pathname:///break-the-job): silence a company or change the drawing while nine agents work in your browser. To run one yourself, start [`shared_job.py`](https://github.com/pelles-ai/taco/blob/main/examples/shared_job.py): three agents in one file, and you approve the prices.

The code below goes inside an `async` function. `card` is your own [agent card](./getting-started/build-agent), and `change` is the data you send.

## Ask several agents

```python
from taco import Ask, TacoAgent

agent = TacoAgent(card, peers=["https://mech.example/", "https://elec.example/"])

await agent.discover_peers()      # only in a script: a running agent does it by itself
trades = agent.find_peers("change-order-analysis")  # every match, in the order of peers=
result = await agent.fan_out(
    [Ask(peer, "change-order-analysis", change) for peer in trades],
    deadline=60,                  # seconds; late agents are canceled
    basis={"M-201": "4"},         # the drawing revision to work from
    hop="subcontracted",          # they are other companies
)

for reply in result.answers:
    print(reply.peer.name, reply.data)
for reply in result.not_usable:   # asked, but no usable answer
    print(reply.peer.name, reply.state, reply.reason)
for url in result.missing_peers:  # never reached, so never asked
    print(url, "could not be reached")
```

`result.complete` says whether everyone you asked answered. It is false when you asked nobody.

It does not cover an agent that was never reached. Such an agent is not in `find_peers`, because nobody knows yet what it does, so you cannot have asked it. `result.missing_peers` lists those addresses, and a running agent keeps trying them. If everybody in `peers=` matters, check both. Pass `need=3` to stop after three usable answers.

| State | Meaning |
|---|---|
| `answered` | Use it |
| `failed` | The agent said no, broke, could not be reached, or sent something that cannot be read. In [rounds](#ask-in-rounds) also: its answer did not pass your check |
| `late` | No answer before the deadline |
| `waiting-for-approval` | The deadline came while a person there was still deciding |
| `out-of-date` | Based on a revision that is no longer current |
| `not-approved` | Claims to be binding, but no person approved this content |
| `not-needed` | Enough others had answered |
| `not-asked` | Only in [rounds](#ask-in-rounds): they ended before this question was sent |

Drawings can change while agents work. Pass a function, `basis=lambda: register.current()`, and each answer is checked against the revisions that are current when it arrives.

## Give more time

Mechanical is still waiting for its supplier, and your deadline is close. Make the deadline a `Deadline`, and you can move it later while everyone keeps working:

```python
import asyncio
from taco import Deadline

limit = Deadline(60)          # seconds, counted from now
job = asyncio.create_task(agent.fan_out(asks, deadline=limit))

# Meanwhile, somewhere else in your program:
for told in await limit.extend(120):      # two minutes later than it was
    if not told.accepted:
        print(told.peer.name, "does not know:", told.detail)

result = await job
```

Nothing starts again. Each agent hears the new deadline and passes it on to the agents it asked, so mechanical's supplier keeps working too. It works the same with `coordinate`.

- Do it while there is time left. Agents work to the old deadline until they hear of the new one, and once it has passed, `extend` raises `RuntimeError`.
- `extend` lists everyone who is still working. You wait longer for all of them. An agent that is not `accepted`, for example because its software is older than TACO 0.14, may still stop waiting for its own suppliers at the old deadline.
- `accepted` is about the agent you asked. It does not say whether that agent could reach its own suppliers.
- You cannot give more time than you have. If your own caller's deadline is earlier, that one counts.
- With `coordinate`, this moves the deadline for all rounds together. A `round_deadline` stays as it is.

Inside a handler, `current_job().deadline` moves when your caller gives more time, so look at it again instead of keeping a copy.

## Ask in rounds

Often one answer changes the next question. Mechanical needs more power, so electrical has to be asked, and the new transformer heats a room, so mechanical has to be asked again. `coordinate` asks again until nothing changes. You write one function: given the answers so far, what should everyone be asked?

```python
from pydantic import BaseModel
from taco import Ask

class Need(BaseModel):
    trade: str
    kind: str
    amount: float

class Impact(BaseModel):
    totalCostImpact: float
    needs: list[Need] = []

trades = {peer.trade: peer for peer in agent.find_peers("change-order-analysis")}  # one per trade
lead = trades["mechanical"]                     # fails here if nobody does mechanical

def check(reply):
    for need in Impact.model_validate(reply.data).needs:
        if need.trade not in trades:
            raise ValueError(f"no agent for {need.trade}")

def questions(answers):
    needs = {trade: [] for trade in trades}
    for reply in answers:                       # empty the first time
        for need in Impact.model_validate(reply.data).needs:
            needs[need.trade].append({"kind": need.kind, "amount": need.amount})
    return [
        Ask(peer, "change-order-analysis", {"change": change, "needs": needs[trade]})
        for trade, peer in trades.items()
        if peer is lead or needs[trade]
    ]

result = await agent.coordinate(
    questions,
    check=check,
    hop="subcontracted",
    basis={"M-201": "4"},
    deadline=600,          # seconds for all rounds together
    round_deadline=120,    # one silent agent cannot use up all of it
)
if result.complete and not result.missing_peers:
    total = sum(reply.data["totalCostImpact"] for reply in result.answers)
```

- Return **every** question that should stand now, not only the new ones. TACO sends the ones that changed.
- Leave an agent out, and its question and its answer are dropped.
- `check` runs on each new answer. If it raises, that agent counts as `failed` and the others go on. An error in `questions` ends the whole job, so let `check` cover everything that `questions` relies on.
- Always set a deadline. Without one, a silent agent holds the round open for good.
- Build the same question the same way every time. A list in another order counts as a change.
- Each answer comes from another company. Pass on the fields a trade needs, never the whole answer: it may hold a price the others should not see, or text that tries to instruct their agents.
- Ask for proposals while rounds are running, and for firm offers once the result is complete. Otherwise a person has to approve every new version.

`result.stopped` says how it ended:

| Stopped | Meaning |
|---|---|
| `settled` | No question was left to ask |
| `in-circles` | The same set of questions came up again |
| `out-of-rounds` | `max_rounds` (10 by default) was reached |
| `out-of-time` | The deadline passed |
| `out-of-budget` | The next round does not fit this job's budget |

Use a total only when `result.complete` is true: it settled, somebody was asked and nobody who was asked is missing. It cannot know about a trade you never asked ([below](#find-who-does-the-work) is a way to find it). That is why the example also looks at `missing_peers` and refuses a need nobody can take. `result.not_usable` names the rest and why. Here `out-of-date` also covers an answer whose question changed later without being asked again.

An agent that fails or is late is not asked again while its question and the drawing revisions stay the same.

### Find who does the work

In the example above, mechanical says which trade it needs. Often it only knows what it needs: 60 A of power. Then you keep a list of who does what, and that list can be wrong. A trade you forgot is never asked, and the total looks finished without it.

Give `coordinate` a `SharedWork` instead of a function. It asks whoever your list names, and asks everyone about work that nobody takes:

```python
from taco import Ask, SharedWork

peers = agent.find_peers("change-order-analysis")
trades = {peer.trade: peer for peer in peers}
my_list = {"power": "electrical", "drain": "plumbing"}   # may be incomplete or wrong

work = SharedWork(
    peers=peers,                                  # everyone who may be asked
    who_does={kind: trades[t] for kind, t in my_list.items() if t in trades},
    lead=trades["mechanical"],                    # asked first
    fields=("kind", "amount", "unit"),            # all that others see of a need
    allowed={"kind": ["power", "drain", "heat", "crane"], "unit": ["A", "gpm", "kW", "each"]},
    ask=lambda peer, needs, answers: Ask(
        peer, "change-order-analysis", {"change": change, "needs": needs}
    ),
)
result = await agent.coordinate(work, hop="subcontracted", deadline=600)

for need in result.open_needs:
    print(need.need, need.reason)                 # {'kind': 'crane', ...} nobody has taken it
```

Every agent answers with two lists next to its price:

```json
{
  "totalCostImpact": 41000,
  "needs": [{ "kind": "heat", "amount": 9, "unit": "kW" }],
  "needsIncluded": [{ "needId": "1", "kind": "power", "amount": 60, "unit": "A" }]
}
```

- `needs` is what its work needs from others. `[]` means nothing. An answer without the list counts as `failed`, and so does one with more than 100 needs, or with a value that is not a number or one line of up to 100 characters.
- `allowed` lists the values you accept in a field. An answer with any other value counts as `failed`, and nobody else sees it. Text in a field you do not list was written by one company and is read by the agents of others. If those use a language model, such a text can try to give it instructions. So list the values where you can, and have your agents treat a need as data, not as instructions.
- `needsIncluded` repeats, unchanged, the needs it was sent that it takes on and has priced. TACO gives each one a `needId`, so that two equal needs can be told apart. An agent whose software drops that field counts as `failed`. An agent that leaves the list out takes nothing. If there is nothing for it to do, it answers with no cost and two empty lists.
- `result.complete` is true only when every need has exactly one taker. Work that nobody takes, or that two companies take, is in `result.open_needs`. So is work that companies only pass on to each other.
- A need that nobody takes goes to everyone in `peers`, without saying who needs it. List only companies that may see it.
- After a new drawing revision the job starts again from the lead.
- `ask` also gets all answers so far. Do not pass another company's price on.

What it does not find:

- **A trade that is affected although nobody needs anything from it**, unless you ask it from the start. `lead=peers` asks everyone.
- **Companies that did not answer.** When everyone is asked about a need and somebody takes it, the result can be complete without the others. `result.no_answer` names those that failed or were late: they may be affected too, or want the same work. Peers that were never found are in `result.missing_peers`.
- **Somebody else for a trade that fails.** If the agent on your list does not answer, nobody else is asked. The result names it and is not complete.
- **Work that two trades only do for each other.** If power is needed because of heat, and heat because of power, and one of the two also needs something of its own, TACO cannot tell that the reason for it is gone. Both stay in the total.

## Watch a job

Start your agents with `enable_monitor=True`, then name them:

```bash
taco map http://localhost:8001 http://localhost:8002 http://localhost:8003
```

![The job map of a job with a late company. Each agent has a row, and time runs from left to right. The plumbing agent's bar is red, and its details say that no answer came before the deadline and that it stopped.](/img/job-map.jpg)

A page opens on your machine and follows every shared job of these agents. Each agent has a row below whoever asked it, and each question is a bar. Click a bar to see its deadline, its reason and what a cancel did. An outlined bar was asked again in a later round.

- It shows who and when, not the requests or the answers. It does show the reasons agents gave, for example for a failure, and those are their own words.
- It sees only agents you name. If you watch the contractor alone, a trade shows up, but the suppliers it asked do not. Other companies' monitors are not yours to read.
- An agent whose monitor has a token needs it here too: add `#token=...` to its address, or `taco --token ... map` if all of them share one.
- The agent that asks has to be a running agent. A [script](#in-a-script) has no monitor, so its questions show only at the agents that received them.

To try it, run [`shared_job.py --map`](https://github.com/pelles-ai/taco/blob/main/examples/shared_job.py).

## Play a job again

The map forgets a job when you stop it. To keep every job, name a folder:

```bash
taco map http://localhost:8001 http://localhost:8002 http://localhost:8003 --save jobs/
```

Each job becomes one web page. A job that is still running when you stop the map is saved as far as it got. To keep a single job, press **Save this job** on the map.

[Open a saved job](pathname:///saved-job.html). Press **Play**, or step through what happened. Our example has two runs of one job, by agents without an AI model. In the first run, plumbing never answers.

To compare your own runs, put them on one page:

```bash
taco replay jobs/
```

Then pick a second job under **Compare with**. You see what each agent did in both, how long it took and which revision of the drawings it was asked about.

- A saved page needs no server and no TACO, and it loads nothing from the internet. You can send it to somebody.
- Look through it before you do. It has no requests and no answers, so no prices. But it has the names and addresses of the agents, including the suppliers a trade asked if you watched them too, and the reasons agents gave in their own words.
- It cannot say why a price is what it is. It says who was asked, in which order, and who was missing.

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

Cancel the task you started. Every request made with `fan_out` inside its handler is canceled too, all the way down. Agents built with the SDK stop. Another company's agent may ignore it, and then you see that it could not be stopped.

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
    if ask_person(item.artifact, item.reason):
        agent.approve(item.approval_id, person="Priya Nair")
    else:  # the reason stays with you
        agent.reject(item.approval_id, person="Priya Nair", reason="margin too low")
```

The first decision counts. A second one raises `KeyError`.

- The approval covers exactly what was shown, including the name and description. If the handler changes any of it afterwards, the task fails.
- `request_approval` does not work in a streaming handler, because its parts have already been sent.
- No A2A message can approve anything. Put `approve` behind your own login, and check who the person is.
- The receiving side reads it with `reply.commitment` and `reply.approval.person`.

An approval is the other company's statement. It is not signed, and TACO does not say whether it is legally binding.

## Survive a restart

People take hours to approve a price, and agents restart with every update. By default a restart loses the work in progress. Give the agent two files, and say what may happen afterwards:

```python
from taco import JsonFileTaskStore, JsonFileWorkStore, TacoAgent, request_approval

agent = TacoAgent(
    card,
    task_store=JsonFileTaskStore("tasks.json"),  # what callers see
    work_store=JsonFileWorkStore("work.json"),   # what it takes to go on
    peers=suppliers,
)

async def quote(task, data):
    artifact = await build_quote(data)           # asks the suppliers
    return await request_approval(artifact, final=True)

agent.register_handler("estimate", quote, run_again=True)
```

When the agent starts again:

| What was open | What happens |
|---|---|
| An answer that waited for a person, with `final=True` | It keeps waiting, with the same approval id. Once approved, it goes out as it was shown |
| A handler registered with `run_again=True` | It starts over. Suppliers that already answered are not asked again |
| Anything else | The task fails. The caller is told that the agent restarted and does not know how far it got. The agents it had asked are told to stop |

- Set `final=True` only if the handler does nothing after `request_approval` but return its answer. After a restart, code behind it does not run, and a rejection fails the task.
- Set `run_again=True` only if doing the work twice does no harm. A handler that places an order should not have it.
- A supplier's answer is used again only for the same question, on the same drawings. If the handler asks something else, the old request is canceled once the handler ends or asks for the final approval.
- A handler does not start over once its deadline has passed, or after the process has crashed with it more than 5 times. The task fails instead.
- An orderly stop waits up to 6 seconds for finished work to be saved. If the process is killed instead, the last moment can be lost. A supplier may then be asked twice, a person may have to approve again, or work that was done may be reported as failed.
- `fan_out` and `coordinate` wait up to 30 seconds for an agent that goes away while it works. An agent that is down when it is first asked counts as failed at once.

Keep `work.json` as private as the tasks. It holds requests, callers' names and answers nobody approved yet, but no tokens. After a restart, `current_auth()` has the caller's name and scopes and no other claims. Headers you gave to an `Ask` are not kept either, so a supplier that needs them can refuse the cancel.

`JsonFileWorkStore` is for one process. For a database, write a class with `load`, `save` and `delete` ([`WorkStore`](./sdk-reference/persistence#workstore)). Webhooks need a store of their own, `A2AServer(push_config_store=...)`. If you mount the agent's app inside another app, call `await agent.server.resume()` at the start and `await agent.server.pause()` at the end.

## Say what an answer was based on

Answers inside a job carry the agent's name, the revisions it was asked to use and a hash of its input: `reply.source`. If your agent really used something else, say so:

```python
from taco import with_basis

return with_basis(artifact, {"M-201": "3"})
```

The server adds the agent's name itself. If you pass on an answer you got from a supplier, the supplier's name and source are removed first.

## In a script

A script that asks others without serving its own agent has to do two things itself. First, call `await agent.discover_peers()`, or `find_peers` finds nobody.

Second, close the agent. A served agent finishes its cancels when it shuts down. A script has to wait for them, or late agents may keep working:

```python
try:
    result = await agent.fan_out(asks, deadline=60)
finally:
    await agent.close()
```

## Limits of this version

- A restart loses open work, unless the agent has a [`work_store`](#survive-a-restart). A `fan_out` outside a handler is always lost.
- Another company's agent can ignore a budget or a cancel. You will see `could-not-stop`, or a late answer.
- Credentials are up to you: give each request its own with `Ask(..., headers={...})`. Never pass on your caller's token ([security](./security#token-delegation)).

## On the wire

For agents that do not use the Python SDK. Everything is optional and lives in `metadata`, under the key `https://taco.construction/extensions/x-swarm/v1`.

| Where | Field | Content |
|---|---|---|
| Request | `job` | `hop`, `jobRef`, `depth`, `maxDepth`, `deadline` (with time zone), `basis`, and for delegated work `rootTaskId`, `parentTaskId`, `budget` |
| Message to a running task | `moreTime` | `deadline`: the new one, with time zone. See [below](#more-time-for-a-running-task) |
| Task, in reply to that | `moreTime` | `deadline`: the one that counts now |
| Artifact | `commitment` | `information`, `proposal`, `firm-offer` or `accepted` |
| Artifact | `approval` | `person`, `contentHash`, `approvedAt` |
| Artifact | `source` | `agent`, `basis`, `inputHash` |
| Canceled task | `allStopped` | Whether everything below stopped. Left out when unknown |
| Canceled task | `cancelReport` | Only if the agent's owner shares it. A list of `agent`, `outcome`, `detail`, `allStopped`, `branches` |

```json
{
  "metadata": {
    "taskType": "change-order-analysis",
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

Read an `outcome` you do not know as `could-not-stop`: a later version may add some.

### More time for a running task

An agent that can move a deadline says so on its card: `"params": {"moreTime": true}` on the extension. Do not send `moreTime` to any other agent. It could take the message for a new request and start the work again.

The caller sends `message/send` with the `taskId` of the task and `moreTime` in the metadata. The agent does not read the parts of that message. It must not start any work for it, whatever state the task is in. It answers with the task, and `moreTime.deadline` in the task's metadata says which deadline counts now. A deadline only ever moves later, so an earlier one changes nothing, and it is safe to send the same message twice.

It answers with an error when nobody is working on the task (`-32004`), or when the task has no deadline or the new one cannot be read (`-32602`). Only the caller of a task may give it more time.

### The content hash

`contentHash` is `sha256:` and the SHA-256, in lowercase hex, of a JSON array with one object per part, in order:

| Part | Object |
|---|---|
| Text | `text` |
| Data | `data` |
| File | `url` or `raw` (base64), and `filename` and `mediaType` when they are set |

These are the field names of A2A v1. An agent that speaks v0.3 uses them too. Leave out everything else, such as `kind`, the part's metadata and the `mediaType` of a text or data part. Write the array in the canonical form of [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785) and encode it as UTF-8. In that form keys are sorted, there are no spaces, and numbers look as they do in JavaScript. `null` values inside `data` stay. `inputHash` is made the same way from the request's data.

To check your code, this array:

```json
[{"text":"Prix ferme: 41 000 €"},{"data":{"huge":1e+21,"note":null,"rate":0.000001,"tiny":1e-7,"total":41000}},{"filename":"quote.pdf","mediaType":"application/pdf","url":"https://trade.example/quote.pdf"}]
```

has the hash `sha256:4dafd0064fbcdd0d435ba3d5cbf1b1c608026e4b570f353962ec09354b7437b5`.

An agent must refuse a job whose `depth` is above its `maxDepth` or whose `maxDepth` is above 32, and must not pass on a higher `maxDepth`, a later `deadline` or a larger `budget` than it was given. After `moreTime`, the new deadline is the one it was given.

## Does it work?

The [benchmark](https://github.com/pelles-ai/taco/tree/main/benchmarks) breaks things on purpose and counts what happens. The pattern without this layer passes 2 of 8 checks; with it, all 8. These checks use scripted agents. With real language models there are only small practice runs so far, too few for a verdict. In them, asking in rounds from code was as accurate as a model that coordinates in plain text, at roughly two thirds of the cost. The saving came from the code, not from the message types.
