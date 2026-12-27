# Practice supplier

A TACO agent to try your own agent against. It quotes made-up
prices and, when asked, is late, asks a question, waits for a pretend person or
answers wrongly. The guide is
[Practice with a difficult supplier](../../website/docs/getting-started/practice-agent.md).

## Run it

From `examples/`:

```bash
pip install "taco-agent[all]"
python -m practice_agent.agent    # http://127.0.0.1:8090
```

Or as a container:

```bash
docker build -t practice-agent practice_agent
docker run --rm -p 127.0.0.1:8090:8090 -e PUBLIC_URL=http://127.0.0.1:8090 practice-agent
```

| Variable | What it is |
|---|---|
| `PUBLIC_URL` | The address callers use. It goes on the agent card. |
| `CLIENT_ADDRESS_HEADER` | The header in which your own proxy puts the caller's address. Leave it empty without a proxy, or callers can make up an address and never reach a limit. |
| `HOST`, `PORT` | Where it listens. `127.0.0.1` and `8090` unless set. |

## If strangers can reach it

By default it only listens on your own machine. We don't host a copy. It was built
so that it could be put on the internet:

- It uses no AI model, holds no key and calls nobody.
- `guard.py` limits the size, number and length of requests, and answers only on
  the five paths it needs. The limits are for one process: run one copy.
- `guard.py` also keeps tasks for 15 minutes at most and lists them to nobody.
  Without accounts, A2A's `ListTasks` would show every visitor what the others sent.
- The log has the kind of request and how it ended, never what was in it or who sent it.

If you put your own agent on the internet, `guard.py` is a place to start. Use
[bearer tokens](../../website/docs/security.md) too, unless it is for everybody.
