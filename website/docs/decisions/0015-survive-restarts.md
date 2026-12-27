---
title: ADR-0015 — Open work survives a restart
description: What TACO keeps when an agent restarts in the middle of a job, why a handler starts over instead of going on halfway, and what it does not cover.
sidebar_position: 15
---

# ADR-0015 — Open work survives a restart

**Status:** Proposed
**Date:** 2026-12-27

## Context

A job across companies can take hours, because people approve prices. An agent restarts more often than that, with every update.

Until now a restart lost all open work, even with a task store that writes to disk. We stopped and started real agents to see what their callers get:

| When it stopped | Afterwards |
|---|---|
| A handler was working | The task said `working` for good. Nobody was working on it |
| An answer waited for a person | The task said it still waits. The approval was gone, so nobody could give it |
| The caller had a question to answer | Fine. The answer started the handler, as always |

A task store remembers what a task looks like. It cannot say how to go on.

## Decision

Add an optional `work_store` next to the task store. It holds what is needed to go on with each open task: the request, who sent it, which agents were asked, and the answer that waits for a person. It is written when work starts and deleted when the result is saved. When the server starts, one of three things happens to each open task.

1. **An answer that waits for a person keeps waiting**, under the same approval id, if the handler said that nothing comes after it: `request_approval(..., final=True)`. Once approved, it goes out as it was shown. The handler does not run again.
2. **A handler starts over if its developer said that does no harm**: `register_handler(..., run_again=True)`. When it asks another agent the same question on the same drawings, it gets the answer that agent already gave, or is still working on.
3. **Everything else fails, with the reason.** The caller learns that the agent restarted and does not know how far it got. The agents it had asked are told to stop.

Both switches are off by default. A wrong guess would order something twice, or send a price and skip what was meant to happen after it.

When a server is stopped in an orderly way, it first waits up to 6 seconds for results to be saved and for requests on their way to be confirmed.

Nothing new goes over the wire. `fan_out` and `coordinate` wait up to 30 seconds for an agent that is away before they call it lost. One that refuses, for example because a login has expired, is not waited for.

## Alternatives considered

### Go on where the handler stopped

A handler is ordinary Python. To continue in the middle, every step would have to be recorded and played back, and handlers would have to follow strict rules. Workflow engines do that well. A handler can start one.

### Run every handler again

Simple, and wrong for a handler that books a delivery.

### Keep it in the task store

One file fewer. But callers can read a task, and this holds names of other agents and answers nobody approved yet. The task store is also A2A's interface: a database store that people already use could not hold it.

## Consequences

### Positive

- A caller no longer waits for work that nobody does.
- Other companies are not asked twice because of our update, and an answer that waits for a person does not have to be made again.

### Negative

- Two new switches to understand, and a second file or table.
- A handler with a language model may ask something else the second time. The new request is sent, and the old one is canceled once the handler asks for the final approval or ends.
- If the process is killed between sending a request and writing down that it was accepted, that agent is asked twice. If it is killed after a handler did its work and before the result was saved, the caller is told to ask again although the work was done. If it is killed right after a person approved, they are asked again.
- Work that is repeated is paid for twice. A budget limits one run.
- A task store of your own has to find a task by its caller's name and tenant, or have an `owner_resolver`. Other claims in a token are not kept.
- `JsonFileWorkStore` is for one process. More need their own `WorkStore`, one for each server.
