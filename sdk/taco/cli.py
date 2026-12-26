"""TACO CLI — command-line interface for interacting with TACO agents.

Usage::

    taco --version
    taco discover <url>
    taco inspect <url>
    taco send [--protocol 0.3|1.0|auto] <url> <task_type> [json_file]
    taco health <url>
    taco map [--save <folder>] <url> [<url> ...]
    taco replay <page or folder> [...]
"""

from __future__ import annotations

import argparse
import contextlib
import json
import secrets
import socket
import sys
import tempfile
import uuid
import webbrowser
from pathlib import Path

from . import __version__
from .client import (
    A2A_PROTOCOL_VERSION,
    PROTOCOLS,
    _merge_protocol_headers,
    _protocol_for_card,
    _to_v1_message,
)
from .types import with_v03_card_fields

_MOST_REPLAYS = 50  # on one page

_PROTOCOL_HEADERS = {"A2A-Version": A2A_PROTOCOL_VERSION}

# Task states that make ``taco send`` exit non-zero, in v0.3 and v1 spelling.
_UNSUCCESSFUL_STATES = frozenset(
    {
        "failed",
        "rejected",
        "canceled",
        "TASK_STATE_FAILED",
        "TASK_STATE_REJECTED",
        "TASK_STATE_CANCELED",
    }
)


def _auth_headers(args: argparse.Namespace, version: str = A2A_PROTOCOL_VERSION) -> dict:
    """Headers for a JSON-RPC call: protocol version, extensions, token."""
    headers = _merge_protocol_headers({"A2A-Version": version})
    if getattr(args, "token", None):
        headers["Authorization"] = f"Bearer {args.token}"
    return headers


def _get_http_client():
    try:
        import httpx
    except ImportError:
        print("httpx is required for the TACO CLI. Install with: pip install 'taco-agent[client]'")
        sys.exit(1)
    return httpx


def _fetch_agent_card(httpx, url: str, timeout: float):
    """Fetch an agent card, preferring the A2A v0.3+ path.

    Tries ``/.well-known/agent-card.json`` first, falling back to the
    legacy ``/.well-known/agent.json`` on 404. Sends the
    ``A2A-Version`` header so v1 peers can negotiate.
    """
    resp = httpx.get(
        f"{url}/.well-known/agent-card.json",
        timeout=timeout,
        headers=_PROTOCOL_HEADERS,
    )
    if resp.status_code == 404:
        resp = httpx.get(
            f"{url}/.well-known/agent.json",
            timeout=timeout,
            headers=_PROTOCOL_HEADERS,
        )
    resp.raise_for_status()
    return resp


def _cmd_discover(args: argparse.Namespace) -> None:
    httpx = _get_http_client()
    url = args.url.rstrip("/")
    resp = _fetch_agent_card(httpx, url, args.timeout)
    print(json.dumps(resp.json(), indent=2))


def _protocol_versions(card: dict) -> str:
    """The A2A versions a card advertises, e.g. ``1.0, 0.3``."""
    versions = [
        str(interface["protocolVersion"])
        for interface in card.get("supportedInterfaces") or []
        if isinstance(interface, dict) and interface.get("protocolVersion")
    ]
    if versions:
        return ", ".join(dict.fromkeys(versions))
    # A card without supportedInterfaces is a v0.3 card.
    return str(card.get("protocolVersion") or "0.3")


def _cmd_inspect(args: argparse.Namespace) -> None:
    httpx = _get_http_client()
    url = args.url.rstrip("/")
    resp = _fetch_agent_card(httpx, url, args.timeout)
    # Cards written for A2A v1 alone carry x-construction only in the
    # extension's params; read them like v0.3 cards.
    card = with_v03_card_fields(resp.json())

    print(f"Agent: {card.get('name', 'Unknown')}")
    print(f"Description: {card.get('description', 'N/A')}")
    print(f"URL: {card.get('url', 'N/A')}")
    print(f"Version: {card.get('version', 'N/A')}")
    print(f"A2A versions: {_protocol_versions(card)}")

    xc = card.get("x-construction")
    if xc:
        print("\nConstruction Extension:")
        print(f"  Trade: {xc.get('trade', 'N/A')}")
        divs = xc.get("csiDivisions", [])
        if divs:
            print(f"  CSI Divisions: {', '.join(divs)}")
        ptypes = xc.get("projectTypes", [])
        if ptypes:
            print(f"  Project Types: {', '.join(ptypes)}")

    schemes = card.get("securitySchemes") or {}
    if schemes:
        print("\nSecurity:")
        for name, scheme in schemes.items():
            kind = scheme.get("type", "?") if isinstance(scheme, dict) else "?"
            print(f"  Scheme {name}: {kind}")
        for requirement in card.get("security") or []:
            for name, scopes in requirement.items():
                print(f"  Requires {name}: {', '.join(scopes) or '(no scopes)'}")

    skills = card.get("skills", [])
    if skills:
        print(f"\nSkills ({len(skills)}):")
        for s in skills:
            print(f"  - {s.get('name', s.get('id', 'Unknown'))}")
            if s.get("description"):
                print(f"    {s['description']}")
            sxc = s.get("x-construction")
            if sxc:
                print(f"    Task Type: {sxc.get('taskType', 'N/A')}")
                if sxc.get("inputSchema"):
                    print(f"    Input: {sxc['inputSchema']}")
                print(f"    Output: {sxc.get('outputSchema', 'N/A')}")


def _cmd_send(args: argparse.Namespace) -> None:
    httpx = _get_http_client()
    url = args.url.rstrip("/")

    if args.json_file:
        with open(args.json_file) as f:
            input_data = json.load(f)
    elif not sys.stdin.isatty():
        # Scripts and CI often run with an empty, non-terminal stdin.
        raw = sys.stdin.read()
        input_data = json.loads(raw) if raw.strip() else {}
    else:
        input_data = {}

    protocol = getattr(args, "protocol", "0.3")
    if protocol == "auto":
        protocol = _protocol_for_card(_fetch_agent_card(httpx, url, args.timeout).json(), url)

    message: dict = {
        "role": "user",
        "parts": [{"kind": "data", "data": input_data}],
        "messageId": str(uuid.uuid4()),
    }
    method = "message/send"
    if protocol == "1.0":
        message, method = _to_v1_message(message), "SendMessage"
    payload = {
        "jsonrpc": "2.0",
        "id": str(uuid.uuid4()),
        "method": method,
        "params": {"message": message, "metadata": {"taskType": args.task_type}},
    }
    resp = httpx.post(
        f"{url}/",
        json=payload,
        timeout=args.timeout,
        headers=_auth_headers(args, protocol),
    )
    resp.raise_for_status()
    body = resp.json()
    # The response is printed as the agent sent it, in the version used.
    print(json.dumps(body, indent=2))
    # Exit non-zero when the agent reports an error or a failed task, so
    # scripts can rely on the exit code.
    result = body.get("result") or {}
    task = result.get("task", result) if protocol == "1.0" else result
    state = (task.get("status") or {}).get("state")
    if body.get("error") or state in _UNSUCCESSFUL_STATES:
        sys.exit(1)


def _cmd_health(args: argparse.Namespace) -> None:
    httpx = _get_http_client()
    url = args.url.rstrip("/")
    resp = httpx.get(f"{url}/health", timeout=args.timeout)
    resp.raise_for_status()
    data = resp.json()
    print(f"Status: {data.get('status', 'unknown')}")
    print(f"Agent: {data.get('agent', 'N/A')}")
    print(f"Version: {data.get('version', 'N/A')}")
    print(f"Uptime: {data.get('uptime_seconds', 'N/A')}s")
    handlers = data.get("handlers", [])
    if handlers:
        print(f"Handlers: {', '.join(handlers)}")


def _cmd_list_tasks(args: argparse.Namespace) -> None:
    httpx = _get_http_client()
    url = args.url.rstrip("/")
    params: dict = {}
    if args.cursor:
        params["pageToken"] = args.cursor
    if args.limit:
        params["pageSize"] = args.limit
    if args.context_id:
        params["contextId"] = args.context_id

    payload = {
        "jsonrpc": "2.0",
        "id": "cli-1",
        "method": "ListTasks",
        "params": params,
    }
    # ListTasks is a v1-only method; override the default A2A-Version: 0.3.
    resp = httpx.post(
        f"{url}/",
        json=payload,
        timeout=args.timeout,
        headers=_auth_headers(args, "1.0"),
    )
    resp.raise_for_status()
    body = resp.json()
    if body.get("error"):
        err = body["error"]
        print(f"Error: {err.get('message', err)}", file=sys.stderr)
        sys.exit(1)

    if args.json:
        print(json.dumps(body.get("result", {}), indent=2))
        return

    result = body.get("result", {})
    tasks = result.get("tasks", [])
    if not tasks:
        print("(no tasks)")
        return
    print(f"{len(tasks)} task(s):")
    for t in tasks:
        tid = t.get("id", "?")
        state = t.get("status", {}).get("state", "?")
        ctx = t.get("contextId", "")
        print(f"  - {tid}  state={state}  context={ctx}")
    next_token = result.get("nextPageToken")
    if next_token:
        print()
        print(f"Next page cursor: {next_token}")


def _cmd_map(args: argparse.Namespace) -> None:
    """Serve a page on this machine that shows the agents' shared jobs live."""
    try:
        import uvicorn

        from .monitor._map_server import Watched, build_map_app
        from .monitor._saved_job import JobFolder
    except ImportError:
        print("taco map needs: pip install 'taco-agent[all]'", file=sys.stderr)
        sys.exit(1)
    try:
        agents = [Watched.parse(url, args.token) for url in args.urls]
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    folder = None
    if args.save:
        try:
            folder = JobFolder(Path(args.save))
        except OSError as exc:
            print(f"Error: cannot save to {args.save}: {exc.strerror}", file=sys.stderr)
            sys.exit(1)
    # Taken now, so that the browser finds something and a used port is an error.
    try:
        listening = socket.create_server(("127.0.0.1", args.port))
    except OSError as exc:
        print(f"Error: cannot use port {args.port}: {exc.strerror}", file=sys.stderr)
        sys.exit(1)
    secret = secrets.token_urlsafe(16)
    address = f"http://127.0.0.1:{listening.getsockname()[1]}/#{secret}"
    print(f"Job map: {address}  (Ctrl-C stops it)", flush=True)
    if folder:
        print(f"Saving every job to {folder.folder.resolve()}", flush=True)
    app = build_map_app(agents, secret, folder=folder)
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    with tempfile.TemporaryDirectory(prefix="taco-map-") as private:
        if not args.no_browser:
            # Everyone on this machine can read a command line, so the browser gets
            # a file that only this user can read, and the file has the address.
            page = Path(private, "open.html")
            page.write_text(f'<meta http-equiv="refresh" content="0;url={address}">')
            webbrowser.open(page.as_uri())
        with contextlib.suppress(KeyboardInterrupt):
            server.run(sockets=[listening])


def _cmd_replay(args: argparse.Namespace) -> None:
    """Put saved jobs on one page and open it."""
    try:
        from .monitor._saved_job import read_pages, saved_page
    except ImportError:
        print("taco replay needs: pip install 'taco-agent[all]'", file=sys.stderr)
        sys.exit(1)
    try:
        jobs = read_pages(Path(path) for path in args.paths)
        page = saved_page(jobs[:_MOST_REPLAYS])
        if args.output:
            path = Path(args.output)
        else:  # stays there, because the browser may read it later
            path = Path(tempfile.mkdtemp(prefix="taco-replay-"), "replay.html")
        path.write_text(page, encoding="utf-8")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    if len(jobs) > _MOST_REPLAYS:
        print(f"Showing the newest {_MOST_REPLAYS} of {len(jobs)} jobs.")
    print(f"Replay: {path.resolve()}")
    if not args.no_browser:
        webbrowser.open(path.resolve().as_uri())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="taco",
        description="TACO CLI — interact with TACO-compatible A2A agents",
    )
    parser.add_argument("--version", action="version", version=f"taco {__version__}")
    parser.add_argument(
        "--timeout", type=float, default=30.0, help="HTTP timeout in seconds (default: 30)"
    )
    parser.add_argument(
        "--token",
        default=None,
        help="Bearer token for agents that require auth (sent by send and list-tasks; "
        "for map, the agents' monitor token)",
    )

    sub = parser.add_subparsers(dest="command")

    p_discover = sub.add_parser("discover", help="Fetch and print agent card as JSON")
    p_discover.add_argument("url", help="Agent base URL")

    p_inspect = sub.add_parser("inspect", help="Pretty-print agent details and skills")
    p_inspect.add_argument("url", help="Agent base URL")

    p_send = sub.add_parser("send", help="Send a task and print the result")
    p_send.add_argument("url", help="Agent base URL")
    p_send.add_argument("task_type", help="Task type to send")
    p_send.add_argument("json_file", nargs="?", default=None, help="JSON input file (or stdin)")
    p_send.add_argument(
        "--protocol",
        choices=PROTOCOLS,
        default="0.3",
        help="A2A version to send: 0.3 (default), 1.0, or auto (1.0 if the agent card lists it)",
    )

    p_health = sub.add_parser("health", help="Check agent /health endpoint")
    p_health.add_argument("url", help="Agent base URL")

    p_list = sub.add_parser("list-tasks", help="List tasks via the v1 ListTasks RPC")
    p_list.add_argument("url", help="Agent base URL")
    p_list.add_argument("--cursor", default=None, help="Pagination cursor from a previous call")
    p_list.add_argument(
        "--limit", type=int, default=None, help="Page size (server may apply its own cap)"
    )
    p_list.add_argument(
        "--context-id", default=None, help="Filter to tasks in this conversation context"
    )
    p_list.add_argument(
        "--json", action="store_true", help="Print the raw JSON-RPC result instead of a table"
    )

    p_map = sub.add_parser(
        "map",
        help="Show your own agents' shared jobs live in the browser",
        description="Reads the monitors of agents started with enable_monitor=True and shows "
        "who was asked in which round, who is late and what was canceled.",
    )
    p_map.add_argument(
        "urls",
        nargs="+",
        metavar="url",
        help="Agent base URL. Add #token=... if only this agent's monitor needs a token",
    )
    p_map.add_argument("--port", type=int, default=8900, help="Port of the page (default: 8900)")
    p_map.add_argument("--no-browser", action="store_true", help="Do not open the browser")
    p_map.add_argument(
        "--save", metavar="folder", help="Also save every job there, as a page that replays it"
    )

    p_replay = sub.add_parser(
        "replay",
        help="Play saved jobs again and compare them",
        description="Puts jobs that taco map saved on one page, where you can play them again "
        "and compare two of them. A single saved job needs no command: open its page.",
    )
    p_replay.add_argument(
        "paths", nargs="+", metavar="page", help="Saved page, or a folder of them"
    )
    p_replay.add_argument("-o", "--output", metavar="file", help="Write the page here")
    p_replay.add_argument("--no-browser", action="store_true", help="Do not open the browser")

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        sys.exit(0)

    commands = {
        "discover": _cmd_discover,
        "inspect": _cmd_inspect,
        "send": _cmd_send,
        "health": _cmd_health,
        "list-tasks": _cmd_list_tasks,
        "map": _cmd_map,
        "replay": _cmd_replay,
    }
    try:
        commands[args.command](args)
    except Exception as exc:
        # If httpx raised an error, it's already imported in this process
        try:
            import httpx
        except ImportError:
            raise exc from None
        if isinstance(exc, httpx.HTTPStatusError):
            print(f"Error: HTTP {exc.response.status_code} from server", file=sys.stderr)
            sys.exit(1)
        elif isinstance(exc, httpx.ConnectError):
            print(f"Error: could not connect to server — {exc}", file=sys.stderr)
            sys.exit(1)
        else:
            raise


if __name__ == "__main__":
    main()
