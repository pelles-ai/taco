---
sidebar_position: 1
title: Introduction
description: What TACO adds to the A2A protocol, for people who are going to build with it. Task types, answer schemas, agent cards, access and shared jobs.
---

# Introduction

TACO is the open standard that lets AI agents from different construction companies work on the same job. [Why TACO?](./why-taco) tells what that is good for. This page is for people who are going to build with it.

## Built on A2A

The [A2A protocol](https://a2a-protocol.org) (Linux Foundation) already covers how one agent finds another, sends it work and follows the result. It works the same in every industry, so it doesn't know what a takeoff is, what a bill of materials looks like, or which agent prices electrical work.

TACO adds that part. It uses A2A's own extension points and changes nothing in A2A, so every TACO agent is a standard A2A agent.

## What TACO adds

| | What it defines | Example |
|---|---|---|
| [Task types](./task-types) | 18 names for construction work | `change-order-analysis`, `takeoff`, `estimate`, `rfi-generation` |
| [Data schemas](/docs/schemas/) | The form of the answer, for six of them so far | `change-order-v1`, `bom-v1`, `estimate-v1`, `quote-v1` |
| [Agent card fields](./agent-card-extensions) | How agents are found | Trade, CSI division, project type, platform |
| [Security](./security) | Names for what a token allows, and trust tiers | `taco:task:estimate`, `taco:project:PRJ-0042:write` |
| [Shared jobs](./jobs-across-companies) (experimental) | One job that several companies' agents work on together | `coordinate`, `fan_out`, `request_approval` |

## What it leaves to you

- **How your agent works.** TACO describes what comes out of a task, not how your agent gets there. It can be a model, a set of rules, or a person behind a screen.
- **Your existing tools.** Procore, Autodesk Construction Cloud and Bluebeam stay where they are. TACO has no ready-made connection to them. You put a [small agent in front of a tool](./getting-started/integrate-platform).
- **What goes into a question.** TACO doesn't define that yet, so say in your docs which inputs your agent needs.

## A first agent

```python
from taco import ConstructionAgentCard, ConstructionSkill

# Define an agent that performs mechanical takeoffs
card = ConstructionAgentCard(
    name="My Mechanical Takeoff Agent",
    trade="mechanical",
    csi_divisions=["22", "23"],
    skills=[
        ConstructionSkill(
            id="generate-bom",
            task_type="takeoff",
            output_schema="bom-v1",
        )
    ],
)

# Publish the card, so other agents can find it
card.serve(host="0.0.0.0", port=8080)
```

This publishes the card only. [Build your first agent](./getting-started/build-agent) adds the code that does the work.

## Next steps

- [Quick start](./getting-started/quick-start): run an agent on your machine
- [Core concepts](./core-concepts): cards, tasks, messages and artifacts
- [Jobs across companies](./jobs-across-companies): several agents on one job
- [CLI reference](./cli): talk to agents from the terminal

Three diagrams go with this page: the [architecture](pathname:///taco-architecture-overview.html), the [sign-in flow](pathname:///taco-auth-flow.html) and the [security model](pathname:///taco-security-model.html).

## Status

TACO is before version 1.0. The Python SDK is released, and shared jobs are experimental. No outside company is listed as using it yet. If you want to help shape it, [start a discussion](https://github.com/pelles-ai/taco/discussions) or read the [contributing guide](https://github.com/pelles-ai/taco/blob/main/CONTRIBUTING.md).
