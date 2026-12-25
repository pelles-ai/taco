"""TACO Agent Card — convenience factories for construction-specific A2A Agent Cards."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from .types import (
    AgentCapabilities,
    AgentCard,
    AgentConstructionExt,
    AgentSkill,
    Certification,
    SecurityExt,
    SkillConstructionExt,
    Trade,
    _models_to_json,
    apply_construction_extension_declaration,
)


class ConstructionSkill:
    """Factory for building an AgentSkill with x-construction pre-populated.

    Example::

        skill = ConstructionSkill(
            id="generate-estimate",
            name="Generate Cost Estimate",
            description="Produces an estimate-v1 from a BOM",
            task_type="estimate",
            input_schema="bom-v1",
            output_schema="estimate-v1",
        )
        agent_skill = skill.to_a2a()
    """

    def __init__(
        self,
        *,
        id: str,
        name: str = "",
        description: str = "",
        task_type: str,
        input_schema: str | None = None,
        output_schema: str,
    ) -> None:
        self.id = id
        self.name = name or id
        self.description = description or f"TACO skill: {id}"
        self.task_type = task_type
        self.input_schema = input_schema
        self.output_schema = output_schema

    def to_a2a(self) -> AgentSkill:
        """Convert to a standard A2A AgentSkill with x-construction extension."""
        return AgentSkill(
            id=self.id,
            name=self.name,
            description=self.description,
            tags=[self.task_type],
            x_construction=SkillConstructionExt(
                task_type=self.task_type,
                input_schema=self.input_schema,
                output_schema=self.output_schema,
            ),
        )


class ConstructionAgentCard:
    """Factory for building an AgentCard with x-construction pre-populated.

    Example::

        card = ConstructionAgentCard(
            name="My Estimating Agent",
            description="Estimates mechanical work",
            url="http://localhost:8001",
            trade="mechanical",
            csi_divisions=["22", "23"],
            skills=[skill],
        )
        agent_card = card.to_a2a()
        card.serve(host="0.0.0.0", port=8001)
    """

    def __init__(
        self,
        *,
        name: str,
        description: str = "",
        url: str = "",
        version: str = "1.0.0",
        trade: Trade,
        csi_divisions: list[str],
        project_types: list[str] | None = None,
        data_formats: dict[str, list[str]] | None = None,
        integrations: list[str] | None = None,
        certifications: list[Certification] | None = None,
        skills: list[ConstructionSkill] | None = None,
        security_schemes: Mapping[str, Mapping[str, Any] | BaseModel] | None = None,
        security: list[dict[str, list[str]]] | None = None,
        construction_security: SecurityExt | None = None,
        default_input_modes: list[str] | None = None,
    ) -> None:
        """Describe a construction agent.

        ``security_schemes`` and ``security`` are the standard A2A fields
        that tell callers how to authenticate (``spec/security.md``), e.g.
        ``{"bearer": {"type": "http", "scheme": "bearer"}}`` and
        ``[{"bearer": ["taco:task:estimate"]}]``. A scheme, or a flow
        inside a scheme dict, can also be one of the models exported by
        ``taco`` (``HTTPAuthSecurityScheme``, ``MutualTLSSecurityScheme``,
        ``OAuth2SecurityScheme``, ``AuthorizationCodeOAuthFlowV1``,
        ``DeviceCodeOAuthFlow``, ...). ``construction_security`` is the TACO
        ``x-construction.security`` block (trust tier, scopes offered,
        project scoping, auth-modality flags).

        ``default_input_modes`` are the media types the agent reads, by
        default only ``application/json``. The server refuses files of any
        other type, so an agent that takes drawings lists
        ``["application/json", "application/pdf"]``.
        """
        self.name = name
        self.description = description or f"TACO agent: {name}"
        self.url = url
        self.version = version
        self.trade = trade
        self.csi_divisions = csi_divisions
        self.project_types = project_types or []
        self.data_formats = data_formats or {}
        self.integrations = integrations or []
        self.certifications = certifications or []
        self.skills = skills or []
        self.security_schemes = security_schemes
        self.security = security
        self.construction_security = construction_security
        self.default_input_modes = default_input_modes or ["application/json"]

    def to_a2a(self) -> AgentCard:
        """Convert to a standard A2A AgentCard with x-construction extension.

        Also declares the formal ``x-construction`` extension URI in
        ``capabilities.extensions[]`` so A2A v1 clients can detect support
        via capability negotiation in addition to reading the inline field.
        """
        card = AgentCard(
            name=self.name,
            description=self.description,
            url=self.url,
            version=self.version,
            default_input_modes=self.default_input_modes,
            default_output_modes=["application/json"],
            capabilities=AgentCapabilities(streaming=False),
            skills=[s.to_a2a() for s in self.skills],
            security_schemes=_models_to_json(self.security_schemes),
            security=self.security,
            x_construction=AgentConstructionExt(
                trade=self.trade,
                csi_divisions=self.csi_divisions,
                project_types=self.project_types,
                data_formats=self.data_formats,
                integrations=self.integrations,
                certifications=self.certifications,
                security=self.construction_security,
            ),
        )
        return apply_construction_extension_declaration(card)

    def serve(self, *, host: str = "0.0.0.0", port: int = 8080) -> None:
        """Start an A2A-compliant server for this agent.

        Requires the ``server`` extra: ``pip install 'taco-agent[server]'``
        """
        try:
            import uvicorn

            from .server import A2AServer
        except ImportError:
            raise ImportError(
                "Server dependencies not installed. Install with: pip install 'taco-agent[server]'"
            ) from None

        card = self.to_a2a()
        if not card.url:
            card.url = f"http://{host}:{port}"
        server = A2AServer(card)
        uvicorn.run(server.app, host=host, port=port)
