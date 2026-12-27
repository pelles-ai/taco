---
title: ADR-0016 — Find who does the work
description: How TACO finds a trade that nobody thought of asking, why a job with work nobody takes is never complete, and what this cannot find.
sidebar_position: 16
---

# ADR-0016 — Find who does the work

**Status:** Proposed
**Date:** 2026-12-27

## Context

[`coordinate`](./coordinate-in-code) asks whoever the caller's function names. That function usually holds a list: power goes to electrical, drains go to plumbing. If the list is wrong, a trade is never asked, its price is missing, and the result is still called complete. The guide warned about this, but a warning does not find the trade.

We [tested](https://github.com/pelles-ai/taco/tree/main/benchmarks/message_board) several ways to find it, with scripted agents and lists that were wrong on purpose. Rounds with a wrong list solved none of the cases and called every one complete. Asking everybody in every round found the trade each time, and so did a message board where trades pick their own work. Both made agents think almost twice as often as today.

What found the trade was the same in both: every need must have exactly one company that takes it.

## Decision

Add `SharedWork`. It takes the place of the function in `coordinate`.

1. **An answer says two things**: what its work needs from others (`needs`), and which of the needs it was sent it takes on (`needsIncluded`). An answer without `needs` does not count, because nobody would know that something is missing.
2. **The list comes first.** Each kind of work goes to the agent the list names. If it takes the work, nobody else is asked.
3. **Work that nobody takes goes to everyone.** That happens when the list has no name for it, names the company that needs it, or names one that does not take it. Whoever takes it is asked first when that need changes, in this job only.
4. **`complete` needs exactly one taker for each need.** Work that nobody takes, or that two companies take, is in `open_needs`. So is work that goes round in a circle, where each company takes it and needs the same from the next. TACO numbers the needs (`needId`), because two rooms can need the same drain, and counting would not notice that one company took both and another took one again.
5. **A need counts only while something leads to it**: an agent that needed something before it was sent any need. Otherwise two trades could keep each other's work in the total after the reason for it is gone. After a new drawing revision, the job starts again from the lead.
6. **Who was asked and did not answer is named** in `no_answer`, also when somebody else took the work. It does not make the job incomplete. Otherwise one agent that is down would block every job that asks everyone.
7. **Only the fields you name are passed on**, and never whose need it is. They have to be numbers or one line of up to 100 characters, at most 100 needs in one answer. One company's answer must not break the question to another.
8. **`allowed` keeps free text out.** A need is written by one company and read by the agents of others, which may be language models. With a list of allowed values, a text with instructions in it is refused before anybody else sees it. The list is optional, because a caller may not know every kind of work beforehand.

The names `needs` and `needsIncluded` can be changed. TACO still knows nothing about trades or units, and no message format changes.

## Alternatives considered

### A message board

Trades read a board and take their own work. In our test it found every forgotten trade too, but it was not the board that did it, and agents thought almost twice as often. It has one advantage: it reaches a company whose agent has no address of its own.

### Ask everyone, every time

Simple, and it also finds a trade that is affected although nobody needs anything from it. It costs the most. It is still possible: name everyone as `lead`.

### Choose by the trade on the agent card

Cards say "electrical", not "cores the slab". A card is a good way to fill the list, not a way to notice that it is wrong.

### Only report it

A caller's own function can check that every need was taken. Then a person has to find the right trade, although the agents could be asked.

## Consequences

### Positive

- A mistake in the list costs one more round, with a question to each of the other companies, instead of a wrong total.
- With a correct list it asked as often as before in our test.

### Negative

- The other agents have to fill in `needsIncluded`. One that does not is never seen as taking anything, so the job is not complete.
- An agent whose software drops fields it does not know loses `needId`, and fails.
- An agent has to recognize its own work. The test used scripted agents that always do. A language model may miss its work, or take somebody else's.
- A trade that is affected although nobody needs anything from it is still not found, unless it is asked from the start.
- When two companies could do the same work and the first one asked takes it, nobody hears about the second.
- If the agent on the list fails or is late, nobody else is asked. The job is not complete and names it.
- A need that nobody takes is shown to every agent in `peers`. When it changes later, those that did not take it are asked once more.
- A company that was asked with everyone else and is late may be affected, or may want the same work. The caller sees its name, not its answer.
- Two trades that need each other's work, when one of them also needs something of its own, still keep each other in the total after the reason is gone. This looks the same as a real case where power brings heat and heat needs power.
