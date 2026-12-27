---
title: "Persistence"
description: "Keep tasks, and the work on them, when an agent restarts: the store interfaces, and one of each that writes to a JSON file."
sidebar_position: 9
---

:::info Generated
This page is generated from the SDK source by [`website/scripts/gen-sdk-reference.py`](https://github.com/pelles-ai/taco/blob/main/website/scripts/gen-sdk-reference.py).
Edit the source docstrings (or this script) and re-run; do not edit
this MDX by hand.
:::

# Persistence

Keep tasks, and the work on them, when an agent restarts: the store interfaces, and one of each that writes to a JSON file.

## `TaskStore`

*Extends:* `ABC`

Agent Task Store interface.

Defines the methods for persisting and retrieving `Task` objects.

#### Constructor

```python
TaskStore()
```

#### Methods

### `delete()`

```python
async def delete(self, task_id: str, context: a2a.server.context.ServerCallContext) -> None
```

Deletes a task from the store by ID.

### `get()`

```python
async def get(self, task_id: str, context: a2a.server.context.ServerCallContext) -> a2a_pb2.Task | None
```

Retrieves a task from the store by ID.

### `list()`

```python
async def list(self, params: a2a_pb2.ListTasksRequest, context: a2a.server.context.ServerCallContext) -> a2a_pb2.ListTasksResponse
```

Retrieves a list of tasks from the store.

### `save()`

```python
async def save(self, task: a2a_pb2.Task, context: a2a.server.context.ServerCallContext) -> None
```

Saves or updates a task in the store.


## `JsonFileTaskStore`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/task_store.py#L71)

*Extends:* `TaskStore`

Persist A2A tasks to a JSON file.

Args:
    path: Filesystem path for the JSON file. Created on first
        write if it does not already exist.
    owner_resolver: Maps a request's call context to the task owner.
        Defaults to the a2a-sdk's ``resolve_user_scope`` (the
        authenticated user's name).

#### Constructor

```python
JsonFileTaskStore(path: 'str', owner_resolver: 'OwnerResolver' = <function resolve_user_scope>) -> 'None'
```

#### Methods

### `delete()`

```python
async def delete(self, task_id: 'str', context: 'ServerCallContext | None' = None) -> 'None'
```

Delete one of the owner's tasks (no-op if absent), then flush to disk.

### `get()`

```python
async def get(self, task_id: 'str', context: 'ServerCallContext | None' = None) -> 'Task | None'
```

Retrieve one of the owner's tasks by ID, or ``None`` if not found.

### `list()`

```python
async def list(self, params: 'ListTasksRequest | None' = None, context: 'ServerCallContext | None' = None) -> 'ListTasksResponse'
```

List the owner's tasks, applying the ``ListTasks`` filters and paging.

Mirrors the a2a-sdk ``InMemoryTaskStore``: filters by context id,
status and status timestamp, orders newest first, and pages with
``page_size`` / ``page_token``.

### `save()`

```python
async def save(self, task: 'Task | TaskCompat', context: 'ServerCallContext | None' = None) -> 'None'
```

Save or update a task for the request's owner, then flush to disk.

Accepts either the protobuf ``Task`` the v1 SDK passes through
the runtime, or a Pydantic ``Task`` for ergonomic use from
application code; the latter is converted internally.


## `WorkStore`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/work_store.py#L81)

*Extends:* `Protocol`

Where open work is kept. Write your own to use a database.

One running server uses it at a time: whatever :meth:`load` returns is
taken up by the server that called it.

#### Constructor

```python
WorkStore(*args, **kwargs)
```

#### Methods

### `delete()`

```python
async def delete(self, task_id: 'str') -> 'None'
```

Forget it. Not an error if it is not there.

### `load()`

```python
async def load(self) -> 'list[OpenWork]'
```

All open work, read once when the server starts.

### `save()`

```python
async def save(self, work: 'OpenWork') -> 'None'
```

Add this work, or replace what is kept for its ``task_id``.


## `JsonFileWorkStore`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/work_store.py#L101)

Keep open work in one JSON file, next to a :class:`~taco.JsonFileTaskStore`.

For one process. Two servers need two files.

#### Constructor

```python
JsonFileWorkStore(path: 'str') -> 'None'
```

#### Methods

### `delete()`

```python
async def delete(self, task_id: 'str') -> 'None'
```

*No docstring.*

### `load()`

```python
async def load(self) -> 'list[OpenWork]'
```

*No docstring.*

### `save()`

```python
async def save(self, work: 'OpenWork') -> 'None'
```

*No docstring.*


## `OpenWork`


[Source on GitHub](https://github.com/pelles-ai/taco/blob/main/sdk/taco/work_store.py#L56)

*Extends:* `A2ABaseModel`

What it takes to go on with one task after a restart.

#### Constructor

```python
OpenWork(*, taskId: str, taskType: str, request: dict[str, typing.Any], caller: str | None = None, scopes: list[str] | None = None, tenant: str = '', owner: str | None = None, artifacts: list[str] = <factory>, streaming: bool = False, asked: list[taco.work_store.AskedAgent] = <factory>, waiting: taco.work_store.WaitingAnswer | None = None, crashes: int = 0, paused: bool = False) -> None
```


## See also

- [Build a Custom Agent](/docs/getting-started/build-agent)
- [Survive a restart](/docs/jobs-across-companies#survive-a-restart)
- [SDK Guide](/docs/sdk)

