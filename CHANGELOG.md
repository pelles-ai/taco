# Changelog

All notable changes to the TACO SDK are documented in this file.

A new version is published to PyPI when a change to the package (`sdk/taco/`,
`sdk/pyproject.toml` or `sdk/README.md`) is merged to `main` and the full test
suite passes on that commit. New entries go under
**[Unreleased]**; each version section lists what first shipped in it. The
release workflow publishes a version's section (or [Unreleased], if it has not
been dated yet) as that version's GitHub release notes.

## [Unreleased]

### Added
- **Find a trade that nobody thought of asking.** Pass a `SharedWork` to `coordinate()` instead of a function. It asks the agents on your list of who does what, asks everyone about work that nobody takes, and is `complete` only when each need has exactly one taker. The rest is in `result.open_needs`, and `result.no_answer` names who was asked and did not answer. Until now a mistake in that list meant that a trade was never asked and the result was still called complete. Each agent has to say what its work needs (`needs`) and which needs it takes on (`needsIncluded`). With `allowed` you list the values that may be passed on to other companies, so that no free text gets through. [Guide](https://taco-protocol.com/docs/jobs-across-companies#find-who-does-the-work).
- The job map says how many needs do not have exactly one company to do the work.

## [0.15.0] — 2026-12-27

### Added
- **Open work survives a restart.** Give an agent a `work_store`, such as `JsonFileWorkStore("work.json")`, next to a task store that writes to disk. After a restart, an answer that waits for a person keeps waiting under the same approval id (`request_approval(..., final=True)`). A handler registered with `run_again=True` starts over, and gets the answers other agents already gave instead of asking them twice. Any other open task fails and its caller is told why. Until now such a task said `working` for good, and a waiting approval could no longer be given. [Guide](https://taco-protocol.com/docs/jobs-across-companies#survive-a-restart).

### Changed
- `fan_out()` and `coordinate()` wait up to 30 seconds for an agent that stops answering while it works on a task. It used to be five tries, which could be over within a second. An agent that says it does not know the task, or that refuses, is reported at once.

## [0.14.0] — 2026-12-27

### Added
- **Give agents more time while they work.** Pass `deadline=Deadline(60)` to `fan_out()` or `coordinate()` instead of a number, and `await limit.extend(120)` moves it later. Nothing starts again: each agent hears the new deadline and passes it on to the agents it asked. `extend()` says who could not be told, such as agents on an older version. Until now a deadline was fixed once it was sent, so an agent that needed longer was canceled and had to be asked again. [Guide](https://taco-protocol.com/docs/jobs-across-companies#give-more-time).
- The job map and saved jobs show when a deadline moved, and which agent does not know it.

### Changed
- `current_job().deadline` can change while a handler runs. Look at it again instead of keeping a copy.
- A message with `moreTime` under the `x-swarm` key never starts a handler.

## [0.13.2] — 2026-12-27

### Fixed
- **A canceled task stays canceled.** When a cancel came just as the handler returned or reported something, the caller was told the task was canceled, but it was then saved as `completed` or `working`. Now a cancel that comes too late is refused, and nothing the handler reported before is saved over a cancel. For this, the reply to a cancel waits up to 2 seconds for the handler to stop.

## [0.13.1] — 2026-12-26

### Fixed
- **An empty task store of your own is no longer replaced.** `A2AServer(task_store=...)` and `TacoAgent(task_store=...)` ignored a store that defines `__len__` and had no tasks yet, and kept tasks in memory instead, without a word. Whatever that store did, such as saving tasks or limiting who can list them, did not happen.

## [0.13.0] — 2026-12-26

### Added
- **Play a shared job again.** `taco map --save jobs/ …` saves every job as a web page, and *Save this job* on the map saves one. The page needs no server and no TACO: open it, press *Play* or step through what happened, and send it to whoever asks why a job came out incomplete. Like the map, it holds who and when, and the reasons agents gave, but no requests or answers. [Example](https://taco-protocol.com/saved-job.html), [guide](https://taco-protocol.com/docs/jobs-across-companies#play-a-job-again).
- **Compare two jobs.** `taco replay jobs/` puts saved jobs on one page, where you can set one next to another: what each agent did, on which revision of the drawings, and how long it took.

### Changed
- The map names who did not answer when a job ran out of time.

### Fixed
- Malformed data from one agent, such as an address that is not text, no longer stops the map.

## [0.12.0] — 2026-12-26

### Added
- **Watch a shared job live.** `taco map http://localhost:8001 http://localhost:8002` opens a page on your machine that shows your agents' shared jobs while they run: who was asked in which round, who asked whom below them, who is late, what waits for a person and what a cancel stopped. It reads the monitors of agents started with `enable_monitor=True`. [Guide](https://taco-protocol.com/docs/jobs-across-companies#watch-a-job).
- The monitor records what happens to shared jobs and serves it at `/monitor/api/jobs`, behind the same `monitor_auth_token`. It holds who and when, and the reasons agents gave, but no requests or answers.
- `examples/shared_job.py --map` runs the example slowly enough to watch it.

## [0.11.0] — 2026-12-25

### Added
- **A handler can ask the caller a question.** Raise `InputRequired("Is the new unit 208 V or 480 V?")` and the task waits in A2A's `input-required` state. The caller answers with `TacoClient.send_message(..., task_id=task.id)`, and the handler runs again. `all_input(task)` has everything the caller sent so far. Whoever follows the task keeps seeing what happens to it. `fan_out()` still counts such a reply as failed, and now gives the question as the reason. [Guide](https://taco-protocol.com/docs/sdk#ask-the-caller-a-question).
- [A2A's official test kit](https://github.com/a2aproject/a2a-tck) runs on every change, against a TACO agent over JSON-RPC. One check fails by design: it asks for an answer without a task, and a TACO agent always answers with a task.
- `ConstructionAgentCard(default_input_modes=[...])` lists the file types your agent reads.
- Agent cards are served with `Cache-Control` and an `ETag`, so a client can ask whether a card changed without downloading it again.

### Changed
- **Files of a type your card does not list are refused**, as A2A requires (`-32005`, before a task is made). If your agent takes PDFs, drawings or images, add them to `default_input_modes`. A `ConstructionAgentCard` lists only `application/json` otherwise. `A2AServer(check_input_types=False)` turns the check off while you complete the card. This also goes for text that is marked `text/plain`. Parts that do not state their type are let through as before.
- A message to an existing task is of that task's type. It may leave `taskType` out, and naming another type is an error.

### Fixed
- **With `require_project_scope`, every data part counts.** Only the first one was checked, so a request could name another project in a second part, and a handler that read all parts would see it. A follow-up message also needs the scope for the task's own project.
- Following a task (`tasks/resubscribe`, `SubscribeToTask`) lasts until the task ends. It could miss the end and wait forever when the task finished at that moment.
- A cancel at the moment a task finishes no longer reports `canceled` for a task that is stored as something else.
- Every task status says when it was reached.

## [0.10.0] — 2026-12-25

### Fixed
- **A shared job that asked nobody is no longer `complete`.** `fan_out([])` and a `coordinate()` whose function returned no questions said `complete: True`, so a caller could take a total of 0 for a finished job. This happened when no peer had been found yet, or when the task type was misspelled. Both now say `complete: False` and log a warning. If asking nobody is fine in your code, check for that before you call.

### Added
- The results of `fan_out()` and `coordinate()` have `missing_peers`: the addresses in `peers=` that had never answered when the job started. Those agents were never asked, so `complete` and `not_usable` say nothing about them.
- `TacoAgent.discover_peers()` looks for peers once and returns the ones still missing. A script that does not serve its agent needs it before `find_peers()`.
- `examples/shared_job.py`: one change, three companies and a person who approves the prices, in one file.

## [0.9.0] — 2026-12-24

### Added
- **Jobs shared by several agents** (experimental, proposed in [ADR-0011](https://taco-protocol.com/docs/decisions/swarm-layer), [guide](https://taco-protocol.com/docs/jobs-across-companies)). An optional A2A extension, `x-swarm`, and SDK support for it:
  - `TacoAgent.find_peers()` returns every peer that matches, and `TacoAgent.fan_out()` asks several at once. The result names who is missing, late, out of date or not approved, and late agents are canceled.
  - Canceling a task also cancels the tasks its handler started with `fan_out`, at every level. `get_all_stopped()` says whether everything stopped. Agents that only your own company can call may also share what happened to each branch (`TacoAgent(share_cancel_report=True)`, `get_cancel_report()`).
  - `TacoAgent.coordinate()` asks agents in rounds until their answers fit together (proposed in [ADR-0012](https://taco-protocol.com/docs/decisions/coordinate-in-code)). You write a function that says what to ask given the answers so far; only changed questions are sent. The result says why it stopped, who is missing and which answers are outdated. An optional `check` turns down malformed answers one by one.
  - `current_job()` tells a handler its deadline, budget, depth and document revisions. Limits only get tighter on the way down, and a subcontractor never sees its caller's task ids or budget.
  - `request_approval()` holds a firm offer until a person approves that exact content with `TacoAgent.approve()`. The server refuses to send a binding answer without one.
  - Answers inside a job say which agent, revisions and input they are based on.
  - `TacoAgent.close()` finishes canceling late agents. A served agent does this when it shuts down; a script calls it at the end.
- `TacoAgent.missing_peers` lists the addresses in `peers=` that have not answered yet.
- `TacoClient.send_message(metadata=...)` sends extension metadata with a request.

### Changed
- A `TacoAgent` created without `peers=` raises a clear `ValueError` when it is told to ask another agent.
- `TacoAgent.send_to_peer` picks the first match in the order of `peers=`. It used to pick whichever peer had answered discovery first, so the choice could differ between restarts.
- A message to a task whose handler is still running is refused with JSON-RPC `-32004`. It used to start the handler a second time for the same task, and the first run could then no longer be canceled. Messages to a task that waits for input work as before.
- Agent cards with `x-construction` also declare the `x-swarm` extension.
- A `TacoAgent` keeps looking for peers that were down when it started, once a minute. It used to try again only when a request needed one.

## [0.8.1] — 2026-12-24

### Fixed
- **Requests to an agent no longer fail now and then after a few idle seconds.** `TacoClient`, and so `TacoAgent`'s calls to peers, reused a connection that had been idle for up to 5 seconds. That is also when an agent running on uvicorn closes one, so a request sent at that moment could fail with `httpx.ReadError` or `httpx.RemoteProtocolError`. A connection is now reused only within 1 second. If you pass your own `http_client`, set `limits=httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=1.0)` on it.

## [0.8.0] — 2026-12-24

### Changed
- **`TacoClient` speaks A2A v1 to agents that list it.** `protocol` now defaults to `"auto"` (it was `"0.3"`), and so does `TacoAgent(peer_protocol=...)`. The client reads the agent card once, on its first call, and uses v1 when the card lists an A2A v1 JSON-RPC interface at the agent's endpoint, as TACO agents from 0.7 do. It speaks v0.3 to every other agent, and when the card cannot be read. Results do not change: methods return the same `taco.types` models and `stream_message` the same events in either version. This is step 5 of [ADR-0010](https://taco-protocol.com/docs/decisions/negotiate-v1-wire-format).

  What you may notice: one extra `GET /.well-known/agent-card.json` per client, and v1 method names (`SendMessage`, `GetTask`, ...) in agent logs, proxies and HTTP mocks. Reuse a client rather than creating one per call, and pass `protocol="0.3"` to keep the old behavior. `taco send` still defaults to `0.3`, because it prints the agent's raw response.

## [0.7.1] — 2026-11-03

### Added
- **`TacoClient(protocol=...)`** picks the A2A wire version: `"0.3"` (the default, as before), `"1.0"`, or `"auto"`, which reads the agent card once and uses v1 when the card lists an A2A v1 JSON-RPC interface at the agent's endpoint, as TACO agents from 0.7 do. In v1 the client sends `SendMessage`, `GetTask`, `CancelTask`, `SendStreamingMessage` and the v1 push-config methods with `A2A-Version: 1.0`, and converts every result back: methods return the same `taco.types` models, `run_task` the same v0.3-shaped dict, and `stream_message` the same v0.3-shaped events in either version. `await client.wire_protocol()` says which version is in use. This is step 3 of [ADR-0010](https://taco-protocol.com/docs/decisions/negotiate-v1-wire-format).
- **`ProtocolVersionError`**, a subclass of `RpcError`, is raised when an agent does not answer the version or method used (JSON-RPC `-32601` or `-32009`). It names the version and method tried.
- **`TacoAgent(peer_protocol=...)`** sets the version for calls to peers, and **`taco send --protocol 0.3|1.0|auto`** the version of the request it sends.

### Changed
- `stream_message` raises `RpcError` (or `ProtocolVersionError`) when the agent answers with a single JSON-RPC error instead of an event stream. It used to yield nothing.
- A `TacoClient` call answered with JSON-RPC `-32601` (method not found) or `-32009` raises `ProtocolVersionError` rather than a plain `RpcError`, for example `list_tasks` against an agent without `ListTasks`. Code that catches `RpcError` is unaffected.

## [0.7.0] — 2026-11-02

### Added
- **The agent card advertises A2A v1.** `A2AServer` serves its card with `supportedInterfaces` listing A2A `1.0` and `0.3` at the card's URL, and `protocolVersion: "0.3.0"`. The server has answered both versions on the same endpoint since 0.3.7; now clients can tell. a2a-sdk's own client switches to v1 (`SendMessage` with `A2A-Version: 1.0`) when it reads the card, and v0.3 clients, `TacoClient` included, keep using `url` and `message/send`. A card that sets `supportedInterfaces` or `protocolVersion` itself keeps its own values. This is step 2 of [ADR-0010](https://taco-protocol.com/docs/decisions/negotiate-v1-wire-format).
- **`x-construction` for v1 readers.** A v1 card parser drops the inline `x-construction` fields, so the extension declaration in `capabilities.extensions[]` now carries them in its `params`, with each skill's block under `params.skills` by skill id. The server builds `params` from the inline fields each time it serves the card, so the two always match. The declaration is now added to every served card that has `x-construction`, not only to cards built with `ConstructionAgentCard`.

### Changed
- **TACO reads cards written for A2A v1 alone.** `AgentCard` (and so `TacoClient.discover`, `AgentRegistry` and `TacoAgent` peer discovery) takes a missing `url` from the first JSON-RPC entry in `supportedInterfaces`, and missing inline `x-construction` fields from the extension's `params`. Inline fields win when both are present. `taco inspect` does the same and shows the A2A versions a card advertises.

### CI
- A wire-parity suite (`sdk/tests/test_wire_parity.py`) runs every end-to-end scenario over both A2A v0.3 and v1: send, stream, get, cancel, push configs and delivery, bearer auth with task and project scopes, monitor tracing, error messages and whole-number handling. It also checks that a2a-sdk's own client completes a TACO task in either version. This is the first step of [ADR-0010](https://taco-protocol.com/docs/decisions/negotiate-v1-wire-format).
- A release is cut only when the package itself changes (`sdk/taco/`, `sdk/pyproject.toml`, `sdk/README.md`), no longer on test- or docs-only changes under `sdk/`.

## [0.6.4] — 2026-11-02

No changes to the package. This release was cut when the ADR-0010 proposal edited `sdk/V1_MIGRATION.md`, which the release workflow's path filter still matched; 0.7.0 narrows the filter to the package itself.

### CI
- The release workflow can be run by hand as a dry run (`dry_run: true`), which reports the next version without tagging, releasing or publishing. A run from any branch other than `main` is always a dry run. The release and PyPI steps are skipped when no new version is calculated, and the release branch and default patch bump are set explicitly, ahead of the tag action's v7.

## [0.6.3] — 2026-11-02

### Added
- **`A2A-Extensions` header** — `TacoClient` (and so `TacoAgent` peer calls) and `taco send` ask the agent to activate TACO's `x-construction` extension on every request, with `A2A-Extensions` and its v0.3 name `X-A2A-Extensions`. Extension URIs passed in `headers` are added to it rather than replacing it.
- **Python 3.14** is tested in CI and listed in the package classifiers.

### CI
- GitHub release notes come from this file: the release's section, or [Unreleased] if it has not been dated. Pull requests that change `sdk/taco/` or `sdk/pyproject.toml` must add an entry here (label `skip-changelog` to opt out; Dependabot is exempt).
- Dependabot also updates the demo's Docker base image.

### Examples (sandbox demo)
- **Revised RFI sets** — `POST /api/send-task` accepts `referenceTaskIds`. Re-running RFI generation with the earlier task's id links the two, and the new RFI set's artifact metadata lists the task it supersedes (`"supersedes": [...]`).

## [0.6.2] — 2026-11-01

### Changed
- **protobuf 6 and 7 supported** — `taco-agent` no longer pins `protobuf<6`. It now requires `a2a-sdk` 1.1.1 or later (was 1.0.2), the first release that works with protobuf 7, and leaves the protobuf range to `a2a-sdk`. Projects that need protobuf 6 or later, such as Google Cloud client libraries or OpenTelemetry, can now install `taco-agent` alongside them.

## [0.6.1] — 2026-11-01

### Added
- **Auth-modality flags on `SecurityExt`** — `mtlsSupported`, `pkceRequired` and `deviceCodeSupported` on `x-construction.security` let a registry filter agents by how they authenticate without reading `securitySchemes`. They default to unset, so existing cards serialize as before.
- **A2A v1 OAuth flows** — `AuthorizationCodeOAuthFlowV1` (the Authorization Code flow plus `pkceRequired`, RFC 7636) and `DeviceCodeOAuthFlow` (RFC 8628) build the two v1 flows that the v0.3 card format has no fields for.
- **Scheme and flow models on cards** — `ConstructionAgentCard(security_schemes=...)` and `AgentCard` accept these flow models and the A2A scheme models now re-exported from `taco` (`MutualTLSSecurityScheme`, `HTTPAuthSecurityScheme`, `APIKeySecurityScheme`, `OAuth2SecurityScheme`, `OpenIdConnectSecurityScheme`, `OAuthFlows` and the four v0.3 flow models) anywhere in the mapping, including inside a `flows` dict. Keep v1 flows in a plain `flows` dict: the v0.3 `OAuthFlows` model drops `deviceCode`.

## [0.6.0] — 2026-11-01

### Changed
- **Breaking: schema models reject numbers sent as text** — `number` and `integer` fields in the `taco.schemas` models (`EstimateV1`, `QuoteV1`, `ScheduleV1` and the rest) accepted `"850"` and `true` and stored them as `850.0` and `1`. The JSON Schemas reject both, so a payload the models accepted could still fail validation at the receiving agent. Both are now rejected. Integer fields still accept whole floats such as `5.0`, as JSON Schema does (A2A's protobuf layer sends every number as a float). Producers that send numbers as strings must send them unquoted.

### CI
- Dependabot proposes weekly, grouped updates for the workflow actions (pinned to commit SHAs), the SDK's dependency ranges and the website, after a week's cooldown. Security fixes for the website arrive as one pull request.

## [0.5.0] — 2026-11-01

### Security
- **Admin endpoints require a token** — `A2AServer(enable_admin=True)` without `admin_auth_token` used to log a warning and serve unauthenticated endpoints that rewrite the public agent card. It now raises `ValueError`. (Binding to localhost is no substitute: behind a reverse proxy on the same host every request looks local.) The sandbox demo passes a `TACO_ADMIN_TOKEN`, which `make demo-env` writes to `examples/.env`.
- **Webhooks to private addresses refused** — any caller that can register a webhook picks the URL the agent POSTs to. URLs that resolve to loopback, private, link-local or cloud-metadata addresses are now refused; `A2AServer(allow_private_push_urls=True)` allows them for local development.

### Fixed
- **Push notifications were never delivered** — the a2a-sdk only sends them when its request handler is given a sender, and `A2AServer` never passed one, so webhooks registered with `create_push_config` were stored and never called. `A2AServer` now delivers them, with whole numbers as JSON integers and the config's token in `X-A2A-Notification-Token`.
- **The monitor mixed agents' traffic** — every monitored server in a process shared one event log. Each `A2AServer` now has its own (`server.monitor_event_bus`), and `TacoAgent` reports its peer calls into it.
- **Startup warning for cards without a `url`** — the a2a-sdk warned that such cards are not spec-compliant, though `A2AServer` serves them with the address each request reached. The warning is dropped when the `url` is the only gap; other missing fields still warn.

### CI
- The sandbox demo is linted and run end to end on every pull request, offline against a fake Claude API, including every curl in its README and docstrings (`make demo-test`). Its Docker image is built and its compose file validated.

## [0.4.0] — 2026-11-01

### Security
- **Agent Monitor stored XSS** — the monitor UI put the JSON-RPC `method` (copied from any caller's request) into the page unescaped. Every event field is now escaped and inline event handlers are gone.
- **Agent Monitor readable from any website** — the monitor API sent `Access-Control-Allow-Origin: *` and had no auth, so any page a developer visited could read an agent's full traffic log from `localhost`. CORS is removed (the UI is same-origin), the WebSocket rejects cross-site origins, and a new `monitor_auth_token` (on `A2AServer`, `TacoAgent` and `enable_monitor(auth_token=)`) protects the API and WebSocket; open the UI as `/monitor/#token=<token>`.
- **Handler errors leaked to callers** — exception text (connection strings, upstream API errors) was returned verbatim in the failed task's status. Callers now get `Task handler failed for type '<t>' (error id <id>)`; the details are logged under that id. Raise the new `taco.TacoTaskError` for messages the caller should see.
- **Peer calls followed the peer's self-declared URL** — `TacoAgent.send_to_peer` sent requests (and their headers) to whatever `url` a peer's card named. It now uses the URL the peer was discovered at.

### Added
- **Bearer-token auth** — `A2AServer(card, token_verifier=..., require_task_scope=True)` (and the same arguments on `TacoAgent`) implements the `spec/security.md` checklist: HTTP 401 for a missing or invalid token, 403 when the token lacks `taco:task:<taskType>`. The verifier returns a `taco.AuthContext(subject, scopes, claims)`; each caller's subject becomes the task owner, so callers only see their own tasks. `taco.current_auth()` gives handlers the caller's context; `taco.task_scope()` builds scope names. Card, `/health` and monitor stay public.
- **Security declaration on cards** — `AgentCard` keeps `securitySchemes`, `security` and any other A2A fields TACO doesn't model (they used to be dropped, also from discovered peer cards). `ConstructionAgentCard` accepts `security_schemes`, `security`, `certifications`, `version` and `construction_security` (`x-construction.security`). `taco inspect` shows the security schemes.
- **`TacoClient(headers=...)`** — default headers (e.g. `Authorization`) for every request; `get_task` and `cancel_task` now take `headers=` too. `send_message` raises `MessageReplyError` (with `.reply`) when an A2A agent replies with a Message instead of a Task.
- **Schema registry** — `taco.SCHEMA_MODELS` and `taco.get_schema_model("bom-v1")`.
- **`taco.restore_integers`**, **`AgentRegistry.entries()`** (`(url, card)` pairs) and **`AgentRegistry.find(integration=...)`**.
- **`TacoAgent(peer_startup_wait=2.0)`** — how long startup waits for the first peer-discovery round.
- **`taco send --token` / `taco list-tasks --token`** — send a bearer token.
- **Project-scope enforcement** — a project-scoped agent (`x-construction.security.projectScoped`, or `require_project_scope=True` on `A2AServer` / `TacoAgent`) answers HTTP 403 unless the token covers `taco:project:<projectId>:write` for the `projectId` in the request data. Scope checks follow the TACO taxonomy (an omitted action means `write`; `admin` covers `write`, which covers `read`), so `taco:task:estimate:write` also satisfies the task scope. New `AuthContext.allows()` and `taco.project_scope()`.
- **`TacoClient.list_tasks(include_artifacts=True)`** — `ListTasks` omits artifacts unless asked.

### Fixed
- **`message/stream` failed on the documented setup** — registering a streaming handler after creating `A2AServer` (as the docs show) left the server's protobuf card at `streaming=False`, so every stream returned -32603 "Streaming is not supported" while the served card advertised streaming. With `enable_monitor=True` the monitor also cut streams off after the first chunk. And when both a regular and a streaming handler were registered (`LangGraphAdapter.register_on(streaming=True)`), the streaming one never ran; `message/stream` now uses it and `message/send` the regular one.
- **`context_id` was ignored** — `TacoClient` sent it outside the message, so every call opened a new conversation (breaking multi-turn threads, the LangGraph thread mapping and `list_tasks(context_id=...)`).
- **`return_immediately` waited for the whole task** — the executor reported nothing until the handler finished. Tasks now report `working` (and carry `metadata.taskType`) before the handler runs.
- **`tasks/cancel` didn't stop anything** — the handler kept running and the task ended `completed` after being reported `canceled`. Cancel now stops the handler.
- **Agents that listed each other as peers never connected** — discovery ran to completion during startup, before either server accepted connections. It now runs concurrently in the background, and a peer still missing is retried when a request needs it. Peers also match on their x-construction `taskType`.
- **Empty card `url`** — a card built without `url` (as the Quick Start does) is served with the address the request reached, so standard A2A clients can connect.
- **Integers arrived as floats** — A2A v1 carries data as protobuf `Struct`, so `{"count": 3}` reached handlers as `3.0` and went back to callers as `3.0`. Servers now send whole numbers as JSON integers in responses and stream events; handler input, `extract_structured_data`, `get_data_parts` and `TacoClient` results restore them to `int`.
- **`JsonFileTaskStore` ignored owners, filters and paging** — `list_tasks(context_id=...)` or a page size returned every task. It now matches the a2a-sdk store: per-owner storage, `ListTasks` filters and pagination, copies on read, writes off the event loop with `fsync`.
- **Schema models disagreed with `spec/schemas`** — the SDK rejected spec-valid payloads (negative credit lines, empty `lineItems`/`references`, estimates and quotes without `confidence`/`pricingDate`, free-text trades on schedule activities and change-order lines) and dropped unknown fields such as `metadata.vendorExtensions`. A parity test now compares every model with its JSON Schema.
- **The monitor reported failed tasks as completed.**
- **`message/send` to a streaming-only handler returned the parts twice** — once in a chunk artifact and again in the `<taskType>-stream-result` artifact. It now returns just the result artifact.
- **`A2AServer(ConstructionAgentCard(...))` crashed** — it now converts the factory card itself.
- **`taco send` crashed on an empty, non-terminal stdin** (scripts, CI) and always exited 0.
- **`pip install "taco-agent[all]"` didn't install uvicorn**, so the Quick Start failed on its first run. The `server` and `all` extras now include it.

### Changed
- **Schema models no longer invent values** — optional fields default to `None` (omitted by `exclude_none=True`) instead of `pricingRegion="US-National"`, `scheduleImpactDays=0`, `isCritical=False`, `[]` and so on; check for `None` before iterating optional lists. Fields the spec marks `format: date` / `date-time` are validated as RFC 3339 (date-times need an offset; `date` and aware `datetime` objects are accepted), and `RFIAssignee.role` must be one of the spec's roles.
- **`JsonFileTaskStore` file format version 2** — tasks are grouped by owner. Files written by earlier versions still load (as the anonymous owner); earlier versions can't read the new format.
- **`taco send` exits 1** when the task fails, is rejected or canceled, or the agent returns an RPC error.
- **Logger names** — the server and registry log to `taco.server` and `taco.registry` instead of the a2a-sdk's `a2a` logger.

### Examples (sandbox demo)
- **Docker build fixed** — it failed because `sdk/` was copied without `.git`; a new `.dockerignore` also stops `examples/.env` (with the API key) from being baked into images.
- **Orchestrator locked down** — it fetched any URL a caller supplied and returned the body (SSRF) with CORS open to every site. It now only contacts agents listed in `AGENT_URLS`, binds to 127.0.0.1, sends no CORS headers, requires JSON POSTs and returns JSON errors for unreachable agents. Pipeline steps report each task's real state instead of "completed".
- **Dashboard XSS fixed** — agent-card fields are no longer rendered as HTML; artifacts' data is shown.
- **Agent-to-agent pricing works** — the estimator asked the supplier for task type `quote`, which it doesn't handle, so supplier data was never used. Peer data is passed as delimited user content rather than instructions.
- **LLM calls** — default model `claude-opus-5` (override with `ANTHROPIC_MODEL`), structured outputs instead of the assistant prefill that current models reject, outputs validated against `EstimateV1` / `QuoteV1` / `RFIV1`, and short, safe error messages for callers.
- **Docs and launcher** — README and docstring curls include `messageId`; `run_demo.py` stops every service when one exits.

### CI
- Releases only when `sdk/**` changes, after the full test suite passes on that commit; website-only merges no longer publish a version. The site deploys only after the tests pass.
- Third-party actions are pinned to commit SHAs with per-job permissions.
- Tests run on Python 3.10–3.13 and against the oldest supported a2a-sdk (1.0.2).

## [0.3.15] – [0.3.20] — 2026-09-23 to 2026-09-24

No SDK changes. These versions were published by the old release workflow for website-only merges.

## [0.3.14] — 2026-09-23

### Fixed
- **Streaming handlers on a2a-sdk >= 1.1** — stream chunks now share one artifact id, with the first chunk created via `append=False` and later chunks appended, as the A2A spec requires. a2a-sdk 1.1 started rejecting `append=True` for an unknown artifact id, which made every streaming task fail.
- **Package build on hatchling >= 1.28** — the SDK now ships its own `sdk/README.md` instead of pointing at `../README.md`, which newer hatchling rejects as outside the project directory. This also unblocks the PyPI publish job.

## [0.3.13] — 2026-05-12

### Added
- **Multi push notification configs** — A2A v1 lets a task carry multiple push subscribers (each with `configId` + `createdAt`). New `TacoClient` methods: `create_push_config(task_id, url, *, token=None, authentication=None, config_id=None)`, `list_push_configs(task_id)`, `get_push_config(task_id, config_id)`, `delete_push_config(task_id, config_id)`. `A2AServer` accepts an optional `push_config_store` parameter (auto-defaulted to `InMemoryPushNotificationConfigStore` when the card advertises `capabilities.push_notifications=true`). Also re-exports `PushNotificationConfig`, `TaskPushNotificationConfig`, `PushNotificationAuthenticationInfo`.

## [0.3.11] — 2026-05-12

### Added
- **`return_immediately`** — new optional `bool` parameter on `TacoClient.send_message`, `run_task`, and `TacoAgent.send_to_peer`. When `True`, the server returns the Task as soon as it accepts the message rather than waiting for the terminal state. Maps to A2A v1's `returnImmediately` flag; on the v0.3 wire it is `configuration.blocking: false`. (Until the Unreleased fix above, TACO agents only answered once the handler had finished.)

## [0.3.10] — 2026-05-12

### Added
- **`reference_task_ids`** — A2A v1's task-linking field is plumbed through `TacoClient.send_message()`, `stream_message()`, `run_task()`, `TacoAgent.send_to_peer()`, `stream_from_peer()`, and the `make_message()` helper. Natural fit for construction workflows: an RFI response references its originating RFI task, a change-order approval references the proposal task. Serializes as `referenceTaskIds` on the wire.

## [0.3.9] — 2026-05-11

### Added
- **Canonical `x-construction` extension URI** — `taco.X_CONSTRUCTION_EXTENSION_URI` (`https://taco.construction/extensions/x-construction/v1`). `ConstructionAgentCard.to_a2a()` declares the URI under `capabilities.extensions[]` (A2A v1's formal extension-declaration mechanism) in addition to the inline `x-construction` field, so v1-aware clients can discover support via capability negotiation. Use `taco.apply_construction_extension_declaration(card)` (idempotent) for a card built outside the factory.

## [0.3.8] — 2026-05-11

### Added
- **`TacoClient.list_tasks()`** — wraps the v1 `ListTasks` RPC with cursor-based pagination. Returns `(tasks, next_cursor)`. Sends `A2A-Version: 1.0` since `ListTasks` is v1-only.
- **`taco list-tasks <url>`** — CLI subcommand with `--cursor`, `--limit`, `--context-id`, and `--json` flags.

## [0.3.7] — 2026-05-11

### Changed
- **Bumped `a2a-sdk` to `>=1.0.2,<2`** — adopt the v1 SDK via the v0.3 compat layer. `taco.types` re-exports from `a2a.compat.v0_3.types` (Pydantic) and `taco.server.A2AServer` wraps `LegacyRequestHandler` plus `create_jsonrpc_routes(enable_v0_3_compat=True)` instead of the removed `A2AFastAPIApplication`. On-the-wire JSON for the agent card, `message/send`, `message/stream`, `tasks/get`, and `tasks/cancel` is unchanged from TACO 0.3.x.
- **`JsonFileTaskStore`** implements the v1 `TaskStore` interface (added `list()`, `context` parameter on save/get/delete). It accepts both protobuf `Task` (the runtime path) and Pydantic v0.3 `Task` (for application code) on `save()`.

### Internal
- `taco._compat` no longer re-exports from `a2a.utils.message`/`parts`/`artifact` (gone in v1); the previously exported helper names (`get_text_parts`, `new_agent_text_message`, `new_text_artifact`, etc.) are reimplemented locally on top of `a2a.compat.v0_3.types`.
- `taco.server._TacoAgentExecutor` translates between protobuf (the v1 SDK runtime types) and Pydantic v0_3 (the type shape registered TACO handlers see) at the executor boundary.
- Added explicit `fastapi>=0.115` to the `server` / `test` / `dev` / `all` extras — `a2a-sdk[http-server]` 1.0+ ships only `starlette` + `sse-starlette`.
- Pinned `protobuf>=5.29.5,<6` to work around an upstream bug where `a2a-sdk` 1.0.2 calls `FieldDescriptor.label`, which was removed in protobuf 7.x.

## [0.3.6] — 2026-05-10

### Added
- **`A2A-Version` request header** — `TacoClient`, `AgentRegistry`, and the CLI send `A2A-Version: 0.3` on every request so v1 peers can negotiate. Constant exposed as `taco.client.A2A_PROTOCOL_VERSION`. Caller-supplied headers override the default.

## [0.3.4] — 2026-05-10

### Changed
- **Agent card discovery** — `TacoClient.discover()`, `AgentRegistry.register()`, and the `taco discover` / `taco inspect` CLI commands fetch `/.well-known/agent-card.json` first (the A2A v0.3+ standard path) and fall back to the legacy `/.well-known/agent.json` on 404.

## [0.3.2] — 2026-03-23

### Added
- **Task persistence** — `A2AServer` and `TacoAgent` accept an optional `task_store` parameter for pluggable task persistence (defaults to `InMemoryTaskStore`).
- **`JsonFileTaskStore`** — lightweight JSON-file-backed `TaskStore` with atomic writes, for single-process agents that need persistence without a database.
- **`TaskStore` re-export** — available via `from taco import TaskStore`.

## [0.1.x] — 2026-03-15

### Added
- **TacoAgent** — high-level class combining A2AServer + TacoClient pool + peer discovery from `agents.yaml`
- **Agent Monitor** — opt-in live tracing UI mounted at `/monitor` on any A2AServer (enable with `enable_monitor=True`)
- **Health endpoint** — `GET /health` on every A2AServer
- **Admin endpoints** — opt-in dynamic skill registration (`enable_admin=True`)
- **Streaming handlers** — `register_streaming_handler()` for async generator-based task handlers
- **Change Order schema** — `ChangeOrderV1` data schema
- Security spec: scope taxonomy, trust tiers, token delegation

### Changed
- Migrated to official `a2a-sdk` package (≥0.3.25) — TACO models now wrap upstream types
- `A2AServer` now wraps `A2AFastAPIApplication` from a2a-sdk internally
- Lazy imports for server, client, agent, and monitor modules — `pip install taco-agent` stays lightweight

### Fixed
- CLI exception handling uses proper `isinstance` checks instead of string-based type names
- EventBus `get_history()` pagination semantics (offset/limit)
- Lifespan management uses context manager instead of deprecated `on_event()`
- Peer discovery handles malformed config entries gracefully
- All ruff lint, format, and mypy checks pass in CI

## [0.0.x] — 2026-03-05

### Added
- `TacoClient` — async HTTP client for agent-to-agent communication
- `AgentRegistry` — in-memory agent discovery with trade/task-type filtering
- Full data schemas: `BOMV1`, `EstimateV1`, `QuoteV1`, `RFIV1`, `ScheduleV1`
- Streaming and multi-turn conversation support
- CLI tool (`taco discover`, `taco inspect`, `taco send`, `taco health`)
- CI test workflow with 178+ tests
- Docusaurus documentation website
- Renamed PyPI package from `taco` to `taco-agent`
- Migrated from standalone implementation to `a2a-sdk` dependency
- Renamed project from CAIP to TACO

## [0.0.0] — 2026-03-01

### Added
- Initial TACO specification (task types, agent card extensions, security model)
- JSON Schema definitions for construction data types
- Reference SDK with Pydantic models
- Sandbox demo with 3 LLM-powered agents and orchestrator dashboard
