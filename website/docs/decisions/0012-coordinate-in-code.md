---
title: ADR-0012 — Code, not a model, runs the rounds
description: Why TacoAgent.coordinate asks agents in rounds from a plain function, what the practice runs showed, and what it leaves to the caller.
sidebar_position: 12
---

# ADR-0012 — Code, not a model, runs the rounds

**Status:** Proposed
**Date:** 2026-12-24

## Context

One trade's answer often changes what another has to be asked. A larger unit needs more power, the new transformer heats a room, and that room needs a drain. Asking everybody once is not enough: with scripted agents that never make a mistake, one pass solved 0 of 30 [benchmark](https://github.com/pelles-ai/taco/tree/main/benchmarks) cases. Asking again until nothing changes solved all 30.

Somebody has to run those rounds. In a small practice run with a real model (three cases, one run each), a model that coordinated in plain text and code that coordinated with typed messages both solved 3 of 3. The model cost $0.72 per case and the code $0.45. A model that coordinated with typed messages cost at least $0.83. So the saving came from who coordinates, not from the message types. Three cases are too few for a firm number.

[`fan_out`](./swarm-layer) asks once. Everyone who needs rounds would write the same loop, and get the same details wrong: a price that stays in the total although its question changed, one silent agent that uses up all the time, a loop that never ends.

## Decision

Add `TacoAgent.coordinate(questions)` to the SDK.

1. **The caller says what to ask, in a plain function.** It gets the usable answers so far and returns every question that should stand now. TACO knows nothing about demands, zones or prices.
2. **Only changed questions are sent**, all at once. A question also changes when a drawing revision does.
3. **An answer counts only while its question stands.** If the question changed and was not asked again, the answer is listed as `out-of-date`. If the caller stops asking, the answer is dropped, and the other questions are worked out again without it.
4. **It says why it ended**: `settled`, `in-circles`, `out-of-rounds`, `out-of-time` or `out-of-budget`. `complete` is true only when it settled and nobody who was asked is missing. A deadline is what guarantees an end: rounds are limited, but one silent agent can hold a round open.
5. **Another company's answer can be checked first.** An answer that fails the caller's `check` counts as `failed`, and the others go on.
6. **Nothing new goes over the wire.** Every round is a `fan_out`, with its limits, cancel and checks. All rounds share one `jobRef`, so an agent can see that they belong together. It cannot tell from that alone which question replaces which.

## Alternatives considered

### Let a model coordinate

It needs no rules written down, and it solved the same practice cases. It cost about 60% more, and nobody can test beforehand what it will ask. It stays possible: write it on top of `fan_out`.

### Ask again as soon as each answer arrives

This can finish sooner when one agent is slow. It also asks on half the information, so agents price things that change a moment later. With people or paid models answering, a wasted question costs more than a short wait. `round_deadline` limits that wait.

### Build the change-order rules in

Then it would work without writing a function, for one job type and one set of contract rules. Those rules differ between projects.

### Use a workflow engine

It would add saving and restarting. It would also add a dependency for something that is one loop. `coordinate` keeps its state in memory.

## Consequences

### Positive

- The benchmark's `typed-rounds` setup now runs on this method. On 40 cases it asked exactly the same questions as the benchmark's own loop.
- The rules are ordinary code that can be tested without a network or a model.

### Negative

- Somebody has to write the rules. Where nobody can, a model is the better choice.
- A failed agent is not asked again while its question stays the same, and the function is not told who failed. Switching to another supplier halfway is therefore not possible; the caller sees the name at the end and can start again.
- A function that builds the same question in a different order each time causes extra requests.
- `complete` covers only what the function asked. If it silently skips a trade, nobody notices. [`SharedWork`](./find-who-does-the-work) closes most of that gap.
- If the process restarts, the rounds start over. With a `work_store`, agents that already answered are not asked again ([ADR-0015](./survive-restarts)).
