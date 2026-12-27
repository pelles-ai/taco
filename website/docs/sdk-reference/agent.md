---
title: "Agent (server + client pool)"
description: "`TacoAgent` bundles `A2AServer` with a pool of `TacoClient`s, for agents that both receive and call other agents."
sidebar_position: 5
---

:::info Generated
This page is generated from the SDK source by [`website/scripts/gen-sdk-reference.py`](https://github.com/pelles-ai/taco/blob/main/website/scripts/gen-sdk-reference.py).
Edit the source docstrings (or this script) and re-run; do not edit
this MDX by hand.
:::

# Agent (server + client pool)

`TacoAgent` bundles `A2AServer` with a pool of `TacoClient`s, for agents that both receive and call other agents.

## `TacoAgent`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/agent.py#L63)

A TACO agent that can both receive and send A2A requests.

Composes :class:`A2AServer` (inbound), :class:`AgentRegistry` (peer
discovery), and a :class:`TacoClient` pool (outbound calls) into a
single object.

Args:
    agent_card: The construction agent card describing this agent.
    peers: Peer agent URLs for discovery. Accepts either:
        - A file path (str) to a YAML/JSON config with
          ``agents: [{url: "http://..."}]`` format
        - A list of URL strings
        - ``None`` to disable peer communication
    task_store: Optional :class:`TaskStore` for task persistence.
        Defaults to ``InMemoryTaskStore`` (state lost on restart).
        Pass a :class:`JsonFileTaskStore` or ``DatabaseTaskStore``
        for durable storage.
    work_store: Optional :class:`WorkStore`, such as a
        :class:`JsonFileWorkStore`, so that open work and answers that
        wait for a person survive a restart. It needs a durable
        ``task_store``. See :meth:`A2AServer.resume`.
    peer_retry_attempts: How many times to try discovering each peer
        in the background after startup (default 5). A peer still
        missing after that is tried again when a request needs it.
    peer_retry_delay: Seconds between retry attempts (default 2.0).
    peer_startup_wait: Seconds startup waits for the first discovery
        round before the agent starts serving (default 2.0). Discovery
        carries on in the background, so agents that list each other
        as peers find each other once both are up.
    peer_protocol: A2A version for calls to peers: ``"auto"`` (the
        default since 0.8) to use v1 with peers whose card lists it,
        ``"1.0"`` or ``"0.3"``. See :class:`TacoClient`.
    cors_origins: CORS origins for the server. ``None`` (the default)
        disables CORS middleware entirely.
    enable_monitor: Whether to enable the Agent Monitor UI at
        ``/monitor`` on this agent's port.
    monitor_auth_token: Token the monitor's API and WebSocket require
        (open the UI as ``/monitor/#token=<token>``). Set it whenever
        the agent's port is reachable by anyone but you: the monitor
        shows every request and response payload.
    token_verifier: Require a bearer token on inbound task requests
        (see :mod:`taco.auth`); forwarded to :class:`A2AServer`.
        Outbound peer calls take their own credentials through
        ``headers=`` — never forward the caller's token.
    require_task_scope: With ``token_verifier``, require the
        ``taco:task:<taskType>`` scope (default ``True``).
    check_input_types: Refuse files of a media type the card does not
        list (``default_input_modes``). On by default.
    share_cancel_report: When a task is canceled, tell the caller the
        name and outcome of every agent it had asked (see
        :class:`A2AServer`). Only for agents that your own company alone
        can call.
    require_project_scope: With ``token_verifier``, require the token
        to cover the request data's ``projectId``. Defaults to the
        card's ``x-construction.security.projectScoped``.

#### Constructor

```python
TacoAgent(agent_card: 'ConstructionAgentCard', *, task_store: 'TaskStore | None' = None, work_store: 'WorkStore | None' = None, peers: 'list[str] | str | None' = None, peer_retry_attempts: 'int' = 5, peer_retry_delay: 'float' = 2.0, peer_startup_wait: 'float' = 2.0, peer_protocol: 'str' = 'auto', cors_origins: 'list[str] | None' = None, enable_monitor: 'bool' = False, monitor_auth_token: 'str | None' = None, token_verifier: 'TokenVerifier | None' = None, require_task_scope: 'bool' = True, require_project_scope: 'bool | None' = None, share_cancel_report: 'bool' = False, check_input_types: 'bool' = True) -> 'None'
```

#### Methods

### `approve()`

```python
def approve(self, approval_id: 'str', *, person: 'str') -> 'Approval'
```

Approve a waiting answer. See :meth:`A2AServer.approve`.

### `close()`

```python
async def close(self, timeout: 'float' = 5.0) -> 'None'
```

Finish canceling late agents, then close the connections to peers.

The server does this when it shuts down. Call it yourself at the end
of a script that uses :meth:`fan_out` or :meth:`coordinate` without
serving the agent; otherwise agents that were late may keep working.

### `coordinate()`

```python
async def coordinate(self, questions: 'Questions | SharedWork', *, check: 'Check | None' = None, deadline: 'float | Deadline | None' = None, round_deadline: 'float | None' = None, max_rounds: 'int' = 10, basis: 'Basis | None' = None, hop: 'Hop' = 'delegated', max_depth: 'int' = 5) -> 'Coordination'
```

Ask agents in rounds until their answers fit together.

Use it when one agent's answer changes what another has to be asked.
Each round asks everyone whose question changed, all at once, with
:meth:`fan_out`. It ends when no question changes.

An agent that fails or is late is not asked again while its question
and the revisions stay the same. Meanwhile *questions* keeps seeing its
last usable answer. It is not told who failed; the result is.

Set a ``deadline`` or a ``round_deadline``. Without one, a silent
agent, or a person who never approves, holds a round open for good.

Args:
    questions: Gets the usable answers so far (none at first) and
        returns every question that should stand now, also the ones
        already asked. Leaving an agent out withdraws its question and
        drops its answer. It may be called more than once per round,
        and an error in it ends the job. Build the same question the same way every
        time, with lists in a fixed order: any difference counts as a
        change and costs another request.
        Pass a :class:`~taco.SharedWork` instead to have everyone asked
        about work that nobody takes.
    check: Called with each new answer. If it raises, that agent counts
        as ``failed`` and the others go on. Answers come from other
        companies, so check here what *questions* relies on.
    deadline: Seconds for all rounds together. A job's own deadline
        applies when it is earlier. Pass a :class:`~taco.Deadline` to
        be able to move it later.
    round_deadline: Seconds for one round, so that a silent agent
        cannot use up the time of all the others. Moving *deadline*
        later does not make a round longer.
    max_rounds: The most rounds before giving up.
    basis: The document revisions to work from, as in :meth:`fan_out`.
        When a function returns new ones, everyone is asked again.
    hop: As in :meth:`fan_out`.
    max_depth: As in :meth:`fan_out`.

Returns:
    The last reply to every question that still stood. Check
    ``complete`` before using a total: it is false when the rounds
    stopped early, an agent that was asked is missing, or nobody was
    asked. It cannot know about an agent that a *questions* function
    never asked. With a :class:`~taco.SharedWork` it is also false
    while ``open_needs`` lists work without exactly one taker, but true
    without the agents in ``no_answer``. Peers
    that were never found are in ``missing_peers``.

Raises:
    JobLimitError: The first round does not fit the job's limits. A
        later one ends the rounds with ``out-of-budget`` instead.
    ValueError: *questions* returned two asks of the same task type
        for one agent.

### `discover_peers()`

```python
async def discover_peers(self) -> 'list[str]'
```

Look once for the peers not found yet, and return those still missing.

A served agent does this by itself. A script that only asks others
calls it before :meth:`find_peers`, which finds nobody otherwise.

### `fan_out()`

```python
async def fan_out(self, asks: 'Sequence[Ask]', *, need: 'int | None' = None, deadline: 'float | Deadline | None' = None, basis: 'Basis | None' = None, hop: 'Hop' = 'delegated', max_depth: 'int' = 5) -> 'FanOutResult'
```

Ask several agents at once and say exactly what came back.

Inside a handler, the requests become part of that handler's job: they
inherit its limits, and canceling the task cancels them too.

Args:
    asks: One :class:`~taco.Ask` per request, each with its own
        credentials in ``headers``. Never send your caller's token.
    need: Stop once this many usable answers are in and cancel the
        rest. By default, wait for all.
    deadline: Seconds from now. Agents that have not answered by then
        are canceled and listed as ``late``. A job's own deadline
        applies when it is earlier. Pass a :class:`~taco.Deadline` to
        be able to give them more time while they work.
    basis: The document revisions to work from, such as
        ``{"M-201": "4"}``. Pass a function to have answers checked
        against the revisions that are current when they arrive;
        outdated ones are listed as ``out-of-date``.
    hop: ``"delegated"`` when the agents work on your behalf, inside
        your limits. ``"subcontracted"`` when they are another company
        working in its own name: they get a reference, the deadline
        and the revisions, not your task ids or budget.
    max_depth: How many times the job may be passed on.

Returns:
    One reply per ask. Check ``complete`` before relying on it: it is
    false when someone who was asked is missing, or nobody was asked.
    Peers that were never found are in ``missing_peers`` instead.

Raises:
    JobLimitError: The job may not be passed on again, or the budgets
        in *asks* exceed this job's own.

### `find_peers()`

```python
def find_peers(self, task_type: 'str', *, trade: 'str | None' = None, csi_division: 'str | None' = None, project_type: 'str | None' = None) -> 'list[Peer]'
```

Every discovered peer that handles *task_type*, in the order of ``peers=``.

:meth:`send_to_peer` asks the first match. Use this to choose yourself
or to ask all of them with :meth:`fan_out`. Only the card's structured
fields are compared, never its name or description: that text is
written by the other company.

A peer that has not answered yet is not in the list, whatever it does.
Check :attr:`missing_peers` when everybody has to be asked. In a script
that does not serve the agent, call :meth:`discover_peers` first.

### `pending_approvals()`

```python
def pending_approvals(self) -> 'list[PendingApproval]'
```

Answers waiting for a person. See :func:`taco.request_approval`.

### `register_handler()`

```python
def register_handler(self, task_type: 'str', handler: 'TaskHandler', *, run_again: 'bool' = False) -> 'None'
```

Register an async handler for a TACO task type.

Delegates to :meth:`A2AServer.register_handler`.

### `register_streaming_handler()`

```python
def register_streaming_handler(self, task_type: 'str', handler: 'StreamingTaskHandler') -> 'None'
```

Register a streaming handler for a TACO task type.

Delegates to :meth:`A2AServer.register_streaming_handler`.

### `reject()`

```python
def reject(self, approval_id: 'str', *, person: 'str', reason: 'str' = '') -> 'None'
```

Turn a waiting answer down. See :meth:`A2AServer.reject`.

### `send_to_peer()`

```python
async def send_to_peer(self, task_type: 'str', input_data: 'dict[str, Any]', *, context_id: 'str | None' = None, reference_task_ids: 'list[str] | None' = None, return_immediately: 'bool' = False, headers: 'dict[str, str] | None' = None) -> 'Task'
```

Send a message to the first peer agent that handles *task_type*.

The request is not part of a job: it carries no limits, and canceling
your task does not cancel it. "First" is the order of ``peers=``; use :meth:`find_peers` and
:meth:`fan_out` to choose or to ask several. Looks up the peer by
skill ID/tag match, gets or creates a pooled
:class:`TacoClient`, and calls ``send_message()``. When
``return_immediately`` is ``True``, the peer returns the Task as
soon as it accepts the message rather than waiting for the
terminal state — useful for long-running estimates and
schedules where the caller plans to poll or watch via the
Monitor UI.

``reference_task_ids`` (A2A v1) links this outbound call to prior
tasks — natural fit for RFI → response or proposal → approval
construction workflows.

Returns:
    The resulting :class:`Task` with artifacts (or just the
    accepted task object when ``return_immediately`` is True).

Raises:
    ValueError: No peers configured or no peer has the skill.

### `stream_from_peer()`

```python
def stream_from_peer(self, task_type: 'str', input_data: 'dict[str, Any]', *, context_id: 'str | None' = None, reference_task_ids: 'list[str] | None' = None, headers: 'dict[str, str] | None' = None) -> 'AsyncIterator[dict[str, Any]]'
```

Stream a message from whichever peer agent handles *task_type*.

Same lookup logic as :meth:`send_to_peer` but returns an SSE
event iterator. ``reference_task_ids`` is forwarded onto the
outbound stream request.

Raises:
    ValueError: No peers configured or no peer has the skill.


## See also

- [Multi-Agent Coordination](/docs/getting-started/multi-agent)
- [SDK Guide](/docs/sdk)
- [Cookbook: GC → Estimator → Supplier chain](/docs/cookbook/gc-estimator-supplier-chain)

