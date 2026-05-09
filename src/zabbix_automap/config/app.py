"""AppConfig — top-level pydantic schema for the entire application.

Loaded from YAML, validates everything at startup. Pipeline (Task 8.1)
consumes AppConfig to wire all subsystems.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from zabbix_automap.config.enrichment import EnrichmentConfig
from zabbix_automap.config.render_policy import RenderPolicyConfig
from zabbix_automap.config.topology_spec import TopologySpec


class ZabbixSourceConfig(BaseModel):
    """Connection params for the Zabbix monitoring backend.

    ``api_token`` takes priority over ``user``/``password`` when both are
    provided (matches the runtime behaviour of ``ZabbixMonitoringSource``).
    """

    url: str
    api_token: str | None = None
    user: str | None = None
    password: str | None = None


class SourceConfig(BaseModel):
    """Monitoring source backend selection + per-backend connection block.

    Connection details live under a backend-keyed sub-block so different
    monitoring backends (zabbix today, prometheus tomorrow, etc.) can carry
    their own connection schemas without polluting the top-level surface.
    The ``type`` field selects the registry key in ``SOURCES``; the matching
    sub-block (e.g. ``zabbix:`` for ``type: zabbix``) MUST be present.
    """

    type: str = "zabbix"  # registry key in SOURCES
    zabbix: ZabbixSourceConfig | None = None

    @model_validator(mode="after")
    def _require_backend_block(self) -> SourceConfig:
        if self.type == "zabbix" and self.zabbix is None:
            raise ValueError(
                "source.type='zabbix' requires a 'source.zabbix:' block "
                "with at least 'url' and credentials (api_token or "
                "user/password)."
            )
        return self


class RendererConfig(BaseModel):
    """Map renderer backend selection + behavior."""

    type: str = "zabbix_sysmap"  # registry key in RENDERERS
    automap_name_prefix: str = "automap-"
    automap_description_marker: str = "[automap-managed]"


class TopologyRuleConfig(BaseModel):
    """One topology rule entry: which rule to run with which params."""

    rule: str  # registry key in RULES
    params: dict[str, object] = Field(default_factory=dict)
    enabled: bool = True


class RulesConfig(BaseModel):
    """Topology rules to run.

    The TopologyEngine sorts entries by rule.priority at construction time,
    so the order written here is informational only.
    """

    rules: list[TopologyRuleConfig] = Field(default_factory=list)


class OutputConfig(BaseModel):
    """Map-output preferences.

    Three independent toggles:
    - ``per_client_maps``: one map per discovered client (multi-tenant view).
    - ``admin_overview``: one combined map with every host.
    - ``unscoped_map``: a single global "all hosts" map (legacy parity).

    ``unscoped_routing`` selects the EdgeRouter strategy used for the
    unscoped map only (admin always uses ``lane_track``; per-client always
    uses ``gap_fill``).

    ``astar_host_threshold`` controls when admin/unscoped maps switch
    from ``lane_track`` to ``astar`` routing. When the post-enrichment
    leaf-host count exceeds this value, the pipeline picks ``astar`` for
    those scopes. Default 100; tune higher to keep using ``lane_track``
    on larger maps.
    """

    per_client_maps: bool = True
    admin_overview: bool = True
    unscoped_map: bool = False
    unscoped_routing: Literal["lane_track", "gap_fill"] = "lane_track"
    astar_host_threshold: int = Field(
        default=100,
        ge=0,
        description=(
            "Switch admin/unscoped maps from lane_track to astar routing "
            "when leaf host count exceeds this threshold."
        ),
    )


class AppConfig(BaseModel):
    """Top-level application config consumed by Pipeline."""

    source: SourceConfig
    renderer: RendererConfig
    enrichment: EnrichmentConfig = Field(default_factory=EnrichmentConfig)
    topology: RulesConfig = Field(default_factory=RulesConfig)
    # Optional declarative topology spec. Used by the generator and
    # (optionally, in declarative mode) by the topology engine.
    topology_spec: TopologySpec | None = None
    render_policy: RenderPolicyConfig = Field(default_factory=RenderPolicyConfig)
    output: OutputConfig = Field(default_factory=OutputConfig)
