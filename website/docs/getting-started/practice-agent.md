---
sidebar_position: 3
title: Practice with a Difficult Supplier
description: Run a practice supplier on your machine. It quotes made-up prices, and is late, asks questions or answers wrongly when you ask it to. No key needed.
---

# Practice with a difficult supplier

Other companies' agents won't always answer quickly, completely or at all. The **practice supplier** is an agent you run on your own machine, so you can see how your agent copes before a real company is on the other end.

You send it a materials list and it answers with a quote. The prices are made up. It needs no key and has no AI model behind it.

## Start it

You need Python 3.10 or newer and Git.

```bash
git clone https://github.com/pelles-ai/taco.git
cd taco/examples
pip install "taco-agent[all]"
python -m practice_agent.agent
```

It runs at `http://127.0.0.1:8090` until you press Ctrl+C.

## Ask for a quote

In a second terminal:

```bash
curl -s http://127.0.0.1:8090/example-bom.json > bom.json
taco send http://127.0.0.1:8090 material-procurement bom.json
```

You get a finished task with a [`quote-v1`](/docs/schemas/) in it.

It is an ordinary A2A agent and answers both A2A versions, so you can also call it without TACO's package. Its Agent Card is at `/.well-known/agent-card.json`.

## Make it difficult

Add `"practice"` to the materials list, with one of these words:

| `"practice"` | What the supplier does | What your agent should do |
|---|---|---|
| `"slow"` | Answers after 20 seconds | Wait, set a deadline or cancel |
| `"question"` | Asks when you need the material | Answer with `neededOnSite`, in the same task |
| `"approval"` | Waits 8 seconds for a pretend person, who says yes | Ask again later, and not count on the price until then |
| `"rejected"` | The same, and the person says no | Go to another supplier |
| `"fails"` | Fails, with a reason | Show the reason to somebody |
| `"incomplete"` | Leaves out the last line of your list | Notice that a line has no price |
| `"invalid"` | Says it is done, but the answer doesn't follow `quote-v1` | Refuse the answer |

The last two are the ones to try first. The task ends as `completed` in both, so an agent that only looks at the state will accept them.

## A buyer that copes

This one handles all seven. Save it as `buyer.py` and run `python buyer.py incomplete`, or any other word from the table.

```python
import asyncio
import json
import sys
import urllib.request

from pydantic import ValidationError
from taco import TacoClient, extract_structured_data
from taco.schemas import QuoteV1

SUPPLIER = "http://127.0.0.1:8090"


async def buy(bom):
    async with TacoClient(agent_url=SUPPLIER, timeout=60) as supplier:
        task = await supplier.send_message("material-procurement", bom)

        if task.status.state.value == "input-required":
            print("They ask:", task.status.message.parts[0].root.text)
            answer = {"neededOnSite": "2027-03-01"}
            task = await supplier.send_message("material-procurement", answer, task_id=task.id)

        while task.status.state.value in ("auth-required", "working"):
            print("Waiting for them:", task.status.state.value)
            await asyncio.sleep(3)
            task = await supplier.get_task(task.id)

    if task.status.state.value != "completed":
        return f"No quote: {task.status.message.parts[0].root.text}"

    try:
        quote = QuoteV1.model_validate(extract_structured_data(task.artifacts[0].parts[0]))
    except ValidationError as problem:
        return f"Not a usable quote: {problem.error_count()} problems"

    missing = {line["id"] for line in bom["lineItems"]} - {
        line.bom_item_id for line in quote.line_items
    }
    if missing:
        return f"Incomplete: no price for line {', '.join(sorted(missing))}"
    return f"Quote for ${quote.summary.total:,.2f}"


bom = json.load(urllib.request.urlopen(f"{SUPPLIER}/example-bom.json"))
if len(sys.argv) > 1:
    bom["practice"] = sys.argv[1]
print(asyncio.run(buy(bom)))
```

## Limits

The practice supplier is also an example of an agent that is careful with strangers, so it has limits:

- Up to 90 requests a minute and 10 at the same time from one address.
- Up to 50 lines and 32 KB in a materials list.
- It forgets a task after 15 minutes, and doesn't call webhooks or list tasks.

They are in [`guard.py`](https://github.com/pelles-ai/taco/blob/main/examples/practice_agent/guard.py), which is a place to start if you put your own agent on the internet. [Security](/docs/security) covers the rest.

## Next steps

- [Common pitfalls](/docs/pitfalls): what usually goes wrong in a first agent
- [Jobs across companies](/docs/jobs-across-companies): asking several companies at once, with deadlines and approvals
- [Conformance check](/conformance): test your own agent's card
