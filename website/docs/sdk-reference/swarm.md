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


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L736)

One request in a :meth:`~taco.TacoAgent.fan_out`.

#### Constructor

```python
Ask(peer: 'Peer', task_type: 'str', data: 'dict[str, Any]', budget: 'Budget | None' = None, headers: 'dict[str, str] | None' = None) -> None
```


## `Peer`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L719)

An agent this one can ask, at the address it was found at.

#### Constructor

```python
Peer(url: 'str', card: 'AgentCard') -> None
```


## `Reply`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L760)

What came back for one :class:`Ask`.

#### Constructor

```python
Reply(ask: 'Ask', state: 'ReplyState', reason: 'str | None' = None, task: 'Task | None' = None) -> None
```


## `FanOutResult`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L799)

Every reply, sorted into the ones to use and the ones not to.

#### Constructor

```python
FanOutResult(replies: 'list[Reply]', needed: 'int', missing_peers: 'list[str]' = <factory>) -> None
```


## `Coordination`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/coordination.py#L65)

How a :meth:`~taco.TacoAgent.coordinate` ended.

#### Constructor

```python
Coordination(replies: 'list[Reply]', stopped: 'Stopped', rounds: 'int', requests: 'int', missing_peers: 'list[str]' = <factory>) -> None
```


## `JobLink`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L123)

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

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L653)

```python
current_job() -> 'JobLink | None'
```

The job and limits the current handler works under.

``None`` outside a handler, or when the caller sent no job.

## `Budget`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L102)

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


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L93)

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


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L98)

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


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L197)

*Extends:* `TacoTaskError`

The request would go past the job's depth or budget.

#### Constructor

```python
JobLimitError(*args)
```


## `Commitment`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L144)

*Extends:* `Enum`

How far an answer binds the company that gives it.

#### Constructor

```python
Commitment(value, names=None, *, module=None, qualname=None, type=None, start=1)
```


## `request_approval()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L662)

```python
request_approval(artifact: 'Artifact', *, commitment: 'Commitment | str' = <Commitment.firm_offer: 'firm-offer'>, reason: 'str | None' = None) -> 'Artifact'
```

Wait until a person at this company approves ``artifact``, then return it.

Call it inside a handler and return the result. The task shows the caller
``auth-required`` meanwhile: A2A's state for "someone on this side has to
act; the task goes on by itself afterwards". The person's own tool lists
what waits with ``agent.pending_approvals()`` and answers with
``agent.approve(...)`` or ``agent.reject(...)``. No A2A message can approve
anything, so another company's agent cannot either.

What waits is kept in memory: it is lost when the process restarts.

Raises:
    ApprovalRejected: The person said no. The task fails with that message.
    RuntimeError: Called outside a handler, or in a streaming handler:
        its parts have already gone out when the person decides.

## `PendingApproval`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L458)

An answer waiting for a person.

#### Constructor

```python
PendingApproval(approval_id: 'str', task_id: 'str', artifact: 'Artifact', commitment: 'Commitment', content_hash: 'str', reason: 'str | None' = None, decided: 'bool' = False, *, _decision: 'asyncio.Future[Approval]') -> None
```


## `Approval`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L157)

*Extends:* `A2ABaseModel`

A named person said yes to one exact content.

#### Constructor

```python
Approval(*, person: Annotated[str, MinLen(min_length=1)], contentHash: str, approvedAt: pydantic.types.AwareDatetime) -> None
```


## `ApprovalRejected`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L193)

*Extends:* `TacoTaskError`

A person said no to a binding answer.

#### Constructor

```python
ApprovalRejected(*args)
```


## `Source`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L165)

*Extends:* `A2ABaseModel`

What an answer was based on.

#### Constructor

```python
Source(*, agent: str, basis: dict[str, str] = <factory>, inputHash: str | None = None) -> None
```


## `BranchReport`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L174)

*Extends:* `A2ABaseModel`

What happened to one branch of a canceled job.

#### Constructor

```python
BranchReport(*, agent: str, outcome: Literal['stopped', 'already-finished', 'could-not-stop'], detail: str | None = None, allStopped: bool | None = None, branches: list[taco.swarm.BranchReport] = <factory>) -> None
```


## `get_all_stopped()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L402)

```python
get_all_stopped(task: 'Task') -> 'bool | None'
```

Whether everything a canceled task had started stopped too.

``None``: the agent does not know or does not say.

## `get_cancel_report()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L392)

```python
get_cancel_report(task: 'Task') -> 'list[BranchReport] | None'
```

What happened to each branch of a canceled task. ``None`` if it does not say.

## `get_commitment()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L367)

```python
get_commitment(artifact: 'Artifact') -> 'Commitment'
```

How binding an answer says it is. ``information`` when it does not say.

## `get_approval()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L375)

```python
get_approval(artifact: 'Artifact') -> 'Approval | None'
```

The approval on an answer, if there is one for exactly this content.

## `get_source()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L384)

```python
get_source(artifact: 'Artifact') -> 'Source | None'
```

What an answer says it was based on.

## `with_commitment()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L343)

```python
with_commitment(artifact: 'Artifact', commitment: 'Commitment | str') -> 'Artifact'
```

Say how binding an answer is.

A binding one (``firm-offer``, ``accepted``) also needs an approval. Use
:func:`request_approval` for those: the server refuses to send them
without one.

## `with_basis()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L356)

```python
with_basis(artifact: 'Artifact', basis: 'Mapping[str, str]') -> 'Artifact'
```

Say which document revisions an answer was really based on.

Only needed when they differ from the request, for example when the agent
still holds an older drawing: ``with_basis(artifact, {"M-201": "3"})``.

## `content_hash()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/swarm.py#L317)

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

