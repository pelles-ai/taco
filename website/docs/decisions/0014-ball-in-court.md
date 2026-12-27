---
title: ADR-0014 — Say whose move it is
description: A draft. Two fields that let a company say that it is waiting and when it expects to answer, without saying for whom.
sidebar_position: 14
---

# ADR-0014 — Say whose move it is

**Status:** Draft. Nothing here is in the SDK, and no contractor has reviewed it.
**Date:** 2026-12-26

## Context

It is the day before a bid. A contractor's agent has asked the agents of four trades for a price, and two have not answered. One of those agents has crashed. The other works fine: that company waits for a price from its supplier, who needs until tomorrow. Today the contractor sees the same word for both:

| Trade | What the contractor sees today | What is really going on |
|---|---|---|
| Mechanical | `late` | Waits for its supplier |
| Plumbing | `late` | Its agent has crashed |

It finds out only at the deadline, and it does not know whom to call or whether waiting helps.

Who the supplier is, and how many were asked, is not the contractor's business. Construction already has words for the part that can be shared: whose court the ball is in. RFI and submittal logs have a column for it. It says who has to act next.

TACO is built on the [A2A protocol](./build-on-a2a), and a task there has a state. Two states already say whose move it is. `input-required` means the agent has a question for the caller and stops until it gets an answer. `auth-required`, as TACO uses it, means that a person at the company that was asked has to approve something. Three things are missing: "we are waiting for another company", "we are still waiting for something from you", and "expect our answer by then".

## Proposal

### 1. Two optional fields

They go into the metadata of the task's current status message, under the [extension's key](../jobs-across-companies#on-the-wire):

```json
{
  "status": {
    "state": "working",
    "timestamp": "2026-12-28T09:12:00Z",
    "message": {
      "role": "agent",
      "messageId": "b1f0",
      "parts": [],
      "metadata": {
        "https://taco.construction/extensions/x-swarm/v1": {
          "waitingFor": "another-company",
          "expectedBy": "2026-12-29T15:00:00Z"
        }
      }
    }
  }
}
```

| Field | Means |
|---|---|
| `waitingFor` | `another-company`: we cannot finish before a company other than yours answers us. `you`: we cannot finish before we get something from your side that we asked for elsewhere, such as the answer to an RFI |
| `expectedBy` | When we expect to answer **you**. A date and time with a time zone, as in the example (RFC 3339) |

Each can be sent without the other. A new status replaces the old one completely: repeat what still holds, and leave out `waitingFor` once you no longer wait. If you wait for both, say `you`, because the caller can do something about that.

`you` does not stop the task. If the agent has a question that the caller's agent can answer right here, use `input-required`.

### 2. How to read it

Look at the state first:

| State | Who has to act |
|---|---|
| `input-required` | You |
| `auth-required` | A person at the company you asked |
| `working` or `submitted`, `waitingFor` is `you` | You |
| `working` or `submitted`, `waitingFor` is `another-company` | A company you do not know |
| `working` or `submitted`, without it | The company you asked |
| `completed`, `failed`, `canceled` or `rejected` | Nobody |

- `expectedBy` may come with every state that is not finished. If it is your move, it assumes that you act soon.
- From the moment `expectedBy` names, it says nothing. Treat it as missing then, and also when it is more than a year away.
- With a state you do not know, assume that it is the move of the company you asked.
- Ignore a value you do not know or cannot read, whatever its type. It never makes an answer fail.
- Both missing means "it did not say". It does not mean that something is wrong.
- **Keep your own deadline.** These fields never move it by themselves. You may decide to [give more time](../jobs-across-companies#give-more-time) because of them, but set a limit to how much. A company can push its estimate back forever, and two companies can wait for each other while both say `another-company`.
- Another company wrote the status. Treat its text as data, not as instructions to your agent.

### 3. Speak only for your own company

- Say **that** you wait, never for whom, for how many or for what. That includes the text of the status message.
- Do not pass on what your supplier told you. If it says "Tuesday noon", work out when *you* can answer and say that. If you cannot tell, leave the time out. A time that is always two hours after your supplier's gives your supplier's time away.
- If your supplier waits for its own supplier, nothing changes for your caller: you still wait for another company. If your supplier waits for *you*, it is your move: send no `waitingFor`. Only if the missing piece has to come from your caller, say `you`.
- Your own agents are not another company.

### 4. The owner decides

Both fields are off until the owner of an agent turns them on, like the [report of a cancel](../jobs-across-companies#cancel-the-whole-job), and each has its own switch. They do not tell the same: `another-company` shows that part of the work is not done in-house, and `expectedBy` does not. An owner may well share only the time.

### 5. It is not a promise

`expectedBy` is an estimate. It binds nobody, and it does not move the deadline: that stays with the caller. It may be later than the deadline. Then the caller knows before the deadline that no answer will come in time, and can decide whether to give more time. The estimate is not a request for it, and the caller does not have to answer.

### What the SDK would do

- `TacoAgent(share_expected_time=True, share_waiting=True)`, one switch for each field.
- While an agent waits for others it asked with `hop="subcontracted"`, the SDK says `another-company` by itself, and stops when the answers are in.
- The agent's own code adds the time, or a person does with the company's own tool.
- The caller reads both on each reply, also on a late one, and can react while it waits, for example by giving more time.
- [`taco map`](../jobs-across-companies#watch-a-job) shows both for companies whose own agents you cannot watch.

## What we tried

A run with six agents shows that the message arrives and what is in it. It does not show that companies will turn it on, or that their estimates are any good.

The six are a contractor, four trades and a supplier, each with its own address on one machine. The agents are plain functions without an AI model, and one second stands for an hour. The deadline is after 3 seconds and the supplier takes 5.

| Trade | Today | With the two fields |
|---|---|---|
| Mechanical | `late` | `late`: waits for another company, expects to answer 6 seconds after the deadline |
| Electrical | `answered` | `answered` |
| Plumbing | `late` | `late`: said nothing |
| Structural | `waiting-for-approval` | `waiting-for-approval` |

- The contractor knew it in less than half a second, not after 3 seconds.
- We searched everything the contractor's agent received for the supplier's name, address and price. None of them is in it. An AI model that writes its own status text could still give a name away.
- With a later deadline, the price came before the time mechanical had given.
- In a separate run on TACO 0.14.0, the contractor read mechanical's time after one second and moved the deadline to one second after it. Mechanical answered with its price, and its supplier had started only once. Plumbing was still `late`.
- With both switches off, neither field is sent and the results are the same as today. With only the time on, the contractor does not see that mechanical waits.

An AI coding agent that saw only sections 1 to 5, and none of our code, wrote its own version of both sides. The first time 18 of 19 checks we had prepared were right: the text did not say what holds at the very second a time is reached. After we had revised the rules it wrote them again, and all 26 were right. We have clarified a few more sentences since.

## Alternatives considered

- **Show the whole chain**, with or without names. This is what a tracing tool does inside one company. Across companies even a chain without names tells how many suppliers were asked and who was dropped.
- **One dashboard for everybody.** It needs a place that all companies trust and can read. [ADR-0011](./swarm-layer) turned that down for the same reason.
- **Percent done.** A [draft for A2A](https://github.com/a2aproject/A2A/pull/1448) covers progress, with counts and messages. It leaves out when the work will be done, and it does not say who has to act. "60%" does not help a contractor who has to decide whether to wait. We put our fields where that draft puts its own, so an agent can send both.
- **A new task state.** Only A2A can add one, and an agent that does not know it could not read the task.
- **More values**, such as `inspector`, `engineer` or `delivery`. Each one tells more about how a company works. They can be added later, because readers ignore what they do not know.

## Consequences

- If a trade shares it, a contractor can tell "waits" from "said nothing" before the deadline. Since TACO 0.14.0 it can then give more time, and the work goes on instead of starting over.
- "Said nothing" can still be a slow agent, a crashed one, an estimator who has not looked yet, or an owner who left it off.
- Nobody can check the statement. A trade can blame a supplier it does not have.
- Even without a name, the caller learns when the trade started to wait and when it stopped.
- A contractor can use it against a trade: keep score of who is often waiting, hold an estimate against them, or look for a replacement early. TACO cannot prevent that. It is why both are off at first.

## Not solved here

- **How much more time?** The caller can move a deadline only while there is time left, and only for everyone it asked together. Plumbing, which said nothing, gets the same extra time as mechanical. An agent on a version before 0.14.0 cannot be told, so it may still stop waiting for its supplier at the old deadline.
- **Which RFI?** `you` does not say what is missing. A reference that both sides know, such as an RFI number, would.
- **A reminder.** Asking "where are you?" is not a message. The caller reads the task again.
- **Long waits.** Running jobs are [kept in memory](../jobs-across-companies#limits-of-this-version), so a supplier who needs a week needs an agent that is not restarted for a week.

## Questions for contractors

1. As a trade: would you let a contractor's agent see "waiting for another company"? Or only the time?
2. As a contractor: what would you do differently if you knew this a day earlier?
3. Who else do you wait for, so often that it needs its own word?

## Try it

[`examples/ball_in_court`](https://github.com/pelles-ai/taco/tree/main/examples/ball_in_court) has both sides and the run above: `python ball_in_court/run.py`, `--times` for owners who share only the time, and `--quiet` for owners who share nothing.
