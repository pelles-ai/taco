"""TacoAgent — bidirectional A2A agent that can both receive and send requests.

Composes A2AServer (inbound), AgentRegistry (discovery), and a TacoClient
pool (outbound) into a single convenient object.

Usage::

    from taco import TacoAgent, ConstructionAgentCard, ConstructionSkill

    card = ConstructionAgentCard(
        name="My Agent",
        url="http://localhost:8100",
        trade="electrical",
        skills=[ConstructionSkill(id="analyze", name="Analyze", ...)],
    )
    agent = TacoAgent(card, peers="agents.yaml", enable_monitor=True)
    agent.register_handler("analyze", my_handler)

    # Inside a handler, call a peer agent:
    task = await agent.send_to_peer("data-query", {"query": "SELECT ..."})
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

from .agent_card import ConstructionAgentCard
from .auth import TokenVerifier
from .coordination import DEFAULT_MAX_ROUNDS, Check, Coordination, Questions
from .coordination import coordinate as _coordinate
from .server import A2AServer, StreamingTaskHandler, TaskHandler
from .shared_work import SharedWork
from .swarm import (
    DEFAULT_MAX_DEPTH,
    Approval,
    Ask,
    Basis,
    Deadline,
    FanOutResult,
    Hop,
    Peer,
    PendingApproval,
)
from .swarm import fan_out as _fan_out
from .swarm import finish_background as _finish_background
from .types import AgentCard, Task, TaskStore, get_construction_ext
from .work_store import WorkStore

if TYPE_CHECKING:
    from .client import TacoClient
    from .registry import AgentRegistry

logger = logging.getLogger("taco.agent")

_LOOK_AGAIN = 60.0  # seconds between attempts to find a peer that was down at the start


class TacoAgent:
    """A TACO agent that can both receive and send A2A requests.

    Composes :class:`A2AServer` (inbound), :class:`AgentRegistry` (peer
    discovery), and a :class:`TacoClient` pool (outbound calls) into a
    single object.

    Args:
        agent_card: The construction agent card describing this agent.
        peers: Peer agent URLs for discovery. Accepts either:
            - A file path (str) to a YAML/JSON config with
              ``agents: [{url: "http://..."}]`` format
            - A list of URL strings
            - ``None`` to disable peer communication
        task_store: Optional :class:`TaskStore` for task persistence.
            Defaults to ``InMemoryTaskStore`` (state lost on restart).
            Pass a :class:`JsonFileTaskStore` or ``DatabaseTaskStore``
            for durable storage.
        work_store: Optional :class:`WorkStore`, such as a
            :class:`JsonFileWorkStore`, so that open work and answers that
            wait for a person survive a restart. It needs a durable
            ``task_store``. See :meth:`A2AServer.resume`.
        peer_retry_attempts: How many times to try discovering each peer
            in the background after startup (default 5). A peer still
            missing after that is tried again when a request needs it.
        peer_retry_delay: Seconds between retry attempts (default 2.0).
        peer_startup_wait: Seconds startup waits for the first discovery
            round before the agent starts serving (default 2.0). Discovery
            carries on in the background, so agents that list each other
            as peers find each other once both are up.
        peer_protocol: A2A version for calls to peers: ``"auto"`` (the
            default since 0.8) to use v1 with peers whose card lists it,
            ``"1.0"`` or ``"0.3"``. See :class:`TacoClient`.
        cors_origins: CORS origins for the server. ``None`` (the default)
            disables CORS middleware entirely.
        enable_monitor: Whether to enable the Agent Monitor UI at
            ``/monitor`` on this agent's port.
        monitor_auth_token: Token the monitor's API and WebSocket require
            (open the UI as ``/monitor/#token=<token>``). Set it whenever
            the agent's port is reachable by anyone but you: the monitor
            shows every request and response payload.
        token_verifier: Require a bearer token on inbound task requests
            (see :mod:`taco.auth`); forwarded to :class:`A2AServer`.
            Outbound peer calls take their own credentials through
            ``headers=`` — never forward the caller's token.
        require_task_scope: With ``token_verifier``, require the
            ``taco:task:<taskType>`` scope (default ``True``).
        check_input_types: Refuse files of a media type the card does not
            list (``default_input_modes``). On by default.
        share_cancel_report: When a task is canceled, tell the caller the
            name and outcome of every agent it had asked (see
            :class:`A2AServer`). Only for agents that your own company alone
            can call.
        require_project_scope: With ``token_verifier``, require the token
            to cover the request data's ``projectId``. Defaults to the
            card's ``x-construction.security.projectScoped``.
    """

    def __init__(
        self,
        agent_card: ConstructionAgentCard,
        *,
        task_store: TaskStore | None = None,
        work_store: WorkStore | None = None,
        peers: list[str] | str | None = None,
        peer_retry_attempts: int = 5,
        peer_retry_delay: float = 2.0,
        peer_startup_wait: float = 2.0,
        peer_protocol: str = "auto",
        cors_origins: list[str] | None = None,
        enable_monitor: bool = False,
        monitor_auth_token: str | None = None,
        token_verifier: TokenVerifier | None = None,
        require_task_scope: bool = True,
        require_project_scope: bool | None = None,
        share_cancel_report: bool = False,
        check_input_types: bool = True,
    ) -> None:
        if peer_protocol not in ("auto", "1.0", "0.3"):
            raise ValueError(f"peer_protocol must be one of auto, 1.0, 0.3, not {peer_protocol!r}")
        self._peer_protocol = peer_protocol
        self._card = agent_card
        self._server = A2AServer(
            agent_card.to_a2a(),
            task_store=task_store,
            work_store=work_store,
            cors_origins=cors_origins,
            enable_monitor=enable_monitor,
            monitor_auth_token=monitor_auth_token,
            token_verifier=token_verifier,
            require_task_scope=require_task_scope,
            require_project_scope=require_project_scope,
            share_cancel_report=share_cancel_report,
            check_input_types=check_input_types,
        )

        # Peer communication (lazy imports to avoid requiring [client] extra)
        self._registry: AgentRegistry | None = None
        self._client_cls: type[TacoClient] | None = None
        self._client_pool: dict[str, TacoClient] = {}
        self._peer_urls: list[str] = []
        self._peer_retry_attempts = peer_retry_attempts
        self._peer_retry_delay = peer_retry_delay
        self._peer_startup_wait = peer_startup_wait
        self._pending_peers: set[str] = set()
        self._discovery_task: asyncio.Task[None] | None = None
        self._has_monitor = enable_monitor

        if peers is not None:
            from .client import TacoClient as _TacoClient  # noqa: F811
            from .registry import AgentRegistry as _AgentRegistry

            self._client_cls = _TacoClient
            self._peer_urls = self._load_peers(peers)
            self._pending_peers = set(self._peer_urls)
            self._registry = _AgentRegistry()
            self._server._executor.client_for = self._get_or_create_client
            self._server._executor.peers_known = self._looked_for_peers
            self._server._resume_on_start = False  # done below, once it looks for peers

            # Instrument registry for the monitor
            if self._has_monitor:
                from .monitor import _instrument_registry

                # Report into this agent's own monitor log, not a shared one.
                _instrument_registry(self._registry, self._server.monitor_event_bus)

            # Attach lifespan for peer discovery and cleanup
            existing_lifespan = self._server.app.router.lifespan_context

            @asynccontextmanager
            async def _lifespan(app: Any) -> AsyncIterator[None]:
                async with existing_lifespan(app):
                    # Discovery runs in the background: if startup waited
                    # for it, two agents that list each other would each
                    # wait for the other to start serving, and neither would.
                    self._discovery_task = asyncio.create_task(self._discover_peers())
                    await self._server.resume()
                    await asyncio.wait({self._discovery_task}, timeout=self._peer_startup_wait)
                    keep_looking = asyncio.create_task(self._keep_looking_for_peers())
                    try:
                        yield
                    finally:
                        for job in (keep_looking, self._discovery_task):
                            job.cancel()
                            with contextlib.suppress(asyncio.CancelledError):
                                await job
                        # Before the connections close, or handlers would
                        # take that for the other agents' answer.
                        await self._server.pause()
                        await self.close()

            self._server.app.router.lifespan_context = _lifespan

    # ------------------------------------------------------------------
    # Public properties
    # ------------------------------------------------------------------

    @property
    def app(self):
        """The underlying ASGI/FastAPI application (for uvicorn)."""
        return self._server.app

    @property
    def agent_card(self) -> ConstructionAgentCard:
        """The construction agent card for this agent."""
        return self._card

    @property
    def server(self) -> A2AServer:
        """The underlying A2AServer (inbound only)."""
        return self._server

    @property
    def registry(self) -> AgentRegistry | None:
        """The peer agent registry, or ``None`` if peers not configured."""
        return self._registry

    @property
    def missing_peers(self) -> list[str]:
        """The addresses in ``peers=`` that have not answered yet.

        :meth:`find_peers` cannot list these: what they do is not known.
        The agent keeps trying them while it runs.
        """
        return [url for url in self._peer_urls if url in self._pending_peers]

    async def discover_peers(self) -> list[str]:
        """Look once for the peers not found yet, and return those still missing.

        A served agent does this by itself. A script that only asks others
        calls it before :meth:`find_peers`, which finds nobody otherwise.
        """
        await self._discover_pending_once()
        return self.missing_peers

    # ------------------------------------------------------------------
    # Delegated handler registration
    # ------------------------------------------------------------------

    def register_handler(
        self, task_type: str, handler: TaskHandler, *, run_again: bool = False
    ) -> None:
        """Register an async handler for a TACO task type.

        Delegates to :meth:`A2AServer.register_handler`.
        """
        self._server.register_handler(task_type, handler, run_again=run_again)

    def register_streaming_handler(
        self,
        task_type: str,
        handler: StreamingTaskHandler,
    ) -> None:
        """Register a streaming handler for a TACO task type.

        Delegates to :meth:`A2AServer.register_streaming_handler`.
        """
        self._server.register_streaming_handler(task_type, handler)

    # ------------------------------------------------------------------
    # Peer communication
    # ------------------------------------------------------------------

    async def send_to_peer(
        self,
        task_type: str,
        input_data: dict[str, Any],
        *,
        context_id: str | None = None,
        reference_task_ids: list[str] | None = None,
        return_immediately: bool = False,
        headers: dict[str, str] | None = None,
    ) -> Task:
        """Send a message to the first peer agent that handles *task_type*.

        The request is not part of a job: it carries no limits, and canceling
        your task does not cancel it. "First" is the order of ``peers=``; use :meth:`find_peers` and
        :meth:`fan_out` to choose or to ask several. Looks up the peer by
        skill ID/tag match, gets or creates a pooled
        :class:`TacoClient`, and calls ``send_message()``. When
        ``return_immediately`` is ``True``, the peer returns the Task as
        soon as it accepts the message rather than waiting for the
        terminal state — useful for long-running estimates and
        schedules where the caller plans to poll or watch via the
        Monitor UI.

        ``reference_task_ids`` (A2A v1) links this outbound call to prior
        tasks — natural fit for RFI → response or proposal → approval
        construction workflows.

        Returns:
            The resulting :class:`Task` with artifacts (or just the
            accepted task object when ``return_immediately`` is True).

        Raises:
            ValueError: No peers configured or no peer has the skill.
        """
        peer_url = await self._peer_url_for(task_type)
        client = self._get_or_create_client(peer_url)
        return await client.send_message(
            task_type,
            input_data,
            context_id=context_id,
            reference_task_ids=reference_task_ids,
            return_immediately=return_immediately,
            headers=headers,
        )

    async def stream_from_peer(
        self,
        task_type: str,
        input_data: dict[str, Any],
        *,
        context_id: str | None = None,
        reference_task_ids: list[str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Stream a message from whichever peer agent handles *task_type*.

        Same lookup logic as :meth:`send_to_peer` but returns an SSE
        event iterator. ``reference_task_ids`` is forwarded onto the
        outbound stream request.

        Raises:
            ValueError: No peers configured or no peer has the skill.
        """
        peer_url = await self._peer_url_for(task_type)
        client = self._get_or_create_client(peer_url)
        async for event in client.stream_message(
            task_type,
            input_data,
            context_id=context_id,
            reference_task_ids=reference_task_ids,
            headers=headers,
        ):
            yield event

    def find_peers(
        self,
        task_type: str,
        *,
        trade: str | None = None,
        csi_division: str | None = None,
        project_type: str | None = None,
    ) -> list[Peer]:
        """Every discovered peer that handles *task_type*, in the order of ``peers=``.

        :meth:`send_to_peer` asks the first match. Use this to choose yourself
        or to ask all of them with :meth:`fan_out`. Only the card's structured
        fields are compared, never its name or description: that text is
        written by the other company.

        A peer that has not answered yet is not in the list, whatever it does.
        Check :attr:`missing_peers` when everybody has to be asked. In a script
        that does not serve the agent, call :meth:`discover_peers` first.
        """
        if self._pending_peers:
            logger.warning("Not found yet, so not listed: %s", ", ".join(self.missing_peers))
        found = []
        for url, card in self._peers_by_skill(task_type):
            ext = get_construction_ext(card)
            if trade is not None and (ext is None or ext.trade != trade):
                continue
            if csi_division is not None and (ext is None or csi_division not in ext.csi_divisions):
                continue
            if project_type is not None and (ext is None or project_type not in ext.project_types):
                continue
            found.append(Peer(url, card))
        return found

    async def fan_out(
        self,
        asks: Sequence[Ask],
        *,
        need: int | None = None,
        deadline: float | Deadline | None = None,
        basis: Basis | None = None,
        hop: Hop = "delegated",
        max_depth: int = DEFAULT_MAX_DEPTH,
    ) -> FanOutResult:
        """Ask several agents at once and say exactly what came back.

        Inside a handler, the requests become part of that handler's job: they
        inherit its limits, and canceling the task cancels them too.

        Args:
            asks: One :class:`~taco.Ask` per request, each with its own
                credentials in ``headers``. Never send your caller's token.
            need: Stop once this many usable answers are in and cancel the
                rest. By default, wait for all.
            deadline: Seconds from now. Agents that have not answered by then
                are canceled and listed as ``late``. A job's own deadline
                applies when it is earlier. Pass a :class:`~taco.Deadline` to
                be able to give them more time while they work.
            basis: The document revisions to work from, such as
                ``{"M-201": "4"}``. Pass a function to have answers checked
                against the revisions that are current when they arrive;
                outdated ones are listed as ``out-of-date``.
            hop: ``"delegated"`` when the agents work on your behalf, inside
                your limits. ``"subcontracted"`` when they are another company
                working in its own name: they get a reference, the deadline
                and the revisions, not your task ids or budget.
            max_depth: How many times the job may be passed on.

        Returns:
            One reply per ask. Check ``complete`` before relying on it: it is
            false when someone who was asked is missing, or nobody was asked.
            Peers that were never found are in ``missing_peers`` instead.

        Raises:
            JobLimitError: The job may not be passed on again, or the budgets
                in *asks* exceed this job's own.
        """
        return await _fan_out(
            self,
            asks,
            need=need,
            deadline=deadline,
            basis=basis,
            hop=hop,
            max_depth=max_depth,
        )

    async def coordinate(
        self,
        questions: Questions | SharedWork,
        *,
        check: Check | None = None,
        deadline: float | Deadline | None = None,
        round_deadline: float | None = None,
        max_rounds: int = DEFAULT_MAX_ROUNDS,
        basis: Basis | None = None,
        hop: Hop = "delegated",
        max_depth: int = DEFAULT_MAX_DEPTH,
    ) -> Coordination:
        """Ask agents in rounds until their answers fit together.

        Use it when one agent's answer changes what another has to be asked.
        Each round asks everyone whose question changed, all at once, with
        :meth:`fan_out`. It ends when no question changes.

        An agent that fails or is late is not asked again while its question
        and the revisions stay the same. Meanwhile *questions* keeps seeing its
        last usable answer. It is not told who failed; the result is.

        Set a ``deadline`` or a ``round_deadline``. Without one, a silent
        agent, or a person who never approves, holds a round open for good.

        Args:
            questions: Gets the usable answers so far (none at first) and
                returns every question that should stand now, also the ones
                already asked. Leaving an agent out withdraws its question and
                drops its answer. It may be called more than once per round,
                and an error in it ends the job. Build the same question the same way every
                time, with lists in a fixed order: any difference counts as a
                change and costs another request.
                Pass a :class:`~taco.SharedWork` instead to have everyone asked
                about work that nobody takes.
            check: Called with each new answer. If it raises, that agent counts
                as ``failed`` and the others go on. Answers come from other
                companies, so check here what *questions* relies on.
            deadline: Seconds for all rounds together. A job's own deadline
                applies when it is earlier. Pass a :class:`~taco.Deadline` to
                be able to move it later.
            round_deadline: Seconds for one round, so that a silent agent
                cannot use up the time of all the others. Moving *deadline*
                later does not make a round longer.
            max_rounds: The most rounds before giving up.
            basis: The document revisions to work from, as in :meth:`fan_out`.
                When a function returns new ones, everyone is asked again.
            hop: As in :meth:`fan_out`.
            max_depth: As in :meth:`fan_out`.

        Returns:
            The last reply to every question that still stood. Check
            ``complete`` before using a total: it is false when the rounds
            stopped early, an agent that was asked is missing, or nobody was
            asked. It cannot know about an agent that a *questions* function
            never asked. With a :class:`~taco.SharedWork` it is also false
            while ``open_needs`` lists work without exactly one taker, but true
            without the agents in ``no_answer``. Peers
            that were never found are in ``missing_peers``.

        Raises:
            JobLimitError: The first round does not fit the job's limits. A
                later one ends the rounds with ``out-of-budget`` instead.
            ValueError: *questions* returned two asks of the same task type
                for one agent.
        """
        return await _coordinate(
            self,
            questions,
            check=check,
            deadline=deadline,
            round_deadline=round_deadline,
            max_rounds=max_rounds,
            basis=basis,
            hop=hop,
            max_depth=max_depth,
        )

    # ------------------------------------------------------------------
    # Approvals
    # ------------------------------------------------------------------

    def pending_approvals(self) -> list[PendingApproval]:
        """Answers waiting for a person. See :func:`taco.request_approval`."""
        return self._server.pending_approvals()

    def approve(self, approval_id: str, *, person: str) -> Approval:
        """Approve a waiting answer. See :meth:`A2AServer.approve`."""
        return self._server.approve(approval_id, person=person)

    def reject(self, approval_id: str, *, person: str, reason: str = "") -> None:
        """Turn a waiting answer down. See :meth:`A2AServer.reject`."""
        self._server.reject(approval_id, person=person, reason=reason)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _load_peers(peers: list[str] | str) -> list[str]:
        """Parse peer URLs from a file path or return the list as-is."""
        if isinstance(peers, list):
            return list(peers)

        # It's a file path — read and parse
        path = peers
        if path.endswith((".yaml", ".yml")):
            try:
                import yaml
            except ImportError:
                raise ImportError(
                    "PyYAML is required to load peers from a YAML file. "
                    "Install with: pip install pyyaml"
                ) from None
            with open(path) as f:
                config = yaml.safe_load(f)
        elif path.endswith(".json"):
            import json

            with open(path) as f:
                config = json.load(f)
        else:
            # Try YAML first, fall back to JSON
            try:
                import yaml

                with open(path) as f:
                    config = yaml.safe_load(f)
            except Exception:
                import json

                with open(path) as f:
                    config = json.load(f)

        agents = config.get("agents", [])
        urls = []
        for entry in agents:
            if isinstance(entry, dict) and "url" in entry:
                urls.append(entry["url"])
            else:
                logger.warning("Skipping malformed peer entry: %s", entry)
        return urls

    async def _peer_url_for(self, task_type: str) -> str:
        """Return the URL of a peer that handles *task_type*.

        Peers that have not been discovered yet are tried once more first.
        Requests go to the URL the peer was discovered at, never to the
        ``url`` its card declares (which may be empty, unreachable from
        here, or any host the peer chooses).

        Raises:
            ValueError: No peers configured or no peer has the skill.
        """
        if self._registry is None:
            raise ValueError(
                "No peers configured. Pass peers=... to TacoAgent() to enable peer communication."
            )
        found = self._find_peer_by_skill(task_type)
        if found is None and self._pending_peers:
            await self._discover_pending_once()
            found = self._find_peer_by_skill(task_type)
        if found is None:
            raise ValueError(f"No peer agent found for task type: {task_type}")
        return found[0]

    def _peers_by_skill(self, task_type: str) -> list[tuple[str, AgentCard]]:
        """Every peer with a skill for *task_type*, with the URL it was found at.

        Matches the skill's x-construction ``taskType``, its ``id`` or its
        ``tags``. The order is that of ``peers=``. The registry's own order is
        whoever answered discovery first, which changes from start to start.
        """
        if self._registry is None:
            return []
        listed = {url.rstrip("/"): n for n, url in enumerate(self._peer_urls)}
        entries = sorted(self._registry.entries(), key=lambda e: listed.get(e[0], len(listed)))
        return [
            (url, card)
            for url, card in entries
            if any(
                (s.x_construction is not None and s.x_construction.task_type == task_type)
                or s.id == task_type
                or task_type in (s.tags or [])
                for s in card.skills
            )
        ]

    def _find_peer_by_skill(self, task_type: str) -> tuple[str, AgentCard] | None:
        """The first peer, in the order of ``peers=``, that handles *task_type*."""
        return next(iter(self._peers_by_skill(task_type)), None)

    def _get_or_create_client(self, agent_url: str) -> TacoClient:
        """Return a pooled TacoClient, creating and instrumenting if needed."""
        if agent_url not in self._client_pool:
            if self._client_cls is None:
                raise ValueError(
                    "This agent cannot ask others: create it with TacoAgent(..., peers=[...]). "
                    "An empty list is enough if you make each Peer yourself."
                )
            client = self._client_cls(agent_url=agent_url, protocol=self._peer_protocol)
            if self._has_monitor:
                from .monitor import _instrument_client

                _instrument_client(client, self._server.monitor_event_bus)
            self._client_pool[agent_url] = client
        return self._client_pool[agent_url]

    async def _discover_peers(self) -> None:
        """Discover all configured peers concurrently, retrying each.

        Started in the background on app startup when peers are configured.
        A peer still missing after its retries stays pending and is tried
        again by :meth:`_peer_url_for` when a request needs it.
        """
        if self._registry is None:
            logger.warning("No registry available — skipping peer discovery")
            return
        pending = sorted(self._pending_peers)
        await asyncio.gather(*(self._discover_with_retries(url) for url in pending))

    async def _looked_for_peers(self) -> None:
        """A handler that starts over right after the start would find nobody."""
        if self._discovery_task is not None:
            await asyncio.wait({self._discovery_task})

    async def _keep_looking_for_peers(self) -> None:
        """Try peers that were down at the start again, until all are found."""
        if self._discovery_task is not None:
            await asyncio.wait({self._discovery_task})
        while self._pending_peers:
            await asyncio.sleep(_LOOK_AGAIN)
            await self._discover_pending_once()

    async def _discover_with_retries(self, url: str) -> None:
        for attempt in range(1, self._peer_retry_attempts + 1):
            try:
                await self._discover_one(url)
                return
            except Exception as e:
                if attempt < self._peer_retry_attempts:
                    logger.warning(
                        "Peer at %s not ready (attempt %d/%d): %s",
                        url,
                        attempt,
                        self._peer_retry_attempts,
                        e,
                    )
                    await asyncio.sleep(self._peer_retry_delay)
                else:
                    logger.error(
                        "Failed to discover peer at %s after %d attempts: %s",
                        url,
                        self._peer_retry_attempts,
                        e,
                    )

    async def _discover_one(self, url: str) -> None:
        assert self._registry is not None
        card = await self._registry.register(url)
        self._pending_peers.discard(url)
        logger.info(
            "Discovered peer: %s at %s (skills: %s)",
            card.name,
            url,
            [s.id for s in card.skills],
        )

    async def _discover_pending_once(self) -> None:
        """Try each still-undiscovered peer once, concurrently."""
        results = await asyncio.gather(
            *(self._discover_one(url) for url in sorted(self._pending_peers)),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, Exception):
                logger.warning("Peer still not reachable: %s", result)

    def _note_job(self, kind: str, **fields: Any) -> None:
        """Record what happened to a shared job, if this agent has a monitor."""
        bus = self._server.monitor_event_bus
        if bus is not None:
            bus.note_job(kind, **fields)

    async def close(self, timeout: float = 5.0) -> None:
        """Finish canceling late agents, then close the connections to peers.

        The server does this when it shuts down. Call it yourself at the end
        of a script that uses :meth:`fan_out` or :meth:`coordinate` without
        serving the agent; otherwise agents that were late may keep working.
        """
        await _finish_background(list(self._client_pool.values()), timeout)
        for url, client in self._client_pool.items():
            try:
                await client.close()
            except Exception:
                logger.warning("Error closing client for %s", url, exc_info=True)
        self._client_pool.clear()
