---
title: "Server"
description: "Run a TACO-compatible A2A server. Register typed handlers per task type, fail tasks with caller-facing messages, optionally serve the live Monitor UI, and persist tasks."
sidebar_position: 2
---

:::info Generated
This page is generated from the SDK source by [`website/scripts/gen-sdk-reference.py`](https://github.com/pelles-ai/taco/blob/main/website/scripts/gen-sdk-reference.py).
Edit the source docstrings (or this script) and re-run; do not edit
this MDX by hand.
:::

# Server

Run a TACO-compatible A2A server. Register typed handlers per task type, fail tasks with caller-facing messages, optionally serve the live Monitor UI, and persist tasks.

## `A2AServer`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/server.py#L1418)

Reusable FastAPI application implementing the A2A protocol.

Wraps the official A2A SDK v1 server primitives (``LegacyRequestHandler``
plus ``create_jsonrpc_routes``) while exposing the v0.3 JSON-RPC wire
format unchanged.

#### Constructor

```python
A2AServer(agent_card: 'AgentCard | ConstructionAgentCard', *, task_store: 'TaskStore | None' = None, work_store: 'WorkStore | None' = None, push_config_store: 'PushNotificationConfigStore | None' = None, cors_origins: 'list[str] | None' = None, enable_admin: 'bool' = False, admin_auth_token: 'str | None' = None, enable_monitor: 'bool' = False, monitor_auth_token: 'str | None' = None, token_verifier: 'TokenVerifier | None' = None, require_task_scope: 'bool' = True, require_project_scope: 'bool | None' = None, allow_private_push_urls: 'bool' = False, share_cancel_report: 'bool' = False, check_input_types: 'bool' = True) -> 'None'
```

#### Methods

### `approve()`

```python
def approve(self, approval_id: 'str', *, person: 'str') -> 'Approval'
```

Let a waiting answer go out as binding.

Call this from your own tool, after *you* have checked who the person
is. ``approval_id`` is that of the :class:`~taco.PendingApproval` they
were shown. Every request has a new one, so an old decision never
applies to a later request.

Raises:
    KeyError: That request is not waiting (any more), or somebody
        else decided it first.
    ValueError: No name.

### `pause()`

```python
async def pause(self) -> 'None'
```

Stop the running handlers and leave their tasks open for :meth:`resume`.

The app does this when it shuts down. Without a ``work_store`` it
does nothing.

### `pending_approvals()`

```python
def pending_approvals(self) -> 'list[PendingApproval]'
```

Answers waiting for a person at this company.

### `register_handler()`

```python
def register_handler(self, task_type: 'str', handler: 'TaskHandler', *, run_again: 'bool' = False) -> 'None'
```

Register an async handler for a TACO task type.

Handler signature: async def handler(task: Task, input_data: dict) -> Artifact

``run_again`` says that running it twice for one request does no harm.
With a ``work_store``, a task it was working on when the server
stopped then starts over instead of failing. See :meth:`resume`.

### `register_streaming_handler()`

```python
def register_streaming_handler(self, task_type: 'str', handler: 'StreamingTaskHandler') -> 'None'
```

Register an async streaming handler for a TACO task type.

Handler signature: async def handler(task: Task, input_data: dict) -> AsyncIterator[Part]

Marks the agent card as streaming-capable. ``message/stream`` requests
for ``task_type`` use this handler even when a regular handler is also
registered; ``message/send`` requests prefer the regular handler.

### `reject()`

```python
def reject(self, approval_id: 'str', *, person: 'str', reason: 'str' = '') -> 'None'
```

Say no. The task fails and the caller sees that it was rejected.

``person`` and ``reason`` go to this server's log, not to the caller.

### `resume()`

```python
async def resume(self) -> 'None'
```

Go on with the work that was open when the server last stopped.

Needs a ``work_store``. The app does this when it starts. Call it
yourself, after registering the handlers, if you mount the app inside
another one, which does not start it.

- An answer that waits for a person (``request_approval(...,
  final=True)``) keeps waiting under the same approval id.
- A handler registered with ``run_again=True`` starts over with the
  same request. When it asks other agents the same questions again,
  it gets the answers they already gave or are still working on.
- Any other task fails, and its caller is told that the agent
  restarted. The agents it had asked are told to stop.

:func:`taco.current_auth` then has the caller's name and scopes, but
not the other claims of the token: those are not kept.


## `TacoTaskError`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/errors.py#L8)

Fail the current task with a message the caller is allowed to see.

Raise it from a task handler for expected, caller-facing problems::

    if not input_data.get("lineItems"):
        raise TacoTaskError("bom-v1 input has no lineItems")

The task ends ``failed`` with ``str(exc)`` as its status message. Any
other exception also fails the task, but the caller only gets a generic
message with an error id; the details go to the server log under that
id. That keeps connection strings, file paths and stack details out of
responses to other companies' agents.

#### Constructor

```python
TacoTaskError(*args)
```


## `InputRequired`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/errors.py#L24)

Ask the caller a question instead of finishing the task.

Raise it from a task handler when something is missing that only the
caller knows::

    known = all_input(task)  # this message and the ones before it
    if "voltage" not in known:
        raise InputRequired("Is the new unit 208 V or 480 V?")

The task waits in A2A's ``input-required`` state with the question as its
status message. ``data`` is sent along as a data part, for callers that
are software. The caller answers with another message to the same task
(``TacoClient.send_message(..., task_id=task.id)``), and the handler runs
again. ``input_data`` is then only the answer; :func:`taco.all_input` has
everything the caller sent.

The question goes to the other company, so keep internal details out.

#### Constructor

```python
InputRequired(question: 'str', *, data: 'dict[str, Any] | None' = None) -> 'None'
```


## `enable_monitor()`

[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/monitor/__init__.py#L65)

```python
enable_monitor(*, server: 'A2AServer | None' = None, client: 'TacoClient | None' = None, registry: 'AgentRegistry | None' = None, agent_name: 'str | None' = None, max_events: 'int' = 2000, auth_token: 'str | None' = None) -> 'None'
```

Enable the Agent Monitor for the given server/client/registry.

Instruments the provided objects so their A2A traffic appears in the
monitor UI, and mounts the monitor routes onto the server's app at
``/monitor``.

The monitor shows every request and response payload. Set
``auth_token`` before exposing the agent's port beyond your machine;
the UI is then opened as ``/monitor/#token=<token>``.

With a ``server``, events go to that server's own bus
(``server.monitor_event_bus``), and a ``client`` or ``registry`` passed
alongside reports into it too. Without one they use the process-wide bus
from :func:`get_event_bus`.

## See also

- [Build a Custom Agent](/docs/getting-started/build-agent)
- [SDK Guide](/docs/sdk)
- [Cookbook: RFI round-trip](/docs/cookbook/rfi-round-trip)

