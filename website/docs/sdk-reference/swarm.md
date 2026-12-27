---
title: "Jobs across companies"
description: "Ask several agents at once, cancel a whole job, pass limits on, and get a person's approval before an answer binds your company."
sidebar_position: 5
---

:::info Generated
This page is generated from the SDK source by [`website/scripts/gen-sdk-reference.py`](https://github.com/pelles-ai/taco/blob/main/website/scripts/gen-sdk-reference.py).
Edit the source docstrings (or this script) and re-run; do not edit
this MDX by hand.
:::

# Jobs across companies

Ask several agents at once, cancel a whole job, pass limits on, and get a person's approval before an answer binds your company.

## `Ask`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L920)

One request in a :meth:`~taco.TacoAgent.fan_out`.

#### Constructor

```python
Ask(peer: 'Peer', task_type: 'str', data: 'dict[str, Any]', budget: 'Budget | None' = None, headers: 'dict[str, str] | None' = None) -> None
```


## `Peer`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L903)

An agent this one can ask, at the address it was found at.

#### Constructor

```python
Peer(url: 'str', card: 'AgentCard') -> None
```


## `Reply`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L944)

What came back for one :class:`Ask`.

#### Constructor

```python
Reply(ask: 'Ask', state: 'ReplyState', reason: 'str | None' = None, task: 'Task | None' = None) -> None
```


## `FanOutResult`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L1198)

Every reply, sorted into the ones to use and the ones not to.

#### Constructor

```python
FanOutResult(replies: 'list[Reply]', needed: 'int', missing_peers: 'list[str]' = <factory>) -> None
```


## `Deadline`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L995)

A deadline you can move later while the agents are working.

Pass it as ``deadline=`` instead of a number. The seconds count from the
moment you make it::

    limit = Deadline(60)
    job = asyncio.create_task(agent.fan_out(asks, deadline=limit))
    ...
    for told in await limit.extend(120):
        print(told.peer.name, told.accepted, told.detail)
    result = await job

#### Constructor

```python
Deadline(seconds: 'float') -> 'None'
```

#### Methods

### `extend()`

```python
async def extend(self, seconds: 'float') -> 'list[MoreTime]'
```

Move the deadline later, and tell everyone who is still working.

No work starts again. Each agent passes the new deadline on to the
agents it asked itself, unless it set them an earlier one of its own.

Call it while there is time left. An agent works to the old deadline
until it hears of the new one. Call it from the event loop that runs
the job.

Args:
    seconds: How much later than the deadline is now.

Returns:
    One entry for each agent that is still working. You wait longer
    for all of them. One that is not ``accepted`` may still stop
    waiting for its own suppliers at the old deadline.

Raises:
    RuntimeError: The deadline has passed, so late agents are already
        being canceled.


## `MoreTime`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L983)

Whether one agent knows that it has more time.

#### Constructor

```python
MoreTime(peer: 'Peer', accepted: 'bool', deadline: 'datetime | None', detail: 'str | None' = None) -> None
```


## `Coordination`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/coordination.py#L73)

How a :meth:`~taco.TacoAgent.coordinate` ended.

#### Constructor

```python
Coordination(replies: 'list[Reply]', stopped: 'Stopped', rounds: 'int', requests: 'int', missing_peers: 'list[str]' = <factory>, open_needs: 'list[OpenNeed]' = <factory>, no_answer: 'list[Peer]' = <factory>) -> None
```


## `SharedWork`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/shared_work.py#L69)

Who is asked about what, for :meth:`taco.TacoAgent.coordinate`.

Args:
    peers: Everyone who may be asked. A need that nobody takes is shown to
        all of them, so list only companies that may see it.
    who_does: The agent to ask first for each kind of work. It may be
        incomplete or wrong.
    lead: The agent, or agents, asked from the start. Pass all of *peers*
        to ask everyone about the change itself. That also finds a trade
        that is affected although nobody needs anything from it.
    ask: Builds the question for one agent: ``ask(peer, needs, answers)``.
        Build it the same way every time, and pass on *needs* unchanged.
        Each has a ``needId``, so that equal needs can be told apart.
    fields: The fields of a need that are passed on: one line of text of up
        to 100 characters, a number, true, false or null. Everything else
        in it stays with you, such as a note with a price.
    allowed: The values you accept in some of these fields, such as
        ``{"kind": ["power", "drain"], "unit": ["A", "kW"]}``. An answer
        with another value does not count. Text in a field that is not
        listed here was written by one company and is read by the agents
        of others, so they must not follow instructions in it.
    kind: The field that says what kind of work it is. One of *fields*.
    needs: Where an answer lists what its work needs from others, at most
        100. An answer without this list does not count: nobody would know
        that something is missing. ``[]`` means that it needs nothing.
    included: Where an answer repeats, unchanged, the needs it was sent
        that it does and has priced.

#### Constructor

```python
SharedWork(*, peers: 'Iterable[Peer]', who_does: 'Mapping[str, Peer]', lead: 'Peer | Sequence[Peer]', ask: 'AskAbout', fields: 'Sequence[str]', allowed: 'Mapping[str, Collection[Any]]' = <factory>, kind: 'str' = 'kind', needs: 'str' = 'needs', included: 'str' = 'needsIncluded') -> None
```


## `OpenNeed`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/shared_work.py#L49)

Work that does not have exactly one company doing it.

#### Constructor

```python
OpenNeed(need: 'Need', needed_by: 'Peer', taken_by: 'list[Peer]') -> None
```


## `JobLink`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L139)

*Extends:* `A2ABaseModel`

Which job a request belongs to, and the limits it comes with.

``delegated``: the agent works on the caller's behalf, inside the caller's
limits. ``subcontracted``: another company takes the work on in its own
name. It gets a reference, a deadline and the revisions, and never the
caller's task ids or budget.

#### Constructor

```python
JobLink(*, hop: Literal['delegated', 'subcontracted'], jobRef: str, depth: Annotated[int, Ge(ge=1)], maxDepth: Annotated[int, Ge(ge=1), Le(le=32)], deadline: pydantic.types.AwareDatetime | None = None, basis: dict[str, str] = <factory>, rootTaskId: str | None = None, parentTaskId: str | None = None, budget: taco.swarm.Budget | None = None) -> None
```


## `current_job()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L779)

```python
current_job() -> 'JobLink | None'
```

The job and limits the current handler works under.

``None`` outside a handler, or when the caller sent no job. Its
``deadline`` moves when the caller gives more time, so look at it again
instead of keeping a copy.

## `Budget`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L118)

*Extends:* `A2ABaseModel`

What one branch may spend on doing the work (not the price of the work).

Field names follow the A2A proposal a2aproject/A2A#2121.

#### Constructor

```python
Budget(*, cost: taco.swarm.Cost | None = None, tokens: taco.swarm.TokenLimit | None = None) -> None
```

#### Methods

### `split()`

```python
def split(self, ways: 'int') -> 'list[Budget]'
```

Equal slices that never add up to more than the whole.


## `Cost`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L109)

*Extends:* `A2ABaseModel`

Base class for shared behavior across A2A data models.

Provides a common configuration (e.g., alias-based population) and
serves as the foundation for future extensions or shared utilities.

This implementation provides backward compatibility for camelCase aliases
by lazy-loading an alias map upon first use. Accessing or setting
attributes via their camelCase alias will raise a DeprecationWarning.

#### Constructor

```python
Cost(*, amount: Annotated[float, Ge(ge=0), AllowInfNan(allow_inf_nan=False)], currency: str = 'USD') -> None
```


## `TokenLimit`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L114)

*Extends:* `A2ABaseModel`

Base class for shared behavior across A2A data models.

Provides a common configuration (e.g., alias-based population) and
serves as the foundation for future extensions or shared utilities.

This implementation provides backward compatibility for camelCase aliases
by lazy-loading an alias map upon first use. Accessing or setting
attributes via their camelCase alias will raise a DeprecationWarning.

#### Constructor

```python
TokenLimit(*, limit: Annotated[int, Ge(ge=0)]) -> None
```


## `JobLimitError`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L219)

*Extends:* `TacoTaskError`

The request would go past the job's depth or budget.

#### Constructor

```python
JobLimitError(*args)
```


## `Commitment`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L166)

*Extends:* `Enum`

How far an answer binds the company that gives it.

#### Constructor

```python
Commitment(*values)
```


## `request_approval()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L790)

```python
request_approval(artifact: 'Artifact', *, commitment: 'Commitment | str' = <Commitment.firm_offer: 'firm-offer'>, reason: 'str | None' = None, final: 'bool' = False) -> 'Artifact'
```

Wait until a person at this company approves ``artifact``, then return it.

Call it inside a handler and return the result. The task shows the caller
``auth-required`` meanwhile: A2A's state for "someone on this side has to
act; the task goes on by itself afterwards". The person's own tool lists
what waits with ``agent.pending_approvals()`` and answers with
``agent.approve(...)`` or ``agent.reject(...)``. No A2A message can approve
anything, so another company's agent cannot either.

Args:
    artifact: The answer the person decides about.
    commitment: How binding it becomes.
    reason: Why somebody has to look at it.
    final: This is the task's answer, and the handler does nothing after
        this call but return it. With a ``work_store`` it then keeps
        waiting when the server restarts. Once it is approved it goes out
        as it was shown, without running the handler again.

Raises:
    ApprovalRejected: The person said no. The task fails with that message.
    RuntimeError: Called outside a handler, or in a streaming handler:
        its parts have already gone out when the person decides.

## `PendingApproval`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L509)

An answer waiting for a person.

#### Constructor

```python
PendingApproval(approval_id: 'str', task_id: 'str', artifact: 'Artifact', commitment: 'Commitment', content_hash: 'str', reason: 'str | None' = None, decided: 'bool' = False, *, _decision: 'asyncio.Future[Approval]') -> None
```


## `Approval`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L179)

*Extends:* `A2ABaseModel`

A named person said yes to one exact content.

#### Constructor

```python
Approval(*, person: Annotated[str, MinLen(min_length=1)], contentHash: str, approvedAt: pydantic.types.AwareDatetime) -> None
```


## `ApprovalRejected`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L215)

*Extends:* `TacoTaskError`

A person said no to a binding answer.

#### Constructor

```python
ApprovalRejected(*args)
```


## `Source`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L187)

*Extends:* `A2ABaseModel`

What an answer was based on.

#### Constructor

```python
Source(*, agent: str, basis: dict[str, str] = <factory>, inputHash: str | None = None) -> None
```


## `BranchReport`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L196)

*Extends:* `A2ABaseModel`

What happened to one branch of a canceled job.

#### Constructor

```python
BranchReport(*, agent: str, outcome: Literal['stopped', 'already-finished', 'could-not-stop'], detail: str | None = None, allStopped: bool | None = None, branches: list[taco.swarm.BranchReport] = <factory>) -> None
```


## `get_all_stopped()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L434)

```python
get_all_stopped(task: 'Task') -> 'bool | None'
```

Whether everything a canceled task had started stopped too.

``None``: the agent does not know or does not say.

## `get_cancel_report()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L424)

```python
get_cancel_report(task: 'Task') -> 'list[BranchReport] | None'
```

What happened to each branch of a canceled task. ``None`` if it does not say.

## `get_commitment()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L399)

```python
get_commitment(artifact: 'Artifact') -> 'Commitment'
```

How binding an answer says it is. ``information`` when it does not say.

## `get_approval()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L407)

```python
get_approval(artifact: 'Artifact') -> 'Approval | None'
```

The approval on an answer, if there is one for exactly this content.

## `get_source()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L416)

```python
get_source(artifact: 'Artifact') -> 'Source | None'
```

What an answer says it was based on.

## `with_commitment()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L375)

```python
with_commitment(artifact: 'Artifact', commitment: 'Commitment | str') -> 'Artifact'
```

Say how binding an answer is.

A binding one (``firm-offer``, ``accepted``) also needs an approval. Use
:func:`request_approval` for those: the server refuses to send them
without one.

## `with_basis()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L388)

```python
with_basis(artifact: 'Artifact', basis: 'Mapping[str, str]') -> 'Artifact'
```

Say which document revisions an answer was really based on.

Only needed when they differ from the request, for example when the agent
still holds an older drawing: ``with_basis(artifact, {"M-201": "3"})``.

## `content_hash()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L349)

```python
content_hash(artifact: 'Artifact') -> 'str'
```

A fingerprint of what an artifact says: its parts, in order.

Both companies get the same value, whichever A2A version carried it and
whatever language they use: the guide describes the format and gives an
example. The name, the description, the ids and the metadata are not part
of it. (The answering server checks separately that those did not change
after a person approved them.)

Raises:
    ValueError: The content has no JSON form, for example because a number
        is not finite.

## See also

- [Jobs across companies](/docs/jobs-across-companies)
- [ADR-0011: A control layer for shared jobs](/docs/decisions/swarm-layer)
- [ADR-0012: Code runs the rounds](/docs/decisions/coordinate-in-code)
- [ADR-0015: Survive a restart](/docs/decisions/survive-restarts)
- [ADR-0016: Find who does the work](/docs/decisions/find-who-does-the-work)

