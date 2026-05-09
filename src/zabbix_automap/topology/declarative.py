"""topology/declarative.py — YAML declarative DSL for simple custom topology rules.

Lets power users add rules in config without writing Python:

    rules:
      - rule: declarative
        name: "ha_pair"
        priority: 150
        match:
          role: "router"
          tag: {ha_pair: "true"}
        action:
          group_by: "tag.ha_pair_id"
          create_container:
            label_template: "HA Pair: ${ha_pair_id}"

This v1 supports: role/tag match, group_by (semantic field, ``tag.X``,
``extras.X``), and create_container with ``string.Template`` label substitution.
More expressive features (multi-tag, link actions, predicate functions) are
deferred to a later DSL revision.
"""

from __future__ import annotations

from string import Template

from pydantic import BaseModel

from zabbix_automap.contracts import EnrichedHost
from zabbix_automap.topology.context import TopologyContext


class DeclarativeMatch(BaseModel):
    """v1 matcher: an optional role and an optional single-pair tag predicate.

    A match clause with both fields requires *both* to hold (logical AND).
    Multi-tag matching is deliberately deferred to keep the v1 surface tiny.
    """

    role: str | None = None
    tag: dict[str, str] | None = None


class DeclarativeCreateContainer(BaseModel):
    """The container-creation half of a declarative action.

    ``label_template`` is a ``string.Template`` string. Available substitution
    variables: ``${group_value}`` (always), and any defined semantic field on
    the matched host (``${location}``, ``${city}``, ``${role}``, ``${segment}``).
    Unknown placeholders are left as literal text via ``safe_substitute``.
    """

    label_template: str


class DeclarativeAction(BaseModel):
    """A v1 action: group matched hosts under a new container."""

    group_by: str
    create_container: DeclarativeCreateContainer


class DeclarativeRuleSpec(BaseModel):
    """User-supplied YAML config for one declarative rule.

    Validated by pydantic at config-load time so that typos / structural
    errors are surfaced before the engine runs.
    """

    name: str
    priority: int
    description: str = ""
    match: DeclarativeMatch
    action: DeclarativeAction


def _matches(host: EnrichedHost, criteria: DeclarativeMatch) -> bool:
    """Return True iff ``host`` satisfies *every* clause in ``criteria``."""
    if criteria.role is not None and (host.role is None or host.role.value != criteria.role):
        return False
    if criteria.tag is not None:
        for key, expected in criteria.tag.items():
            values = host.raw.tags.get(key, [])
            if expected not in values:
                return False
    return True


def _group_value(host: EnrichedHost, group_by: str) -> str | None:
    """Resolve a ``group_by`` selector to a value.

    Supported syntaxes:

    - ``"city"`` / ``"role"`` / ``"location"`` / ``"segment"`` — direct
      semantic-field access.
    - ``"tag.<key>"`` — first value of the tag with that key.
    - ``"extras.<key>"`` — value from the host's ``extras`` dict.

    Returns ``None`` if the field is missing/empty so the caller can skip
    that host.
    """
    if group_by.startswith("tag."):
        key = group_by[len("tag.") :]
        values = host.raw.tags.get(key, [])
        return values[0] if values else None
    if group_by.startswith("extras."):
        key = group_by[len("extras.") :]
        rf = host.extras.get(key)
        if rf is None:
            return None
        return str(rf.value) if rf.value else None
    rf = getattr(host, group_by, None)
    if rf is None:
        return None
    val = getattr(rf, "value", None)
    return str(val) if val else None


def _render_label(template: str, group_value: str, host: EnrichedHost) -> str:
    """Render the label template using ``string.Template.safe_substitute``.

    Available placeholders: ``${group_value}`` plus any defined semantic
    field on ``host`` (``${location}``, ``${city}``, ``${role}``, ``${segment}``).
    Unknown placeholders pass through as literal text.
    """
    mapping: dict[str, str] = {"group_value": group_value}
    for field_name in ("location", "city", "role", "segment"):
        rf = getattr(host, field_name, None)
        if rf is not None and rf.value:
            mapping[field_name] = str(rf.value)
    return Template(template).safe_substitute(mapping)


class DeclarativeRule:
    """A topology rule constructed from a YAML spec rather than Python code.

    Implements the ``TopologyRule`` Protocol so the engine can run it
    indistinguishably from native rules. ``params`` is accepted for protocol
    compliance but ignored — declarative rules are fully self-contained in
    their spec.
    """

    def __init__(self, spec: DeclarativeRuleSpec) -> None:
        self._spec = spec
        self.name: str = spec.name
        self.priority: int = spec.priority
        self.description: str = (
            spec.description if spec.description else f"declarative rule: {spec.name}"
        )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        """Return True if any host matches this rule's predicate."""
        return any(_matches(h, self._spec.match) for h in hosts)

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        """Group matched hosts under a freshly-ensured container per ``group_by`` value."""
        del params  # accepted for protocol compliance; spec is self-contained.
        action = self._spec.action
        for host in ctx.hosts:
            if not _matches(host, self._spec.match):
                continue
            value = _group_value(host, action.group_by)
            if value is None:
                continue
            label = _render_label(action.create_container.label_template, value, host)
            host_node_id = f"host:{host.raw.host_id}"
            host_node = ctx.get_node(host_node_id)
            if host_node is None:
                continue
            current_parent = ctx.parent_of(host_node_id)
            if current_parent is None:
                continue
            new_container = ctx.ensure_container(current_parent.id, label)
            ctx.move_node(host_node_id, new_container.id)


def parse_declarative_rules(yaml_specs: list[dict[str, object]]) -> list[DeclarativeRule]:
    """Parse a list of YAML-loaded dicts into ``DeclarativeRule`` instances.

    Each dict must include ``name``, ``priority``, ``match``, and ``action``;
    pydantic surfaces precise errors on malformed entries.
    """
    return [DeclarativeRule(DeclarativeRuleSpec.model_validate(s)) for s in yaml_specs]
