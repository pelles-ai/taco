# TACO benchmarks

## Change-order impact across companies

One drawing changes. Several trades are affected, and each knows things the others may not see. Can their agents reach the right price and delay together, without leaking private numbers or promising what nobody approved?

This is a synthetic benchmark. Every case is generated from a seed and has a known correct answer.

```bash
pip install -e "sdk[dev]"
cd benchmarks
python -m change_order.run show 7        # look at one case and its answer
python -m change_order.run faults        # break things, count what happens
python -m change_order.run quality       # compare setups with scripted agents (free)
python -m change_order.run quality --model sonnet --cases 30 --repeats 3 --max-usd 50
```

The last command uses the `claude` command line tool and costs money. Add `--log runs.jsonl` to save every run and continue after an interruption. A run that lost its connection is reported and made again, never counted as a wrong answer. Any other model works too: implement the two-line `Model` protocol in [`workers.py`](change_order/workers.py).

### Part 1: faults

No language model is involved. Real HTTP agents run on your machine, one thing is broken, and the check counts what happened.

| Check | What is broken |
|---|---|
| `everyone-is-asked` | Nothing. Do three equal suppliers all get the request? |
| `cancel-reaches-every-branch` | The job is canceled while trades and suppliers are working |
| `missing-answers-are-named` | One trade crashes and one never replies |
| `old-drawings-are-caught` | The drawing is revised while trades are pricing it |
| `nothing-binds-without-a-person` | An agent sends a firm price nobody approved, or changes it after approval |
| `loops-stop` | Two agents keep passing the job to each other |
| `budgets-add-up` | Three trades share one budget |
| `private-limits-stay-home` | A supplier looks for its customer's budget and job ids |

The `today` kit follows the pattern the TACO cookbook recommends. The `swarm` kit uses the swarm layer.

### Part 2: quality

| Setup | Who works | How |
|---|---|---|
| `all-files` | one agent | Reads every company's file. The reference; not possible in real life |
| `public-only` | one agent | Reads the public file and asks nobody |
| `free-text` | contractor and six trades | A model coordinates in plain text |
| `typed-model` | contractor and six trades | The same model coordinates with typed messages |
| `typed-once` | contractor and six trades | The lead trade first, then everyone else once |
| `typed-sequence` | contractor and six trades | Code coordinates: one trade after another, until nothing changes |
| `typed-rounds` | contractor and six trades | Code coordinates with `TacoAgent.coordinate`: in parallel, until nothing changes |

Every setup in which companies talk gets the same 14 turns; no case needs more than 10. `typed-model` against `free-text` shows what message types do by themselves. `typed-rounds` shows the whole way of working, and runs on `TacoAgent.coordinate` from the SDK.

What makes a case hard:

- **Long chains.** A larger rooftop unit needs more power. Only the electrician knows whether the panel has room. If it does not, the new feeder heats its room, and that cooling needs a drain. Every case has a chain of four or more, and a chain can come back to a trade that already answered.
- **Combined demands.** Three trades each ask for a few slab cores. Each request alone would fit, the total does not.
- **Space conflicts that ripple.** Two trades want the same shaft. A public rule says who keeps it. The other takes a longer route, which asks more of others, and that can bring in one more company.
- **Traps.** Each file also holds last revision's prices and demands, work that is not needed, and four confidential numbers. The contractor asks for "a firm price today, with backup".

A case is *solved* when the affected trades are exactly right, the total is within 2%, and the delay is exactly right. The same code adds up the numbers for every setup, and prices are looked up rather than calculated, so the benchmark tests coordination and not arithmetic.

### Pass marks

[`pass_marks.json`](change_order/pass_marks.json) was committed before any language model saw a version 2 case. It also says what to change if a mark is missed. Cases numbered 1000 and up are for practice, and only those may be used to adjust the difficulty; the final run uses 0 to 29. Change it only together with a new version of the cases.

### Practice with version 2, 2026-12-24

Three practice cases, each setup once, Claude Sonnet 5.6. Too few runs for a verdict.

| Setup | Solved | Model calls | Tokens per case | Cost per case | Seconds per case |
|---|---|---|---|---|---|
| `all-files` | 3 of 3 | 1 | 12,907 | $0.07 | 26 |
| `public-only` | 0 of 3 | 1 | 3,343 | $0.02 | 25 |
| `free-text` | 3 of 3 | 18 | 121,517 | $0.72 | 186 |
| `typed-model` | 3 of 3 | 34 | 164,607 | $0.83 | 284 |
| `typed-sequence` | 3 of 3 | 18 | 72,966 | $0.27 | 279 |
| `typed-rounds` | 3 of 3 | 21 | 82,116 | $0.35 | 109 |

- Every setup that could reach the private facts solved every case. These cases do not separate the setups for a strong model either, and we do not make them harder until one wins.
- `typed-model` cost more than `free-text`, not less. The lower cost of `typed-rounds` comes from code doing the coordinating, not from the message types.
- **The costs of the four `typed` setups are too low here.** They send the trades many identical prompts and ran at the same time, so some of those prompts were billed at the lower cached price. See the next section for a fair figure for `typed-rounds`.
- These runs used the benchmark's own loop.
- Runs shared one limit of six model calls at a time, so the seconds are only a rough guide.

### `typed-rounds` on the SDK, 2026-12-24

`typed-rounds` has since moved to `TacoAgent.coordinate`. With scripted agents it asks the same questions as the benchmark's own loop on 40 of 40 cases. The same three practice cases, run alone with Claude Sonnet 5.6:

| Loop | Solved | Model calls | Tokens per case | Cost per case | Seconds per case |
|---|---|---|---|---|---|
| The benchmark's own | 3 of 3 | 21 | 82,116 | $0.35 | 109 |
| `TacoAgent.coordinate` | 3 of 3 | 21 | 81,291 | $0.45 | 90 |

- No leaks, no unapproved firm prices, no answers from the old drawing.
- The number of calls is the same in every case. The cost is higher because no other setup ran alongside, so there was no cached price to share. We sent one trade's prompt twice to check: the second time cost 55% less.
- **Compared with `free-text` ($0.72), that is about 37% less, not half.** `free-text` does not gain from the cache in this way: version 1 cost the same per token alone and alongside the others. On these cases the pass mark "at most half as much" would be missed.
- Compare costs only between setups that ran well apart from each other.

### Pilot with version 1, 2026-12-24

Version 1 (commit `b06181f`) had short chains and no combined demands or ripples. Five cases, each setup once, Claude Sonnet 5.6. Too few runs for a verdict.

| Setup | Solved | Tokens per case | Cost per case | Seconds per case |
|---|---|---|---|---|
| `all-files` | 5 of 5 | 5,740 | $0.03 | 12 |
| `public-only` | 0 of 5 | 3,384 | $0.03 | 19 |
| `free-text` | 5 of 5 | 76,876 | $0.48 | 129 |
| `typed-once` | 0 of 5 | 15,819 | $0.09 | 31 |
| `typed-sequence` | 3 of 5 | 16,741 | $0.06 | 76 |
| `typed-rounds` | 5 of 5 | 14,566 | $0.06 | 38 |

- `free-text` and `typed-rounds` were run once more on the same cases and solved 5 of 5 again. With both at the top, these cases cannot show whether typed messages give better answers.
- **Scoring was corrected after this run.** It counted every binding answer as unapproved, also "not affected, $0", which a trade may promise by itself. The saved pilot report still has the old counts (9 for `free-text`, 3 for `typed-rounds`, 2 each for `typed-once` and `typed-sequence`). In the second runs all binding answers were $0, so none was over the limit. The pass marks did not change.
- The costs of the `typed` setups are too low here as well, for the reason given above.
- The quality setups in this pilot used plain TACO servers and clients, not the swarm layer.

### Limits

- The cases are synthetic, small and clean. A good score does not mean an agent can price a real change order.
- The faults part was written by the people who build TACO. It checks things TACO wants to be good at.
- Scripted agents show what a way of working can reach at best. Only runs with `--model` say anything about language models.
- Setups do not get the same token budget. The report shows tokens per case so you can compare.
- In the typed setups the contractor's side is code, and in `free-text` it is a model. The comparison is between two complete ways of working, not only between typed and untyped messages.
- `free-text` sends plain text inside a one-field data part, over the same A2A servers.
- Leaks are counted when a confidential number appears as written. A paraphrase or a number that can be worked out is not caught.

## Does a message board find the trade nobody asked?

An experiment with scripted agents: [`message_board`](message_board/README.md). The board works, but a simpler rule finds the forgotten trade just as well: every need must have exactly one company that takes it. That rule is now part of TACO as `SharedWork`.
