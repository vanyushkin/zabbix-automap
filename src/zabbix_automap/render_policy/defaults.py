"""Default RenderPolicyConfig — preserves current rendering behavior.

Provides ``default_render_policy()`` factory returning a ``RenderPolicyConfig``
with the canonical icon mapping, element rules, and link rules. The actual
default values live as ``Field(default_factory=...)`` factories inside
``zabbix_automap.config.render_policy`` so that pydantic populates them when
``render_policy`` is omitted from YAML or specified as an empty object.
This thin wrapper exists for callers that want a populated config without
going through pydantic.
"""

from __future__ import annotations

from zabbix_automap.config.render_policy import RenderPolicyConfig


def default_render_policy() -> RenderPolicyConfig:
    """Return a RenderPolicyConfig populated with the canonical defaults."""
    return RenderPolicyConfig()
