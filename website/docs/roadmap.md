---
sidebar_position: 1
title: Roadmap
description: What's shipped, what's next, and where TACO is heading. Jobs shared by several agents, v1 protocol migration, expanded schemas, and the path to a real ecosystem.
---

# Roadmap

TACO is being built in the open. This page captures what has shipped, what is in flight, and where the project is heading. For the authoritative log, see the [CHANGELOG](https://github.com/pelles-ai/taco/blob/main/CHANGELOG.md).

## Shipped

Dates come from the release tags in the repository. See the [CHANGELOG](https://github.com/pelles-ai/taco/blob/main/CHANGELOG.md) for detail.

### v0.0–v0.3.2 — Foundations (March 2026)
- Construction Agent Card extensions (`x-construction` field with trade, CSI divisions, project types, integrations)
- Six typed data schemas: `bom-v1`, `rfi-v1`, `estimate-v1`, `schedule-v1`, `quote-v1`, `change-order-v1`
- 18 named task types organized by project phase
- Security spec: scope taxonomy, trust tiers, token delegation
- `TacoClient`, in-process `AgentRegistry` with trade / task-type filtering, and the `taco` CLI (`discover`, `inspect`, `send`, `health`)
- `A2AServer` with `GET /health`, streaming handlers, and opt-in admin endpoints for skill mutation (protected by `admin_auth_token`)
- `TacoAgent` with peer discovery from `agents.yaml`, and the opt-in Agent Monitor UI at `/monitor`
- HTTP header forwarding on `TacoClient` and `TacoAgent`
- Pluggable task persistence (`task_store`) with `JsonFileTaskStore`
- LangGraph adapter for wrapping LangGraph agents as TACO agents

### v0.3.3–v0.3.13 — A2A v1 groundwork (May 2026)
- `a2a-sdk` 1.0 adopted via the v0.3 compat layer — on-the-wire JSON unchanged
- `/.well-known/agent-card.json` as the primary discovery path, with fallback to the legacy `/.well-known/agent.json`
- `A2A-Version` header on every outbound request from the client, registry, and CLI
- `ListTasks` support: `TacoClient.list_tasks()` with cursor pagination and the `taco list-tasks` CLI subcommand
- Canonical `x-construction` extension URI, declared under `capabilities.extensions[]` alongside the inline field
- `reference_task_ids` for linking follow-up tasks (RFI responses, change-order approvals)
- `return_immediately` for fire-and-forget sends
- Multiple push-notification configs per task

### v0.3.14–v0.3.15 — Fixes (September 2026)
- Streaming handlers work on `a2a-sdk` 1.1 (chunks share one artifact id; first chunk created, later chunks appended)
- Package builds on hatchling 1.28+ (the SDK ships its own `sdk/README.md`)

### v0.4.0–v0.6.3 — Auth, correctness and hardening (November 2026)
- Bearer-token auth on `A2AServer` (`token_verifier`, `taco:task:<taskType>` scopes, per-caller task isolation, `current_auth()`), and `securitySchemes` / `security` on Agent Cards
- Handler failures reported to callers as a generic message with an error id; `TacoTaskError` for messages callers should see
- Monitor hardening: `monitor_auth_token`, no CORS, same-origin WebSocket
- `message/stream` works with `register_streaming_handler` and with the monitor on; `context_id` reaches the server; `tasks/cancel` stops the handler
- `TacoAgent` routes to the URL a peer was discovered at and discovers peers in the background
- Schema models match `spec/schemas` (no invented defaults, RFC 3339 dates, unknown fields kept), checked by a parity test; `get_schema_model()`
- `taco send` exit codes and `--token`
- Push notifications delivered (webhooks to private addresses refused), admin endpoints require a token, one monitor event log per server (0.5.0)
- Schema models reject numbers sent as text, as the JSON Schemas do (0.6.0)
- mTLS, PKCE and OAuth device-code fields on `SecurityExt`, and scheme and flow models accepted in `security_schemes` (0.6.1)
- `a2a-sdk` 1.1.1 or later, so protobuf 6 and 7 can be installed alongside (0.6.2)
- `A2A-Extensions` request header asking peers to activate the `x-construction` extension; Python 3.14 supported (0.6.3)

### v0.7.0–v0.7.1 — A2A v1 on the card and in the client (November 2026)
- Agent cards list A2A `1.0` and `0.3` in `supportedInterfaces`, so stock v1 clients speak v1 to TACO agents; `x-construction` is repeated in the extension's `params` for v1 readers, and TACO reads cards written for v1 alone ([ADR-0010](/docs/decisions/negotiate-v1-wire-format), step 2)
- `TacoClient(protocol="0.3" | "1.0" | "auto")`, `TacoAgent(peer_protocol=...)` and `taco send --protocol` speak either version and return the same results; `ProtocolVersionError` names a version an agent rejects (step 3, 0.7.1)

### v0.8.0 — A2A v1 by default (December 2026)
- `TacoClient` and `TacoAgent` peer calls default to `"auto"`: v1 with agents whose card lists it, v0.3 with the rest ([ADR-0010](/docs/decisions/negotiate-v1-wire-format), step 5)

### v0.8.1: Connection fix (December 2026)
- Requests to an agent no longer fail now and then after a few idle seconds

### v0.9.0: Jobs shared by several agents (December 2026, experimental)
- `fan_out` asks several agents at once and names everyone who is missing, late, out of date or not approved
- `coordinate` asks in rounds until the answers fit together
- `SharedWork` asks everyone about work that nobody takes, and never calls such a job complete ([ADR-0016](/docs/decisions/find-who-does-the-work))
- Canceling a job stops the work at every level below it
- Deadlines, budgets and depth only get tighter on the way down, and another company never sees your budget or task ids
- `request_approval` holds a firm offer until a person approves that exact content

The [guide](/docs/jobs-across-companies) shows how to use it. The design is proposed in [ADR-0011](/docs/decisions/swarm-layer) and [ADR-0012](/docs/decisions/coordinate-in-code).

### v0.14.0: More time (December 2026, experimental)
- A caller can move a deadline later while agents work, and it reaches every level below. Nothing starts again

### v0.15.0: Restarts (December 2026, experimental)
- With a `work_store`, open work survives a restart: answers keep waiting for a person, and suppliers are not asked twice ([ADR-0015](/docs/decisions/survive-restarts))

## In flight

### Jobs shared by several agents
The extension `x-swarm` and its Python methods are experimental and may change in a minor version. [Eight fault checks](https://github.com/pelles-ai/taco/tree/main/benchmarks) pass today, with scripted agents. Next is a full comparison with real language models, and then a decision on the three proposed ADRs. If you try it, [tell us what is missing](https://github.com/pelles-ai/taco/discussions).

### A2A v1 wire format ([ADR-0010](/docs/decisions/negotiate-v1-wire-format))
TACO agents answer A2A v0.3 and v1 on the same endpoint and list both on their card, with `x-construction` in the extension's `params` for v1 readers (0.7.0). `TacoClient(protocol="0.3" | "1.0" | "auto")` speaks either version and returns the same results (0.7.1), and the docs, spec and [conformance check](/conformance) cover both. The Python API did not change.

Since 0.8 `"auto"` is the default. Next, per ADR-0010's rollout: at 1.0 v1 becomes the documented default, with v0.3 deprecated and a removal date announced. See [`sdk/V1_MIGRATION.md`](https://github.com/pelles-ai/taco/blob/main/sdk/V1_MIGRATION.md) for the migration history.

### Remaining v1 features
Still open in the migration plan:
- JWS-signed Agent Cards (`signatures[]`), tied to `SecurityExt.trust_tier`

## Next

No dates or commitments here; these are the directions the project expects to take.

### Schema breadth
Of the 18 task types defined, six have full schemas today. The next batch:
- `bid-comparison-v1` — for the `bid-leveling` task type
- `submittal-review-v1` — for `submittal-review`
- `clash-report-v1` — for `clash-detection`
- `safety-report-v1` — for `safety-compliance`
- `progress-report-v1` — for `progress-tracking`

[Open a schema proposal](https://github.com/pelles-ai/taco/issues/new) if you have strong opinions about field naming or what should be required.

### Reference implementations
- LLM-driven sandbox demo (in `examples/`) — keep working as the v1 wire format lands
- A starter "platform sidecar" template for vendors who want to wrap an existing product

### Registry as a public service
The `AgentRegistry` is in-process today with optional JSON persistence. A publicly hosted registry is under consideration: one that understands the three trust tiers (Unverified, Org Verified, Cert Attested) and exposes discovery by trade, CSI division, and task type.

### Construction-specific MCP server bundle
A reference set of [MCP](/docs/protocol-stack) servers for common construction data sources (drawings, BIM, specifications, project DBs) so any TACO agent can plug in without inventing its own connectors.

### Conformance test suite
The structural checks in [SPEC-005](/docs/spec/SPEC-005-conformance) already run in the browser: the [conformance check](/conformance) tests a pasted Agent Card or a live URL. [A2A's own test kit](https://github.com/a2aproject/a2a-tck) runs against the Python SDK on every change. Next is a test pack that exercises the agent itself: send each advertised skill a reference payload and check that the response validates against the declared output schema (the behavioral conformance SPEC-005 leaves to a future revision).

## Open questions

These are open for community input. Drop into [GitHub Discussions](https://github.com/pelles-ai/taco/discussions) if you have a take.

- **Cross-project entity identity.** How does an estimator agent reference the same "project" an architect agent is talking about, when they live in different platforms?
- **Trust tier mechanics.** Who runs the certification process for tier 2 (Cert Attested)? A foundation, a working group, or a delegated registrar set?

Settled since earlier drafts of this page: schema versioning is additive within a major version, with a rename for breaking changes ([ADR-0006](/docs/decisions/schema-versioning)).

## How to influence the roadmap

- File an issue with a concrete proposal: [github.com/pelles-ai/taco/issues](https://github.com/pelles-ai/taco/issues)
- Start a discussion: [github.com/pelles-ai/taco/discussions](https://github.com/pelles-ai/taco/discussions)
- Ship a reference implementation that proves a point — that is the fastest way to move the spec
