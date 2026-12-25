---
sidebar_position: 0
title: Why TACO?
description: One change on a construction job touches many companies. TACO is the open standard that lets their agents ask each other, so the whole price can turn up before anyone agrees to it.
---

# Why TACO?

TACO is the open standard that lets AI agents from different construction companies work on the same job.

## The problem

A rooftop unit gets bigger. The mechanical contractor prices it at $118,900. But the bigger unit needs more power, so there is work for the electrician. It weighs more, so the roof steel has to be checked. Its wider duct has six sprinkler heads in the way. In [our recorded job](pathname:///), the change ends up at $222,900.

Usually those extra costs turn up one phone call at a time, after somebody has agreed to the first price.

More and more of the companies on a job have software that can work out its own part. That software doesn't reach the next company. Each product has its own connections and its own words, so two agents can only work together after somebody builds a link between those two products.

## What TACO does about it

- **The same words.** A change order, a takeoff or an RFI has one name, and for six kinds of work also one form for the answer.
- **A way to find the right agent.** Each agent has a card that says its trade, its CSI divisions and the work it takes.
- **Rules for a job that several companies share.** The agents are asked in rounds until no answer changes another one. There is a deadline, a drawing revision everybody works from, and a cancel that is passed on to everyone. This part is experimental.
- **A person decides.** An agent built with the TACO SDK holds a firm price until somebody at that company approves it.

[See how it works](pathname:///how-it-works), or [read it without code](./for-contractors).

## Where TACO fits

| | What it does |
|---|---|
| [MCP](https://modelcontextprotocol.io) | Connects one agent to its own tools and data |
| [A2A](https://a2a-protocol.org) | Carries questions and answers between agents, in any industry |
| **TACO** | Adds what construction needs on top of A2A |

[A2A, MCP and TACO side by side](./protocol-stack) goes further.

## What you get over plain A2A

| | Plain A2A | With TACO |
|---|---|---|
| Finding an agent | By its address | By trade, CSI division, task type and platform, among the agents you know. There is no public directory yet |
| Naming the work | Free text | 18 [task types](./task-types), such as `change-order-analysis` and `takeoff` |
| The answer | Any content | [Schemas](/docs/schemas/) for six of them, such as `change-order-v1` |
| Access | Up to you | [Named scopes](./security), such as `taco:trade:mechanical` and `taco:project:PRJ-0042:write` |
| Several agents on one job | Left to each agent | [Shared jobs](./jobs-across-companies): rounds, limits, cancel and approvals (experimental) |

Every TACO agent is a valid A2A agent, so an agent that doesn't know TACO can still send it work.

## What it doesn't do for you

- Two companies still have to agree on what goes into a question. TACO defines the answer for six kinds of work, not yet the question.
- It doesn't check whether a price is right.
- It is before version 1.0, and no outside company is listed as using it yet.

[What TACO is and isn't](./scope) has the full list.

## Who it is for

- **You build agents.** Describe your agent once, and any system that knows TACO can find it and ask it for work.
- **You have a construction product.** Put a [small agent in front of it](./getting-started/integrate-platform), so other companies' agents can ask it for work.
- **You run jobs.** Read [TACO for contractors](./for-contractors). It has no code.

## Get started

- [Quick start](./getting-started/quick-start): run an agent on your machine
- [Build your first agent](./getting-started/build-agent)
- [Jobs across companies](./jobs-across-companies): ask several agents, with a person approving what binds
- [Core concepts](./core-concepts): cards, tasks, messages and artifacts
