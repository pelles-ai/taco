<p align="center">
  <img src="assets/taco_logo.png" alt="TACO Logo" width="300">
</p>

# TACO — The A2A Construction Open-standard

[![Tests](https://github.com/pelles-ai/taco/actions/workflows/test.yml/badge.svg)](https://github.com/pelles-ai/taco/actions/workflows/test.yml)
[![PyPI](https://img.shields.io/pypi/v/taco-agent)](https://pypi.org/project/taco-agent/)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)

**An open standard for AI agent communication in the built environment.**

TACO is a construction-specific ontology layer built on top of the [A2A protocol](https://a2a-protocol.org) (Linux Foundation). It defines a shared vocabulary of task types, typed data schemas, and agent discovery extensions so that AI agents across the construction industry can interoperate — regardless of who built them.

Every TACO agent is a standard A2A agent. Zero lock-in.

---

## What TACO Adds

| Layer | What it defines | Example |
|-------|----------------|---------|
| **Task Types** | A typed vocabulary of construction workflows | `takeoff`, `estimate`, `rfi-generation`, `submittal-review`, `schedule-coordination` |
| **Data Schemas** | Typed JSON schemas for construction artifacts | `bom-v1`, `rfi-v1`, `estimate-v1`, `schedule-v1`, `quote-v1` |
| **Agent Discovery** | Construction extensions to A2A Agent Cards | Filter by trade, CSI division, project type, file format, platform integration |
| **Security** | Scope taxonomy, trust tiers, token delegation | `taco:trade:mechanical`, `taco:task:estimate`, `taco:project:PRJ-0042:write` |
| **Shared jobs** (experimental) | Rounds, limits, cancel and human approval when agents from several companies work one job | `fan_out`, `coordinate`, `request_approval` |

## How It Works

```
┌──────────────┐    ┌──────────────┐    ┌──────────────┐    ┌──────────────┐
│  Takeoff     │───▶│  Estimating  │───▶│  Supplier    │───▶│  Bid Package │
│  Agent       │    │  Agent       │    │  Agent       │    │  (complete)  │
└──────┬───────┘    └──────┬───────┘    └──────┬───────┘    └──────────────┘
       │ bom-v1            │ estimate-v1       │ quote-v1
       ▼                   ▼                   ▼
╔══════════════════════════════════════════════════════════════════════════╗
║  TACO — shared task types, data schemas, agent discovery               ║
╚══════════════════════════════════════════════════════════════════════════╝
       ▲                   ▲                   ▲
       │ schedule-v1       │ rfi-v1            │
┌──────┴───────┐    ┌──────┴───────┐    ┌──────────────┐
│  Schedule    │    │  RFI Agent   │    │  Architect   │
│  Agent       │    │              │    │  Agent       │
└──────────────┘    └──────────────┘    └──────────────┘
```

Different companies. Different AI models. One shared language.

### One job, several companies

A drawing changes. The contractor's agent asks mechanical; mechanical's answer means electrical and structural have to be asked; theirs reach plumbing. TACO 0.9 runs such a job in rounds until nothing changes, names whoever did not answer, passes a cancel on to every company, and holds firm prices until a person approves them.

```python
result = await agent.coordinate(questions, deadline=600, hop="subcontracted")
```

[Watch it run and break it](https://taco-protocol.com/how-it-works#rounds), read [the guide](https://taco-protocol.com/docs/jobs-across-companies), or run [`examples/shared_job.py`](examples/shared_job.py): three agents on your machine, and you approve the prices. This part is experimental and may change in a minor version.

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

Full documentation is hosted at [pelles-ai.github.io/taco](https://pelles-ai.github.io/taco/):

- [Introduction](https://pelles-ai.github.io/taco/docs/intro)
- [Task Types](https://pelles-ai.github.io/taco/docs/task-types)
- [Agent Card Extensions](https://pelles-ai.github.io/taco/docs/agent-card-extensions)
- [Data Schemas](https://pelles-ai.github.io/taco/docs/schemas/)
- [SDK Reference](https://pelles-ai.github.io/taco/docs/sdk)
- [Security](https://pelles-ai.github.io/taco/docs/security)

## Principles

1. **Ontology, not protocol.** TACO builds on A2A using its native extension points. Every TACO agent is a standard A2A agent.
2. **Agents are opaque.** Agents collaborate without exposing internals — proprietary logic, pricing models, and trade secrets stay private.
3. **Open and composable.** Apache 2.0 licensed. The spec, schemas, and SDK are open source. The registry is a shared resource.
4. **Construction-native.** Task types, schemas, and discovery are designed for how construction actually works — by trade, CSI division, project phase, and platform.

## Status

🚧 **Early stage** — We're defining the core schemas and building the reference SDK. Looking for construction technology companies, trade contractors, GCs, and platform vendors to help shape the standard.

## Get Involved

- **GitHub Discussions**: Share ideas and feedback
- **Issues**: Report problems or suggest improvements
- **Contributing**: See [CONTRIBUTING.md](CONTRIBUTING.md)

## License

Apache 2.0 — see [LICENSE](LICENSE).

---

*Initiated by [Pelles](https://pelles.ai). Built on the [A2A protocol](https://a2a-protocol.org) (Linux Foundation).*
