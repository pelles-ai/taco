# Security

## Report a vulnerability

Please do not open a public issue. [Report it privately on GitHub](https://github.com/pelles-ai/taco/security/advisories/new), and say which version you use and how to reproduce it.

TACO is before version 1.0. Fixes go into the next release of [`taco-agent`](https://pypi.org/project/taco-agent/), not into older versions.

## What you have to do yourself

The [security guide](https://taco-protocol.com/docs/security) shows how to do the first two with the SDK. These points matter most when an agent can be reached from outside your network.

- **Check who is calling.** Without a `token_verifier`, `A2AServer` and `TacoAgent` accept every request, and anyone who knows a task's id can read or cancel it. With one, a request needs a valid token that covers the task type, and callers only see their own tasks.
- **Protect the monitor.** It shows every message. Set `monitor_auth_token`, or leave the monitor off.
- **Limit requests.** The SDK has no rate limit and no limit on the size of a request. Put a proxy or gateway with both in front of it.
- **Use HTTPS.** The SDK does not check the signature of an agent card. Whoever can change a card on its way can send your requests elsewhere.
- **Choose which agents you contact.** `AgentRegistry.register()`, `TacoClient` and the `peers` of a `TacoAgent` fetch the address they are given, internal ones included. Never pass on an address from a stranger without checking it.
- **Treat what other agents send as data.** The SDK does not check a request against the skill's input schema before your handler runs. Validate it, for example with the models in `taco.schemas`, and escape it before it goes into a page, a query or a prompt.

## What the SDK does by default

- The endpoints that change an agent's skills are off, and cannot be turned on without a token.
- Browsers on other sites cannot read an agent's answers, unless you list them in `cors_origins`.
- Webhooks to private addresses are refused.

## The example dashboard

`examples/orchestrator` is a demo for your own machine and has no login. It listens on `127.0.0.1` and only contacts the agents listed in `AGENT_URLS`. It shows the full content of every message. Do not put it on the internet.

## Earlier findings

An early review, before version 0.3.0, listed these. This is where they stand:

| Finding | Today |
|---|---|
| SSRF-1, SSRF-2: the example dashboard fetched any address | Fixed. Only addresses in `AGENT_URLS` |
| SSRF-3: `AgentRegistry` fetches any address | Open. Check addresses yourself, see above |
| AUTH-1: no authentication on the server | Fixed with `token_verifier`, which you have to set |
| AUTH-2: admin endpoints without a token | Fixed. A token is required |
| CORS-1: every website was allowed | Fixed in the SDK and in the example |
| DOS-1: no rate limit | Open. Use a proxy or gateway, see above |
| SEC-1: agent card signatures are not checked | Open. On the [roadmap](https://taco-protocol.com/docs/roadmap) |
| SEC-2: the example dashboard could serve files outside its folder | Fixed |
| SEC-3: the example dashboard shows full messages | By design, for a demo on your own machine |
| SEC-4: handlers get unchecked input | Open. Validate it yourself, see above |
