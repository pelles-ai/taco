---
title: TACO for contractors
description: What TACO does for a contractor, what it does not do yet, and what to ask your software vendors. No code.
---

# TACO for contractors

This page is for people who run jobs, not for people who write code.

## What it is

A growing part of construction software can do a piece of work by itself when you ask: price a change, count the material, draft an RFI. People call that an **agent**.

Your agent and your subcontractor's agent come from different companies. Today they can't work together unless somebody builds a connection between those two products, and then builds the next one.

TACO is a free, public set of rules for how such agents talk to each other about construction work. It is not an app, and nobody buys it. It is closer to a standard form that everybody fills in the same way.

## What it changes on a job

A drawing changes and the rooftop unit gets bigger. Usually this starts a round of phone calls. The mechanical contractor prices the unit. Days later somebody notices that it needs more power, that the roof steel has to be checked, and that sprinkler heads are in the way of the wider duct.

When every company has an agent that follows TACO:

1. The general contractor's agent asks the mechanical contractor's agent for a price.
2. The answer says what else the change touches, so the electrical, structural and fire protection agents are asked next.
3. That goes on until no answer changes another one.
4. Each company's own people approve their own price before it goes out as firm.

You can [watch a recorded job](pathname:///) like this. The companies and prices in it are made up.

## What stays yours

- **Your numbers.** Others see the answer you send, not how you got to it.
- **Your suppliers.** The company that asked you doesn't see who you asked.
- **Your decision.** An agent can prepare a firm price, but another company's agent can't approve it for you. Your software has to give your people a place to do that.
- **Your tools.** Procore, Autodesk Construction Cloud, Bluebeam and your spreadsheets stay where they are.

## What it doesn't do yet

- No outside company is listed as using it yet. Pelles, which builds TACO, is the only one behind it. You would be one of the first.
- There is no public list of companies to connect to. You choose who your agent talks to.
- Working across several companies is experimental. Try it next to your normal process, not instead of it.
- An approval in TACO is a record of who approved what. It is not a legal signature, and TACO does not say whether it binds anybody.

## What you need

You need an agent, and somebody to connect it. It doesn't have to use AI: a spreadsheet with a small program in front of it can answer too. If you have a developer, send them the [homepage](pathname:///). The first step there is one sentence to paste into a coding tool.

If you don't, ask the companies that make your software.

## What to ask a software vendor

1. Can another company's software ask yours for work, such as a price for a change, without a custom integration?
2. Do you support A2A, the open protocol that agents use to talk to each other? Do you support TACO on top of it?
3. When your agent sends a price, who in my company approves it, and where do I see that?
4. What exactly does the other company see, and what stays with us?
5. If a drawing is revised or the change is dropped, how does your agent find out, and does it stop?

A vendor doesn't need to know TACO already. The [guide for existing platforms](/docs/getting-started/integrate-platform) shows how to add it in front of a product.

## Who to talk to

Pelles started TACO and maintains it. To talk to a person, [write to Pelles](https://www.pelles.ai/contact) and mention TACO. If you prefer to do it in public, [start a discussion](https://github.com/pelles-ai/taco/discussions). It helps to say which trade you are in and which hand-off between companies costs you the most time.
