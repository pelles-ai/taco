# Does a message board find the trade nobody asked?

An experiment, 2026-12-27. The board is not part of TACO. The rule that did best, `list-first`, became [`SharedWork`](https://taco-protocol.com/docs/jobs-across-companies#find-who-does-the-work) in the SDK, and that setup now runs it.

A contractor's agent asks the trades it thinks are affected. If its list of who does what is wrong, an affected trade is never asked. This test compares ways to avoid that, on the change orders of [`change_order`](../change_order).

```bash
cd benchmarks
python -m message_board.run --cases 3    # a quick look, free
python -m message_board.run              # all 30 cases, about 7 minutes
```

| Setup | Who is asked |
|---|---|
| `rounds` | The trades on the contractor's list, as today |
| `everyone` | Every trade, about every need, in every round |
| `board` | Nobody. Each trade reads the [board](board.py) and takes its own work |
| `no-waiting` | Every trade, as soon as something changes, without rounds |
| `list-first` | The trades on the list, and everyone about work nobody takes |

In all of them, a need says what is needed ("60 A of power") and not whose work it is.

## Result

Cases 500 to 529. Solved means that every price and every delay is exactly right.

| Setup | Correct list | One trade forgotten | One kind of work sent to the wrong trade | How often agents think, correct list | Seconds with one slow agent |
|---|---|---|---|---|---|
| `rounds` | 30 of 30 | **0 of 115** | **0 of 115** | 20 | 5.0 |
| `everyone` | 30 of 30 | 115 of 115 | 115 of 115 | 36 | 7.4 |
| `board` | 30 of 30 | 115 of 115 | 115 of 115 | 37 | 4.1 |
| `no-waiting` | 30 of 30 | 115 of 115 | 115 of 115 | 39 | 4.1 |
| `list-first` | 30 of 30 | 115 of 115 | 115 of 115 | 20 | 5.0 |

- **The board works.** It met all seven [pass marks](pass_marks.json), which were written before it was built.
- **But the board is not what finds the trade.** Asking everyone finds it just as often. What helps is the rule that every need has exactly one company that takes it.
- **The board is not what makes it faster either.** `no-waiting` has no board and is as fast. The time is lost by waiting for the slowest agent in every round.
- **`list-first` is the cheapest way to find the trade.** With a correct list it asks exactly as often as today. The first version was a loop in this benchmark, and it missed one of 226 runs on cases 100 to 129, and said so: the list sent plumbing's own need back to plumbing. The version in TACO has not missed one.
- **Today's rounds were wrong in every run with a wrong list, and `coordinate` called each of them complete.** With a plain function, `complete` tells nothing about agents that were never asked. A check of your own that every need was taken would have noticed these runs.
- **Only the board reaches a company whose agent has no address of its own**, because that agent calls the board. This follows from the design, so it did not count for the pass marks.
- The board needs more than twice as many requests as `no-waiting` (90 against 45).

## Limits

- **No language model took part.** The scripted trades always recognize their own work. A model may miss it, or take work that belongs to somebody else.
- **`list-first` cannot find a trade that is affected although no other trade needs anything from it.** That trade never sees the change. With `board` and `everyone` it does. These cases have no such trade.
- Every kind of work belongs to exactly one trade here. On a real job, two companies may both say "that is mine".
- `no-waiting` and `list-first` were added after the pass marks were written, `list-first` after the first full run. No mark is about them. All runs are in the [results](../results/2026-12-27-message-board.json).
- Every invited company sees every need on the board, without the name of the company that needs it. On a small job, others can guess who that is.
- The first full run counted 70 private facts on the board. All 70 were prices that appeared by chance inside random post numbers. Post numbers now have letters only, and later runs count none.
- The seconds only compare setups. Thinking takes 0.1 seconds here, and 1 second for the slow agent.
