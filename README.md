<p align="center">
  <img src="assets/taco_logo.png" alt="TACO Logo" width="300">
</p>

# TACO — The A2A Construction Open-standard

[![Tests](https://github.com/pelles-ai/taco/actions/workflows/test.yml/badge.svg)](https://github.com/pelles-ai/taco/actions/workflows/test.yml)
[![PyPI](https://img.shields.io/pypi/v/taco-agent)](https://pypi.org/project/taco-agent/)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)

**The open standard that lets AI agents from different construction companies work on the same job.**

A drawing changes and a rooftop unit gets bigger. The mechanical contractor's price is $118,900. But the unit also needs more power, stronger roof steel and a wider duct, and each of those changes something for another company. When everybody has been asked, the change costs $222,900.

With TACO, the companies' agents ask each other until no answer changes another one, and each company's own people approve their price before it is firm. [Watch that job on the homepage](https://taco-protocol.com) or [read every message in it](https://taco-protocol.com/how-it-works). It is a recording of scripted agents with made-up prices.

## How it works

```
 General contractor's agent
   │  "The rooftop unit gets bigger. What does it cost you?"
   ├─▶ Mechanical    $118,900   needs more power, stronger steel, sprinkler heads moved
   ├─▶ Electrical     $41,000   the new transformer heats the electrical room
   ├─▶ Mechanical    $133,200   replaces $118,900: now it also cools that room
   ├─▶ ...           until no answer changes another one
   ▼
 $222,900, and a person at each company approves their own price
```

- **[A2A](https://a2a-protocol.org)** (Linux Foundation) carries the messages between agents, in any industry.
- **TACO** adds what construction needs on top: the names of the work, the form of the answers, and rules for a job that several companies share.
- **MCP** is separate. It connects one agent to its own tools, and TACO works with it or without it.

Every TACO agent is a standard A2A agent. An agent doesn't need an AI model: a spreadsheet with a small program in front of it can answer too.

## What TACO adds to A2A

| | What it defines | Example |
|---|---|---|
| **Kinds of work** | 18 named task types | `change-order-analysis`, `takeoff`, `estimate`, `rfi-generation` |
| **Answers** | JSON schemas for six of them so far | `change-order-v1`, `bom-v1`, `estimate-v1`, `quote-v1` |
| **Finding agents** | Construction fields on the A2A Agent Card | Trade, CSI division, project type, file format |
| **Access** | Names for what a token allows | `taco:trade:mechanical`, `taco:project:PRJ-0042:write` |
| **Shared jobs** (experimental) | Asking in rounds, limits, cancel and approval by a person | `coordinate`, `fan_out`, `request_approval` |

To run a shared job yourself, start [`examples/shared_job.py`](examples/shared_job.py): three agents on your machine, and you approve the prices. The [guide](https://taco-protocol.com/docs/jobs-across-companies) explains each step, and `taco map` shows [your own agents' jobs live](https://taco-protocol.com/docs/jobs-across-companies#watch-a-job). It can save each job as a page that plays it again, [like this one](https://taco-protocol.com/saved-job.html).

## Put your agent on a job

Give this to your coding agent:

```
Read https://taco-protocol.com/SKILL.md and put my agent on the job with TACO.
```

Or start by hand with the examples below. If you work at a contractor and don't write code, read [TACO for contractors](https://taco-protocol.com/docs/for-contractors).

## Examples

### Quick Start (no LLM key needed)

```bash
pip install "taco-agent[all]"
python examples/quick_start.py
# Open http://localhost:8080/monitor for live tracing
```

See [`examples/peer_communication.py`](examples/peer_communication.py) for two agents talking to each other with peer discovery and inter-agent tracing.

### Sandbox Demo

The repo includes a fully functional demo with 3 LLM-powered agents, an orchestrator dashboard, and a live flow diagram.

<p align="center">
  <img src="assets/demo.gif" alt="TACO Sandbox Demo" width="800">
</p>

**Run it yourself:**

```bash
# Clone and configure
git clone https://github.com/pelles-ai/taco.git && cd taco
cp examples/.env.example examples/.env
# Edit examples/.env and add your API key (Anthropic or OpenAI)

# Run with Docker (recommended)
make demo-docker

# Or run locally
make demo-install && make demo
```

Then open [http://localhost:8000](http://localhost:8000), click **Discover Agents**, and send tasks to see typed schemas flow between independent agents in real time.

## Repository Structure

```
taco/
├── Makefile                         # demo, demo-docker, demo-stop
├── spec/                            # Protocol specification
│   ├── task-types.md                # Construction task type definitions
│   ├── agent-card-extensions.md     # x-construction Agent Card fields
│   ├── security.md                  # Auth model, scope taxonomy, trust tiers
│   └── schemas/                     # JSON Schema definitions (bom-v1, rfi-v1, estimate-v1, ...)
├── sdk/                             # Reference SDK (Python)
│   └── taco/                        # models, schemas, server, agent_card, registry, client
├── website/                         # Docusaurus documentation site
│   ├── docs/                        # Markdown documentation pages
│   ├── src/                         # Landing page and components
│   └── static/                      # Visual reference diagrams (HTML)
└── examples/                        # Examples & sandbox demo
    ├── quick_start.py               # Minimal single-file agent (~30 lines)
    ├── peer_communication.py        # Two agents communicating with peer discovery
    ├── docker-compose.yml           # 4 services, hot-reload
    ├── run_demo.py                  # Local launcher (all 4 processes)
    ├── common/                      # Shared A2A server, models, LLM provider
    ├── agents/                      # 3 LLM-powered TACO agents (with /monitor)
    │   ├── estimating_agent.py      # :8001 — estimate + value-engineering
    │   ├── supplier_quote_agent.py  # :8002 — material-procurement
    │   └── rfi_generation_agent.py  # :8003 — rfi-generation
    └── orchestrator/                # :8000 — dashboard + agent discovery
        ├── app.py
        └── dashboard.html           # Single-file UI with live flow diagram
```

## Quick Start

```bash
pip install "taco-agent[all]"   # quoted so zsh leaves the brackets alone; includes uvicorn
```

```python
from taco import A2AServer, ConstructionAgentCard, ConstructionSkill

# Define your agent
card = ConstructionAgentCard(
    name="My Electrical Estimating Agent",
    trade="electrical",
    csi_divisions=["26"],
    skills=[
        ConstructionSkill(
            id="generate-estimate",
            task_type="estimate",
            input_schema="bom-v1",
            output_schema="estimate-v1",
        )
    ],
)

# Serve with live monitor UI at /monitor. The monitor shows every payload:
# pass monitor_auth_token="..." before anyone else can reach the port.
server = A2AServer(card, enable_monitor=True)
# Optional: persist tasks across restarts
# server = A2AServer(card, enable_monitor=True, task_store=JsonFileTaskStore("tasks.json"))
# Optional: require a bearer token with taco:task:<taskType> scopes
# server = A2AServer(card, token_verifier=verify)
server.register_handler("estimate", my_handler)

import uvicorn
uvicorn.run(server.app, port=8080)  # 127.0.0.1 by default
# Agent card:  http://localhost:8080/.well-known/agent-card.json
# Monitor UI:  http://localhost:8080/monitor
```

```python
from taco import TacoClient, extract_structured_data

# Send a task to an agent
async with TacoClient(agent_url="http://localhost:8001") as client:
    card = await client.discover()
    task = await client.send_message("estimate", bom)
    estimate = extract_structured_data(task.artifacts[0].parts[0])
    # estimate follows the estimate-v1 schema
```

```python
from taco import AgentRegistry

# Discover and filter agents in-memory
registry = AgentRegistry()
await registry.register("http://localhost:8001")
await registry.register("http://localhost:8002")
agents = registry.find(trade="plumbing", task_type="material-procurement")

# Call agents at the URL you registered, not the url their card declares
urls = [url for url, card in registry.entries() if card in agents]
```

> **Note:** The Python SDK uses snake_case parameter names (e.g., `csi_divisions`, `task_type`) that map to the camelCase JSON fields defined in the spec (`csiDivisions`, `taskType`).

## Documentation

Full documentation is at [taco-protocol.com](https://taco-protocol.com/docs/why-taco):

- [Introduction](https://taco-protocol.com/docs/intro)
- [Task Types](https://taco-protocol.com/docs/task-types)
- [Agent Card Extensions](https://taco-protocol.com/docs/agent-card-extensions)
- [Data Schemas](https://taco-protocol.com/docs/schemas/)
- [SDK Reference](https://taco-protocol.com/docs/sdk)
- [Security](https://taco-protocol.com/docs/security)

## Principles

1. **On top of A2A, not instead of it.** TACO uses A2A's own extension points. Every TACO agent is a standard A2A agent.
2. **Agents stay private.** Others see the answer an agent sends, not how it got there.
3. **Open.** The spec, the schemas and the SDK are Apache 2.0.
4. **Made for construction.** Work is named and agents are found the way the industry does it: by trade, CSI division and project type.

## Status

TACO is before version 1.0. The Python SDK is released and tested, and shared jobs are experimental and may change in a minor version. No outside company is listed as using it yet. If you build construction software, or run jobs, [tell us what you would need](https://github.com/pelles-ai/taco/discussions).

## Get Involved

- **GitHub Discussions**: Share ideas and feedback
- **Issues**: Report problems or suggest improvements
- **Contributing**: See [CONTRIBUTING.md](CONTRIBUTING.md)

## License

Apache 2.0 — see [LICENSE](LICENSE).

---

*Initiated by [Pelles](https://pelles.ai). Built on the [A2A protocol](https://a2a-protocol.org) (Linux Foundation).*
