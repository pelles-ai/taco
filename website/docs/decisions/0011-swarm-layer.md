---
title: ADR-0011 — A control layer for jobs shared by several agents
description: Why TACO adds an A2A extension, x-swarm, for job limits, tree cancel, strict fan-out, human approval and sources, and what it leaves out.
sidebar_position: 11
---

# ADR-0011 — A control layer for jobs shared by several agents

**Status:** Proposed
**Date:** 2026-12-24

## Context

A2A hands one task to one agent. Construction work rarely stops there: a general contractor asks six trades about a drawing change, and two of them ask their suppliers. Each hop is another company.

We wrote a [benchmark](https://github.com/pelles-ai/taco/tree/main/benchmarks) for that situation and ran it on TACO as it was, using the pattern our own cookbook recommends (`registry.find()` and `asyncio.gather`). Two of eight checks passed. After a cancel, four agents finished their work anyway. One silent trade held up the whole answer. Two loops never ended. Firm prices nobody had approved looked the same as approved ones.

None of this is about how clever the agents are. It is about what the protocol lets them say to each other. A2A leaves it open: proposals for canceling child tasks ([#2119](https://github.com/a2aproject/A2A/issues/2119)) and for budgets ([#2121](https://github.com/a2aproject/A2A/issues/2121)) are under discussion, not in the specification.

## Decision

Add one optional A2A extension, `https://taco.construction/extensions/x-swarm/v1`, and SDK support for it. Its data travels in the `metadata` of requests, tasks and artifacts, under the URI as key. The [guide](../jobs-across-companies) describes the fields.

1. **A request says which job it belongs to and its limits**: depth, deadline, budget and document revisions. Limits only get tighter on the way down. While the work is running, the caller can move the deadline later, never earlier, and each agent passes that on. Without this, a trade that needed another hour had to be asked again, and its work started over.
2. **Two kinds of hop.** *Delegated* work is done on the caller's behalf, inside the caller's limits. *Subcontracted* work is done by another company in its own name: it gets a reference, the deadline and the revisions, and never the caller's task ids or budget.
3. **Cancel reaches the whole tree** and reports each branch as stopped, already finished, or could not be stopped. A branch that may have started counts as could not be stopped. By default the caller only learns whether everything stopped. The agent's owner can turn on a report with names; what the caller says about itself does not matter.
4. **Code joins the answers, not a model.** `fan_out` returns who answered and, by name, who is missing, late, out of date or not approved.
5. **Nothing binds without a person.** Every answer is information unless it says otherwise. A firm offer needs an approval that names a person and the hash of the exact content. The hash has [one written form](../jobs-across-companies#the-content-hash) that any language can repeat. Approval is a local call at the answering company; no A2A message can give it.
6. **Every answer says what it was based on**: the agent, the document revisions and a hash of the input.

## Alternatives considered

### Wait for A2A

The core may get cascading cancel and budgets. It is unlikely to get approvals or drawing revisions, which are the construction part. We use the field names from the open proposals where they exist, so that moving to a core feature later is a small change.

### Use an orchestration framework

LangGraph, CrewAI and similar tools coordinate agents that one team runs in one process. Here every company runs its own agent on its own framework. What they need to share is the wire format.

### A shared blackboard or a voting swarm

Both need a place all companies trust and can read. Contractors do not show each other their costs. Research on multi-agent systems also finds that free-form groups are often worse than one agent on work that has to happen in order, so this layer adds limits and checks and does not add more agents.

### Signed approvals

A signature would let a company prove later what another one approved. It needs key distribution between companies, which TACO does not have. An approval is therefore the other company's own statement, as good as the login it came through. The metadata has room for a signature later.

## Consequences

### Positive

- The same eight checks now pass, and they run with the tests.
- It is optional. Agents without it keep working: they ignore the metadata, and a caller sees `information`, no source, and no cancel report.
- Other A2A agents can use the extension without the SDK.

### Negative

- More to learn. An agent that calls no other agents needs none of it.
- Limits are honored, not enforced, across companies. An agent that ignores its budget can overspend. A caller can only stop waiting for it.
- Pending approvals and the list of child tasks are kept in memory. A restart loses them, unless the agent has a `work_store` ([ADR-0015](./survive-restarts)).
- The extension URI is permanent once agents declare it ([ADR-0009](./extension-uri-naming)).

### Scope

This stays inside [what TACO is](../scope): it defines what agents say to each other. [ADR-0012](./coordinate-in-code) adds an SDK method for asking in rounds, on top of this layer. It does not plan work, choose agents, run workflows or give an approval legal force.

## How we will judge it

The benchmark's [pass marks](https://github.com/pelles-ai/taco/blob/main/benchmarks/change_order/pass_marks.json) were committed before this layer was written. The fault checks are the first half, and they pass. The second half compares ways of working with real language models. So far there are only small practice runs, described in [ADR-0012](./coordinate-in-code). They show no better answers from typed messages.

This ADR should not be accepted before the second half has been run in full. Until then the layer ships as experimental: it is optional, the Python methods may change in a minor version, and what is already sent under the extension URI keeps its meaning.
