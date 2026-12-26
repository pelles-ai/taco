---
title: ADR-0013 — How one trade says what it needs from another
description: A draft. Five fields, a short list of kinds with one unit each, and an answer that repeats what its price includes, so that a missing cost is noticed.
sidebar_position: 13
---

# ADR-0013 — How one trade says what it needs from another

**Status:** Draft. Nothing here is in the SDK or in a schema yet, and no trade contractor has reviewed the list of kinds.
**Date:** 2026-12-26

## Context

A larger rooftop unit needs power, stronger steel and moved sprinkler heads. Those needs are what makes a [shared job](../jobs-across-companies) go on, and TACO does not define them. The agents in our recorded job agreed on `needs` among themselves. Two companies that have never met cannot do that.

A common spelling is not enough. We ran the recorded job with the check from our own guide and one agent that behaves badly:

| What goes wrong | Result with today's guide | Right answer |
|---|---|---|
| Structural is sent a need it does not know, and skips it | **$217,500**, `complete: true` | $222,900 |
| Electrical never says what it needs | **$195,300**, `complete: true` | $222,900 |

Both totals are too low and look finished.

## Proposal

### 1. A need has five fields

```json
{ "trade": "electrical", "kind": "electrical-load", "amount": 70, "unit": "KVA", "location": "Roof, grid C4" }
```

`amount` is **what this change adds** compared with before the change, never the new total. It is negative when the work needs less. `trade` is one of the names that agent cards use. `location` may be left out. Ignore fields you do not know.

### 2. The kind says what is meant and fixes the unit

There is one unit per kind, so amounts from different companies can be added without converting. A wrong unit is an error.

| Kind | Unit | Means |
|---|---|---|
| `electrical-load` | KVA | Connected load to supply |
| `heat-gain` | MBH | Heat to remove from a room |
| `control-points` | EA | Control points to wire |
| `structural-load` | LB | Weight for the structure to carry |
| `floor-openings` | EA | Holes to make through a floor, one per floor |
| `drain-connections` | EA | Equipment that needs a drain |
| `sprinkler-heads` | EA | Heads to move or add |
| `rated-penetrations` | EA | Openings in a fire-rated wall or floor to seal |
| `ceiling-access` | SF | Ceiling to open and repair |
| `shaft-area` | SF | Floor area for a new rated shaft |

Load is in kVA and not in amps. Amps say nothing without a voltage, and amps at two voltages cannot be added.

Your own kinds start with `x-`. Use them only with companies that have agreed on them.

### 3. Saying nothing is not the same as needing nothing

An answer carries `needs` with everything that work needs from others. `[]` means "we checked, nothing". Without the field, nobody knows, and the job is not complete.

Both the question and the answer always hold the full list for this change. A new one replaces the one before it.

### 4. An answer repeats the needs its price includes

`needsIncluded` lists the needs from the question, unchanged. The caller compares the two lists: the order does not matter, but a need that was sent twice has to come back twice. If they differ, the price does not count. An agent that does not know a kind or cannot do the work fails the task and does not guess.

A need that costs nothing, because there is spare capacity, is included too, with a line item of 0.

### 5. The receiver adds up

Several trades can ask one trade for the same thing. Each request may fit its spare capacity while the total does not. So the receiver adds up all needs of one kind, the negative ones too, before it prices them. It keeps two of them apart only when it knows from `location` that they do not share the same capacity.

### 6. The contractor decides who does it

`trade` is who the asker expects. Who seals a fire-rated wall depends on the contract, so the contractor may send the need to somebody else. It passes on these five fields and nothing more: no price, no name, no other text.

### Where it goes

`needs` and `needsIncluded` become optional fields of `change-order-v1`, which [ADR-0006](./schema-versioning) allows. The question carries `needs` in the same form. The approval of a firm price covers both lists, because its hash covers the whole answer. The SDK gets the check and the sorting; [`coordinate`](./coordinate-in-code) stays free of construction rules.

## What we tried

- The recorded job, written this way, ends at the same $222,900 after the same five rounds. In the two cases from the table, the caller now names the trade and gives no total.
- Three AI coding agents each wrote one company's agent. They saw only sections 1 to 6 and that company's price sheet: no TACO code and not each other's work. All 17 checks we had prepared were right, and the three finished the recorded job together with our other three. They asked about the same few sentences, which are clearer now.

That shows the rules can be followed. It does not show that they are the right rules for a building site. All prices are made up, and one AI model wrote all three agents.

## Alternatives considered

- **Free text.** A model can read it, but code cannot add it up or notice what is missing. It also carries one company's text into another company's agent.
- **Let every answer choose its unit.** Then every receiver has to convert, and a mistake looks like a price.
- **Give each need an id and confirm the ids.** It is shorter, but an agent can return an id without having read the amount.
- **IFC or BCF.** IFC describes the building and has a placeholder for a requested opening. BCF carries issues between people. Neither says "this work needs 70 kVA from you" with a rule for adding up. A need could point to an IFC element later.
- **The `x-swarm` extension.** It carries limits and approvals. A need is part of the price, so it belongs where the approval hash covers it.

## Consequences

- A caller notices an agent that skips a need or never mentions its own.
- Agents that do not send the fields cannot take part in a complete job until they add them. The caller can still show their price and say what is unknown.
- `needsIncluded` is a statement, not proof. An agent can repeat a need and price it wrongly.
- Ten kinds do not cover a building. Each new one needs a meaning, a unit and an example.

## Not solved here

- **Two trades that want the same space**, and work that has to wait for other work.
- **Two changes at once.** Each change may fit the spare capacity while both together do not. The rules add up within one change. The company that owns the capacity has to keep track across changes.
- **A need that is not certain.** A hole needs a fire seal only if the wall is rated. An agent can say "none" or an amount, but not "maybe".
- **The same thing counted twice.** Mechanical and architectural may mean the same sprinkler heads. `location` is free text: it helps a person see it, but code cannot tell.
- **Everything else a trade must know to price it.** An electrician also needs the voltage and the phases.

## Questions for trade contractors

1. Would you price from these fields, and which one is missing for your trade?
2. Is each unit the one you use?
3. Which kinds do you ask other trades for most often that are not in the list?

## Try it

[`examples/needs`](https://github.com/pelles-ai/taco/tree/main/examples/needs) has the form, the kinds and the recorded job written this way: `python needs/run.py`, and with `--ignores` or `--old` for the two cases above.
