# Map Visual Follow-ups Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Address eight visual/semantic gaps in the rendered map so internet
clouds look like clouds, link bandwidth labels appear, server addressing
follows real-world dedicated/colo semantics, internet noise is consolidated to
≤2 clouds per city, dedicated-servers get their own container when count>1,
localnet clouds skip single-host segments, and host status drives Zabbix's
native trigger-icon switching.

**Architecture:** Eight findings split across three layers — contracts +
render policy + renderer (kind-based matching, 4-state icons,
closeness-aware icon resolve), pipeline pre-fetch (router WAN items into
EnrichedHost extras), and four rule changes (rewritten internet_clouds,
gated localnet_placement, new dedicated_servers, new vpn_localnet_links,
new metric_stamping). Layout grows one new `geometry_hint="left-edge"`
value to anchor the per-city `:edge` cloud at the city's leftmost column.

**Tech Stack:** Python 3.11+, pydantic v2, frozen `@dataclass`, pytest +
hypothesis + syrupy + pytest-playwright, ruff, mypy strict (no
suppressions), pylint 10/10.

**Spec:** `docs/superpowers/specs/2026-05-08-map-visual-followups-design.md`

---

## File Structure

| File | Status | Responsibility |
|---|---|---|
| `src/zabbix_automap/contracts/primitives.py` | modify | extend ServerGroupPrimitive |
| `src/zabbix_automap/contracts/render.py` | modify | ElementVisual 4-state fields |
| `src/zabbix_automap/config/render_policy.py` | modify | ElementRule `match_node_metadata_kind`, ElementVisualSpec 4-state |
| `src/zabbix_automap/render_policy/matchers.py` | modify | ElementMatcher.kind |
| `src/zabbix_automap/render_policy/policy.py` | modify | thread kind into matcher; emit 4-state ElementVisual |
| `src/zabbix_automap/render_policy/defaults.py` | modify | kind-based defaults; dedicated_servers container rule |
| `src/zabbix_automap/topology/context.py` | modify | `find_link` helper |
| `src/zabbix_automap/topology/rules/internet_clouds.py` | rewrite | per-city :wan / :edge model |
| `src/zabbix_automap/topology/rules/localnet_placement.py` | modify | ≥2 host threshold |
| `src/zabbix_automap/topology/rules/dedicated_servers.py` | create | container when count>1 |
| `src/zabbix_automap/topology/rules/vpn_localnet_links.py` | create | dashed link to localnet target |
| `src/zabbix_automap/topology/rules/metric_stamping.py` | create | stamp ItemRef on router→:wan link |
| `src/zabbix_automap/topology/rules/__init__.py` | modify | register 3 new rules |
| `src/zabbix_automap/sources/wan_items.py` | create | resolve_wan_item_keys helper |
| `src/zabbix_automap/sources/_testing.py` | modify | FakeMonitoringSource.fetch_items |
| `src/zabbix_automap/pipeline.py` | modify | prefetch wan_items step |
| `src/zabbix_automap/generator/factories/server_group.py` | rewrite | public/private/vpn addressing |
| `src/zabbix_automap/renderers/zabbix_sysmap.py` | modify | closeness-aware icon, 4-state, dashed |
| `src/zabbix_automap/layout/adaptive.py` | modify | left-edge geometry_hint |
| `config.example.yaml` | modify | server_group examples |
| `config.local.yaml` | modify | use new addressing in demo |
| `CLAUDE.md` | modify | server_group block table |
| `docs/architecture.md` | modify | internet model + metric stamping |
| `docs/plugins.md` | modify | kind requirement |
| Tests below mirror sources, full list in tasks. | | |

---

## Phase A — Contracts

### Task A.1: Extend `ServerGroupPrimitive`

**Files:**
- Modify: `src/zabbix_automap/contracts/primitives.py`
- Test: `tests/unit/contracts/test_primitives.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/contracts/test_primitives.py`:

```python
def test_server_group_addressing_default_public() -> None:
    p = ServerGroupPrimitive(count=3)
    assert p.addressing == "public"
    assert p.vpn_localnet is None


def test_server_group_addressing_explicit_private() -> None:
    p = ServerGroupPrimitive(count=2, addressing="private", vpn_localnet="office-net")
    assert p.addressing == "private"
    assert p.vpn_localnet == "office-net"


def test_server_group_addressing_invalid_value_rejected() -> None:
    import pytest
    with pytest.raises(ValueError):
        ServerGroupPrimitive(count=1, addressing="ipv6")  # not in Literal
```

If the file does not exist, create it with the standard imports (mirror an
existing test file in the same directory). Make sure the file already imports
`ServerGroupPrimitive`.

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/contracts/test_primitives.py::test_server_group_addressing_default_public -v`

Expected: FAIL — `AttributeError` or pydantic validation error (field missing).

- [ ] **Step 3: Implement the new fields**

In `src/zabbix_automap/contracts/primitives.py` (currently lines 52-55), replace:

```python
class ServerGroupPrimitive(TopologyPrimitive):
    type: Literal["server_group"] = "server_group"
    count: int
    role: str = "server"
```

with:

```python
class ServerGroupPrimitive(TopologyPrimitive):
    type: Literal["server_group"] = "server_group"
    count: int
    role: str = "server"
    addressing: Literal["public", "private"] = "public"
    vpn_localnet: str | None = None
```

- [ ] **Step 4: Run all three tests to verify they pass**

Run: `.venv/bin/pytest tests/unit/contracts/test_primitives.py -v`

Expected: PASS for the three new tests; existing tests unchanged.

- [ ] **Step 5: Run lint + type check**

Run: `.venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/contracts/`

Expected: no errors.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/contracts/primitives.py tests/unit/contracts/test_primitives.py
git commit -m "feat(contracts): add addressing/vpn_localnet to ServerGroupPrimitive"
```

### Task A.2: ElementMatcher / ElementRule kind matching

**Files:**
- Modify: `src/zabbix_automap/render_policy/matchers.py`
- Modify: `src/zabbix_automap/config/render_policy.py`
- Modify: `src/zabbix_automap/render_policy/policy.py:148-158`
- Test: `tests/unit/render_policy/test_matchers.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/render_policy/test_matchers.py`:

```python
from zabbix_automap.contracts import HierarchyNode, NodeMetadata, NodeType
from zabbix_automap.render_policy.matchers import ElementMatcher


def test_element_matcher_kind_match() -> None:
    node = HierarchyNode(
        id="x", label="foo", node_type=NodeType.INTERNET,
        metadata=NodeMetadata(kind="internet_cloud"),
    )
    matcher = ElementMatcher(kind="internet_cloud")
    assert matcher.matches(node) is True


def test_element_matcher_kind_mismatch() -> None:
    node = HierarchyNode(
        id="x", label="foo", node_type=NodeType.INTERNET,
        metadata=NodeMetadata(kind="localnet_cloud"),
    )
    matcher = ElementMatcher(kind="internet_cloud")
    assert matcher.matches(node) is False


def test_element_matcher_kind_none_means_no_filter() -> None:
    node = HierarchyNode(id="x", label="foo", node_type=NodeType.INTERNET)
    matcher = ElementMatcher(node_type=NodeType.INTERNET)
    assert matcher.matches(node) is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/render_policy/test_matchers.py::test_element_matcher_kind_match -v`

Expected: FAIL — `TypeError: __init__() got an unexpected keyword argument 'kind'`.

- [ ] **Step 3: Add `kind` field to ElementMatcher**

In `src/zabbix_automap/render_policy/matchers.py:20-47` replace `ElementMatcher` with:

```python
@dataclass(frozen=True)
class ElementMatcher:
    """Matches a HierarchyNode by node_type, role, kind, and/or tag."""

    node_type: NodeType | None = None
    role: str | None = None
    kind: str | None = None
    tag_key: str | None = None
    tag_value: str | None = None

    def matches(self, node: HierarchyNode) -> bool:
        if self.node_type is not None and node.node_type != self.node_type:
            return False
        if self.role is not None:
            host = node.metadata.host
            if host is None or host.role is None or host.role.value != self.role:
                return False
        if self.kind is not None and node.metadata.kind != self.kind:
            return False
        if self.tag_key is not None:
            host = node.metadata.host
            if host is None:
                return False
            values = host.raw.tags.get(self.tag_key, [])
            if self.tag_value is not None:
                if self.tag_value not in values:
                    return False
            else:
                if not values:
                    return False
        return True
```

- [ ] **Step 4: Add `match_node_metadata_kind` to ElementRule**

In `src/zabbix_automap/config/render_policy.py:26-34` replace `ElementRule` with:

```python
class ElementRule(BaseModel):
    """Match-then-style rule for an element."""

    name: str
    match_node_type: NodeType | None = None
    match_role: str | None = None
    match_node_metadata_kind: str | None = None
    match_tag_key: str | None = None
    match_tag_value: str | None = None
    visual: ElementVisualSpec
```

- [ ] **Step 5: Thread `kind` through `_find_element_rule`**

In `src/zabbix_automap/render_policy/policy.py:148-158` replace `_find_element_rule`:

```python
    def _find_element_rule(self, node: HierarchyNode) -> ElementRule | None:
        for rule in self._config.element_rules:
            matcher = ElementMatcher(
                node_type=rule.match_node_type,
                role=rule.match_role,
                kind=rule.match_node_metadata_kind,
                tag_key=rule.match_tag_key,
                tag_value=rule.match_tag_value,
            )
            if matcher.matches(node):
                return rule
        return None
```

- [ ] **Step 6: Run all matcher tests + lint + type**

Run: `.venv/bin/pytest tests/unit/render_policy/ -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/render_policy/`

Expected: PASS, no lint/type errors.

- [ ] **Step 7: Commit**

```bash
git add src/zabbix_automap/render_policy/matchers.py src/zabbix_automap/render_policy/policy.py src/zabbix_automap/config/render_policy.py tests/unit/render_policy/test_matchers.py
git commit -m "feat(render-policy): add kind-based ElementMatcher (NodeMetadata.kind)"
```

### Task A.3: ElementVisual 4-state icon fields

**Files:**
- Modify: `src/zabbix_automap/contracts/render.py:11-16`
- Modify: `src/zabbix_automap/config/render_policy.py:17-23`
- Modify: `src/zabbix_automap/render_policy/policy.py:78-95`
- Test: `tests/unit/contracts/test_render.py`
- Test: `tests/unit/render_policy/test_4state_icons.py` (create)

- [ ] **Step 1: Write the failing test for ElementVisual fields**

Append to (or create) `tests/unit/contracts/test_render.py`:

```python
from zabbix_automap.contracts.render import ElementVisual


def test_element_visual_default_4state_fields_are_none() -> None:
    v = ElementVisual(icon_id="Server", label_text="x")
    assert v.icon_off is None
    assert v.icon_disabled is None
    assert v.icon_maintenance is None


def test_element_visual_4state_overrides_set() -> None:
    v = ElementVisual(
        icon_id="Server",
        label_text="x",
        icon_off="Server_off",
        icon_disabled="Server_disabled",
        icon_maintenance="Server_maintenance",
    )
    assert v.icon_off == "Server_off"
    assert v.icon_disabled == "Server_disabled"
    assert v.icon_maintenance == "Server_maintenance"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/contracts/test_render.py::test_element_visual_default_4state_fields_are_none -v`

Expected: FAIL — `TypeError: __init__() got an unexpected keyword argument 'icon_off'`.

- [ ] **Step 3: Add the four new optional fields to ElementVisual**

In `src/zabbix_automap/contracts/render.py:11-16` replace `ElementVisual`:

```python
@dataclass(frozen=True)
class ElementVisual:
    icon_id: str
    label_text: str
    background_color: str | None = None
    border_color: str | None = None
    icon_off: str | None = None
    icon_disabled: str | None = None
    icon_maintenance: str | None = None
```

- [ ] **Step 4: Mirror the new fields in ElementVisualSpec**

In `src/zabbix_automap/config/render_policy.py:17-23` replace `ElementVisualSpec`:

```python
class ElementVisualSpec(BaseModel):
    """Visual rule for a HierarchyNode that matches the rule's matcher."""

    icon_id: str | None = None
    label_template: str = "${label}"
    background_color: str | None = None
    border_color: str | None = None
    icon_off: str | None = None
    icon_disabled: str | None = None
    icon_maintenance: str | None = None
```

- [ ] **Step 5: Pass overrides through `_element_visual`**

In `src/zabbix_automap/render_policy/policy.py:78-95` replace `_element_visual`:

```python
    def _element_visual(self, node: HierarchyNode) -> ElementVisual:
        rule = self._find_element_rule(node)
        ctx = self._element_context(node)

        if rule is not None:
            label = render_label(rule.visual.label_template, ctx)
            icon_id = rule.visual.icon_id or self._icon_id(node)
            return ElementVisual(
                icon_id=icon_id,
                label_text=label,
                background_color=rule.visual.background_color,
                border_color=rule.visual.border_color,
                icon_off=rule.visual.icon_off,
                icon_disabled=rule.visual.icon_disabled,
                icon_maintenance=rule.visual.icon_maintenance,
            )

        return ElementVisual(
            icon_id=self._icon_id(node),
            label_text=render_label(self._config.default_label_template, ctx),
        )
```

- [ ] **Step 6: Add a policy-level test for state passthrough**

Create `tests/unit/render_policy/test_4state_icons.py`:

```python
"""ElementVisual 4-state passthrough — RenderPolicy honours rule overrides."""

from __future__ import annotations

from zabbix_automap.config.render_policy import (
    ElementRule,
    ElementVisualSpec,
    RenderPolicyConfig,
)
from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LayoutResult,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.render_policy.policy import RenderPolicy


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=False,
        supports_explicit_layout=True,
    )


def test_render_policy_passes_4state_icons() -> None:
    cfg = RenderPolicyConfig(
        element_rules=[
            ElementRule(
                name="r",
                match_node_metadata_kind="internet_cloud",
                visual=ElementVisualSpec(
                    icon_id="Cloud",
                    icon_disabled="Cloud_red",
                    icon_maintenance="Cloud_grey",
                ),
            ),
        ],
    )
    cloud = HierarchyNode(
        id="c", label="Internet", node_type=NodeType.INTERNET,
        metadata=NodeMetadata(kind="internet_cloud"),
        geometry=Geometry(x=0, y=0, width=48, height=48),
    )
    root = HierarchyNode(
        id="root", label="root", node_type=NodeType.CONTAINER,
        children=[cloud],
        geometry=Geometry(x=0, y=0, width=200, height=200),
    )
    layout = LayoutResult(
        tree=TopologyTree(root=root, links=[]),
        canvas=Geometry(x=0, y=0, width=200, height=200),
        icon_size=48, scale=1.0,
    )

    plan = RenderPolicy(cfg, capabilities=_caps()).build_plan(layout, map_name="m")
    visual = plan.element_visuals["c"]
    assert visual.icon_id == "Cloud"
    assert visual.icon_disabled == "Cloud_red"
    assert visual.icon_maintenance == "Cloud_grey"
    assert visual.icon_off is None  # not overridden
```

- [ ] **Step 7: Run tests + lint + type**

Run: `.venv/bin/pytest tests/unit/contracts/test_render.py tests/unit/render_policy/test_4state_icons.py -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/contracts/ src/zabbix_automap/render_policy/`

Expected: PASS, no errors.

- [ ] **Step 8: Commit**

```bash
git add src/zabbix_automap/contracts/render.py src/zabbix_automap/config/render_policy.py src/zabbix_automap/render_policy/policy.py tests/unit/contracts/test_render.py tests/unit/render_policy/test_4state_icons.py
git commit -m "feat(contracts): add 4-state icon fields to ElementVisual + spec"
```

### Task A.4: TopologyContext.find_link helper

**Files:**
- Modify: `src/zabbix_automap/topology/context.py:204-223` (after `add_link`)
- Test: `tests/unit/topology/test_context.py`

- [ ] **Step 1: Write the failing test**

Append to (or create) `tests/unit/topology/test_context.py`:

```python
from zabbix_automap.contracts import (
    HierarchyNode,
    LabelPlacement,
    NodeType,
    TopologyTree,
)
from zabbix_automap.topology.context import TopologyContext


def _ctx_with_two_nodes() -> TopologyContext:
    a = HierarchyNode(id="a", label="A", node_type=NodeType.HOST)
    b = HierarchyNode(id="b", label="B", node_type=NodeType.INTERNET)
    root = HierarchyNode(
        id="root", label="root", node_type=NodeType.CONTAINER, children=[a, b]
    )
    return TopologyContext(hosts=[], tree=TopologyTree(root=root, links=[]))


def test_find_link_returns_existing_link() -> None:
    ctx = _ctx_with_two_nodes()
    ctx.add_link("a", "b", label_placement=LabelPlacement.LINK_LINE)
    link = ctx.find_link("a", "b")
    assert link is not None
    assert link.source_id == "a"
    assert link.target_id == "b"


def test_find_link_returns_none_when_missing() -> None:
    ctx = _ctx_with_two_nodes()
    assert ctx.find_link("a", "b") is None


def test_find_link_directional() -> None:
    ctx = _ctx_with_two_nodes()
    ctx.add_link("a", "b")
    assert ctx.find_link("a", "b") is not None
    assert ctx.find_link("b", "a") is None  # links are directional
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/topology/test_context.py::test_find_link_returns_existing_link -v`

Expected: FAIL — `AttributeError: ... find_link`.

- [ ] **Step 3: Add `find_link` to TopologyContext**

In `src/zabbix_automap/topology/context.py`, immediately after the `add_link`
method body (after line 223), add:

```python
    def find_link(self, source_id: str, target_id: str) -> "TopologyLink | None":
        """Return the first link matching ``(source_id, target_id)`` or None.

        Directional: ``find_link(a, b)`` does not match ``(b, a)``.
        Linear scan over ``tree.links``; acceptable at current cardinalities
        (low hundreds of links per map). Index it later if profiling shows
        hotspots.
        """
        for link in self.tree.links:
            if link.source_id == source_id and link.target_id == target_id:
                return link
        return None
```

(The `TopologyLink` import is already present near the top of the file.)

- [ ] **Step 4: Run tests + lint + type**

Run: `.venv/bin/pytest tests/unit/topology/test_context.py -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/topology/`

Expected: PASS, no errors.

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/topology/context.py tests/unit/topology/test_context.py
git commit -m "feat(topology): TopologyContext.find_link helper for rules that mutate links"
```

---

## Phase B — Generator (server_group factory rewrite)

### Task B.1: Public IP allocator (TEST-NET-3)

**Files:**
- Create: `src/zabbix_automap/generator/factories/_ip_alloc.py`
- Test: `tests/unit/generator/factories/test_ip_alloc.py`

- [ ] **Step 1: Write the failing test**

Create `tests/unit/generator/factories/test_ip_alloc.py`:

```python
"""Deterministic IP allocator: TEST-NET-3 for public, RFC 1918 for private."""

from __future__ import annotations

from zabbix_automap.generator.factories._ip_alloc import (
    private_ip,
    public_ip,
)


def test_public_ip_in_test_net_3() -> None:
    ip = public_ip(group_index=0, host_index=0)
    assert ip.startswith("203.0.113.")


def test_public_ip_deterministic_per_group_and_host() -> None:
    a = public_ip(group_index=2, host_index=3)
    b = public_ip(group_index=2, host_index=3)
    assert a == b


def test_public_ip_unique_within_one_group_run() -> None:
    seen = {public_ip(group_index=1, host_index=i) for i in range(8)}
    assert len(seen) == 8


def test_public_ip_groups_do_not_collide_within_first_16() -> None:
    g0 = {public_ip(group_index=0, host_index=i) for i in range(16)}
    g1 = {public_ip(group_index=1, host_index=i) for i in range(16)}
    assert g0.isdisjoint(g1)


def test_private_ip_is_legacy_layout() -> None:
    assert private_ip(host_index=0) == "10.99.99.1"
    assert private_ip(host_index=4) == "10.99.99.5"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/generator/factories/test_ip_alloc.py -v`

Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement the allocator**

Create `src/zabbix_automap/generator/factories/_ip_alloc.py`:

```python
"""Deterministic IP allocators used by generator factories.

``public_ip`` carves the documentation TEST-NET-3 range (203.0.113.0/24,
RFC 5737) into 16-host slots so the first 16 ``server_group`` blocks per
run can each get a non-overlapping /28-style prefix. ``private_ip`` keeps
the legacy 10.99.99.x layout for ``addressing="private"`` rack scenarios.
"""

from __future__ import annotations

_TEST_NET_3_PREFIX = "203.0.113."
_TEST_NET_3_SLOT_SIZE = 16  # hosts per group within the /24


def public_ip(group_index: int, host_index: int) -> str:
    """Return a deterministic TEST-NET-3 IP for the (group, host) pair.

    Layout: ``203.0.113.{group_index * 16 + host_index + 1}``. Up to 16
    groups (indices 0-15) of 16 hosts each share the /24 cleanly. Larger
    counts are mathematically still unique within a run but begin to
    overlap once ``group_index * 16 + host_index + 1`` exceeds 254.
    Callers requiring more space should switch addressing="private".
    """
    octet = group_index * _TEST_NET_3_SLOT_SIZE + host_index + 1
    return f"{_TEST_NET_3_PREFIX}{octet}"


def private_ip(host_index: int) -> str:
    """Return the legacy 10.99.99.{i+1} address for the rack scenario."""
    return f"10.99.99.{host_index + 1}"
```

- [ ] **Step 4: Run tests + lint + type**

Run: `.venv/bin/pytest tests/unit/generator/factories/test_ip_alloc.py -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/generator/factories/`

Expected: PASS, no errors.

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/generator/factories/_ip_alloc.py tests/unit/generator/factories/test_ip_alloc.py
git commit -m "feat(generator): deterministic public/private IP allocators"
```

### Task B.2: Rewrite `ServerGroupFactory` for addressing modes + VPN tag

**Files:**
- Modify: `src/zabbix_automap/generator/factories/server_group.py`
- Modify: `src/zabbix_automap/generator/factories/__init__.py` (only if needed for re-exports — usually not)
- Test: `tests/unit/generator/factories/test_server_group.py`

- [ ] **Step 1: Write the failing test for default `addressing="public"`**

Append to (or create) `tests/unit/generator/factories/test_server_group.py`:

```python
"""ServerGroupFactory: public/private addressing, vpn_localnet tag."""

from __future__ import annotations

from zabbix_automap.contracts import ServerGroupPrimitive
from zabbix_automap.generator.factories.server_group import ServerGroupFactory
from zabbix_automap.generator.host_writer import MonitoringHostWriter
from zabbix_automap.generator.factories.base import GeneratorContext


class _RecordingWriter(MonitoringHostWriter):
    def __init__(self) -> None:
        self.created: list[dict] = []
        self._next_host_id = 0
        self._next_group_id = 0

    def ensure_group(self, name: str) -> str:
        self._next_group_id += 1
        return str(self._next_group_id)

    def create_host(self, **kwargs) -> str:
        self._next_host_id += 1
        host_id = str(self._next_host_id)
        self.created.append({"host_id": host_id, **kwargs})
        return host_id


def _ctx() -> GeneratorContext:
    return GeneratorContext(
        writer=_RecordingWriter(),
        location="EU",
        city="Frankfurt",
        client="demo-client",
        tag_prefix="automap.",
    )


def test_server_group_default_public_uses_test_net_3() -> None:
    ctx = _ctx()
    p = ServerGroupPrimitive(count=3, role="app")
    factory = ServerGroupFactory()
    factory.generate(ctx, p)
    ips = [h["ip"] for h in ctx.writer.created]  # type: ignore[attr-defined]
    assert all(ip.startswith("203.0.113.") for ip in ips)


def test_server_group_addressing_private_uses_legacy() -> None:
    ctx = _ctx()
    p = ServerGroupPrimitive(count=2, role="rack", addressing="private")
    ServerGroupFactory().generate(ctx, p)
    ips = [h["ip"] for h in ctx.writer.created]  # type: ignore[attr-defined]
    assert ips == ["10.99.99.1", "10.99.99.2"]


def test_server_group_addressing_tagged_on_each_host() -> None:
    ctx = _ctx()
    p = ServerGroupPrimitive(count=1, role="app", addressing="public")
    ServerGroupFactory().generate(ctx, p)
    tags = ctx.writer.created[0]["tags"]  # type: ignore[index]
    assert tags["automap.addressing"] == ["public"]


def test_server_group_vpn_localnet_tag_set_when_present() -> None:
    ctx = _ctx()
    p = ServerGroupPrimitive(
        count=1, role="app", addressing="public", vpn_localnet="office-net"
    )
    ServerGroupFactory().generate(ctx, p)
    tags = ctx.writer.created[0]["tags"]  # type: ignore[index]
    assert tags["automap.vpn_localnet"] == ["office-net"]


def test_server_group_vpn_localnet_tag_absent_when_unset() -> None:
    ctx = _ctx()
    p = ServerGroupPrimitive(count=1, role="app")
    ServerGroupFactory().generate(ctx, p)
    tags = ctx.writer.created[0]["tags"]  # type: ignore[index]
    assert "automap.vpn_localnet" not in tags


def test_server_group_public_inventory_advertises_test_net_3_subnet() -> None:
    ctx = _ctx()
    p = ServerGroupPrimitive(count=1, role="app", addressing="public")
    ServerGroupFactory().generate(ctx, p)
    inv = ctx.writer.created[0]["inventory"]  # type: ignore[index]
    assert inv["host_networks"] == "203.0.113.0/24"


def test_server_group_private_inventory_advertises_rfc1918_subnet() -> None:
    ctx = _ctx()
    p = ServerGroupPrimitive(count=1, role="app", addressing="private")
    ServerGroupFactory().generate(ctx, p)
    inv = ctx.writer.created[0]["inventory"]  # type: ignore[index]
    assert inv["host_networks"] == "10.99.99.0/24"
```

If `MonitoringHostWriter` cannot be subclassed (it is a Protocol), use the
existing fakes pattern in `tests/unit/generator/` — find one
`Recording*` class already exporting `created`. Run a quick `grep -rn
"class _Recording" tests/unit/generator/` to use the same shape.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest tests/unit/generator/factories/test_server_group.py -v`

Expected: FAIL — IPs are still `10.99.99.x`, no `addressing` tag set.

- [ ] **Step 3: Rewrite the factory**

Replace `src/zabbix_automap/generator/factories/server_group.py` with:

```python
"""ServerGroupFactory — concrete PrimitiveFactory.

Consumes a ``ServerGroupPrimitive`` and creates ``count`` server hosts in
the monitoring system. Honours ``addressing`` (``public`` -> TEST-NET-3,
``private`` -> RFC 1918 ``10.99.99.x``) and propagates the optional
``vpn_localnet`` segment as a ``automap.vpn_localnet`` tag so the builder
side can render the VPN dashed link.
"""

from __future__ import annotations

import itertools

from zabbix_automap.contracts import ServerGroupPrimitive, TopologyPrimitive
from zabbix_automap.generator.factories._ip_alloc import private_ip, public_ip
from zabbix_automap.generator.factories.base import (
    CreatedHost,
    GeneratorContext,
)


def _city_prefix(city: str) -> str:
    return city.lower()[:3]


_PUBLIC_SUBNET = "203.0.113.0/24"
_PRIVATE_SUBNET = "10.99.99.0/24"


class ServerGroupFactory:
    """Generator-side factory for ``ServerGroupPrimitive``."""

    primitive_type: type[TopologyPrimitive] = ServerGroupPrimitive
    _group_counter = itertools.count()

    def generate(self, ctx: GeneratorContext, primitive: TopologyPrimitive) -> list[CreatedHost]:
        if not isinstance(primitive, ServerGroupPrimitive):
            raise TypeError(
                f"ServerGroupFactory expected ServerGroupPrimitive, got {type(primitive).__name__}"
            )

        city3 = _city_prefix(ctx.city)
        group_id = ctx.writer.ensure_group("Servers")
        group_id_tag = f"{primitive.role}-{ctx.city}"
        group_index = next(ServerGroupFactory._group_counter)

        results: list[CreatedHost] = []
        for i in range(primitive.count):
            hostname = f"{primitive.role}-{city3}-{i:02d}"
            if primitive.addressing == "public":
                ip = public_ip(group_index=group_index, host_index=i)
                subnet = _PUBLIC_SUBNET
            else:
                ip = private_ip(host_index=i)
                subnet = _PRIVATE_SUBNET

            inventory = {
                "type": primitive.role,
                "location": ctx.location,
                "site_city": ctx.city,
                "host_networks": subnet,
            }
            macros: dict[str, str] = {"{$LINK_IF}": "eth0"}
            if primitive.addressing == "public":
                macros["{$AUTOMAP_PUBLIC_IF}"] = "eth0"
            if primitive.vpn_localnet is not None:
                macros["{$AUTOMAP_VPN_IF}"] = "tun0"

            tags: dict[str, list[str]] = {
                "automap.primitive": ["server"],
                "automap.group_id": [group_id_tag],
                "automap.addressing": [primitive.addressing],
            }
            if primitive.vpn_localnet is not None:
                tags["automap.vpn_localnet"] = [primitive.vpn_localnet]
            if ctx.client is not None:
                tags["client"] = [ctx.client]

            host_id = ctx.writer.create_host(
                hostname=hostname,
                visible_name=hostname,
                group_ids=[group_id],
                inventory=inventory,
                macros=macros,
                tag_prefix=ctx.tag_prefix,
                ip=ip,
                template_ids=[],
                tags=tags,
            )
            results.append(CreatedHost(host_id=host_id, technical_name=hostname))
        return results
```

- [ ] **Step 4: Run tests + lint + type**

Run: `.venv/bin/pytest tests/unit/generator/factories/test_server_group.py tests/unit/contracts/test_primitives.py -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/generator/`

Expected: PASS, no errors.

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/generator/factories/server_group.py tests/unit/generator/factories/test_server_group.py
git commit -m "feat(generator): server_group public/private addressing + VPN tag"
```

---

## Phase C — Pipeline pre-fetch (router WAN items)

### Task C.1: `resolve_wan_item_keys` helper

**Files:**
- Create: `src/zabbix_automap/sources/wan_items.py`
- Test: `tests/unit/sources/test_wan_items.py`

- [ ] **Step 1: Write the failing test**

Create `tests/unit/sources/test_wan_items.py`:

```python
"""resolve_wan_item_keys: macro overrides template default."""

from __future__ import annotations

from zabbix_automap.contracts import RawHostFacts, ResolvedField
from zabbix_automap.contracts.enriched import EnrichedHost
from zabbix_automap.sources.wan_items import resolve_wan_item_keys


def _enriched(*, role: str, macros: dict[str, str], groups: list[str]) -> EnrichedHost:
    raw = RawHostFacts(
        source="zabbix",
        host_id="1",
        technical_name="t",
        display_name="d",
        interfaces=[],
        inventory={},
        tags={},
        macros=macros,
        groups=groups,
        items=[],
    )
    return EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=ResolvedField(value=role, source="x", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="x", confidence=1.0),
        networks=ResolvedField(value=[], source="x", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="x", confidence=1.0),
    )


def test_macro_overrides_template_default_linux() -> None:
    h = _enriched(
        role="router",
        macros={"{$AUTOMAP_WAN_IF}": "ether2"},
        groups=["Templates/OS"],
    )
    assert resolve_wan_item_keys(h) == ("net.if.in[ether2]", "net.if.out[ether2]")


def test_template_default_linux() -> None:
    h = _enriched(role="router", macros={}, groups=["Templates/OS"])
    assert resolve_wan_item_keys(h) == ("net.if.in[eth0]", "net.if.out[eth0]")


def test_template_default_mikrotik_snmp() -> None:
    h = _enriched(role="router", macros={}, groups=["Templates/MikroTik SNMP"])
    assert resolve_wan_item_keys(h) == (
        "ifHCInOctets[ether1]",
        "ifHCOutOctets[ether1]",
    )


def test_macro_overrides_template_default_mikrotik() -> None:
    h = _enriched(
        role="router",
        macros={"{$AUTOMAP_WAN_IF}": "ether5"},
        groups=["Templates/MikroTik SNMP"],
    )
    assert resolve_wan_item_keys(h) == (
        "ifHCInOctets[ether5]",
        "ifHCOutOctets[ether5]",
    )
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/sources/test_wan_items.py -v`

Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement the helper**

Create `src/zabbix_automap/sources/wan_items.py`:

```python
"""WAN item-key resolver for routers.

Pure function: given an ``EnrichedHost`` known to be a router, decide which
two item keys (in / out octets) the metric_stamping rule should reference
on the router-to-internet:wan link.

Resolution order (first match wins):

1. Host-level macro ``{$AUTOMAP_WAN_IF}``: substitutes into the template-
   default key pattern (``net.if.in[<wan_if>]`` for Linux, ``ifHCInOctets[<wan_if>]``
   for MikroTik SNMP).
2. Template default: Linux -> eth0, MikroTik SNMP -> ether1.
"""

from __future__ import annotations

from zabbix_automap.contracts.enriched import EnrichedHost

_WAN_IF_MACRO = "{$AUTOMAP_WAN_IF}"

_LINUX_DEFAULT_IF = "eth0"
_MIKROTIK_DEFAULT_IF = "ether1"

_MIKROTIK_GROUP_HINT = "MikroTik"


def _is_mikrotik_snmp(host: EnrichedHost) -> bool:
    return any(_MIKROTIK_GROUP_HINT in g for g in host.raw.groups)


def _wan_if(host: EnrichedHost) -> str:
    macro_value = host.raw.macros.get(_WAN_IF_MACRO)
    if macro_value:
        return macro_value
    if _is_mikrotik_snmp(host):
        return _MIKROTIK_DEFAULT_IF
    return _LINUX_DEFAULT_IF


def resolve_wan_item_keys(host: EnrichedHost) -> tuple[str, str]:
    """Return ``(in_key, out_key)`` for this router's WAN interface."""
    wan_if = _wan_if(host)
    if _is_mikrotik_snmp(host):
        return (f"ifHCInOctets[{wan_if}]", f"ifHCOutOctets[{wan_if}]")
    return (f"net.if.in[{wan_if}]", f"net.if.out[{wan_if}]")
```

- [ ] **Step 4: Run tests + lint + type**

Run: `.venv/bin/pytest tests/unit/sources/test_wan_items.py -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/sources/`

Expected: PASS, no errors.

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/sources/wan_items.py tests/unit/sources/test_wan_items.py
git commit -m "feat(sources): resolve_wan_item_keys (macro|template) for routers"
```

### Task C.2: `FakeMonitoringSource.fetch_items` for tests

**Files:**
- Modify: `src/zabbix_automap/sources/_testing.py`
- Test: `tests/unit/sources/test_fake_monitoring_source.py`

- [ ] **Step 1: Read the current FakeMonitoringSource**

Run: `.venv/bin/python -c "import inspect, zabbix_automap.sources._testing as m; print(inspect.getsource(m))"`

Note its constructor signature; in particular whether it currently accepts an
items map. We need to add `items_by_host` if absent.

- [ ] **Step 2: Write the failing test**

Append to (or create) `tests/unit/sources/test_fake_monitoring_source.py`:

```python
from zabbix_automap.contracts import HostItem
from zabbix_automap.sources._testing import FakeMonitoringSource


def test_fetch_items_returns_configured_items_per_host() -> None:
    fake = FakeMonitoringSource(
        hosts=[],
        items_by_host={
            "1": [HostItem(item_id="i1", key="net.if.in[eth0]", units="bps")],
            "2": [HostItem(item_id="i2", key="net.if.in[eth1]", units="bps")],
        },
    )
    out = fake.fetch_items(host_ids=["1", "2"], key_prefixes=["net.if.in"])
    assert {h: [it.key for it in items] for h, items in out.items()} == {
        "1": ["net.if.in[eth0]"],
        "2": ["net.if.in[eth1]"],
    }


def test_fetch_items_filters_by_key_prefix() -> None:
    fake = FakeMonitoringSource(
        hosts=[],
        items_by_host={
            "1": [
                HostItem(item_id="i1", key="net.if.in[eth0]", units="bps"),
                HostItem(item_id="i2", key="cpu.util", units="%"),
            ],
        },
    )
    out = fake.fetch_items(host_ids=["1"], key_prefixes=["net.if.in"])
    assert [it.key for it in out["1"]] == ["net.if.in[eth0]"]


def test_fetch_items_unknown_host_yields_no_entry() -> None:
    fake = FakeMonitoringSource(hosts=[], items_by_host={})
    assert fake.fetch_items(host_ids=["999"], key_prefixes=["net"]) == {}
```

- [ ] **Step 3: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/sources/test_fake_monitoring_source.py -v`

Expected: FAIL — `TypeError: __init__() got an unexpected keyword argument 'items_by_host'` OR a missing `fetch_items` method.

- [ ] **Step 4: Add `items_by_host` and `fetch_items` to FakeMonitoringSource**

Edit `src/zabbix_automap/sources/_testing.py`. Add a dataclass field
`items_by_host: dict[str, list[HostItem]]` defaulting to an empty dict, and
a method:

```python
def fetch_items(
    self, host_ids: list[str], key_prefixes: list[str]
) -> dict[str, list[HostItem]]:
    if not host_ids or not key_prefixes:
        return {}
    result: dict[str, list[HostItem]] = {}
    for host_id in host_ids:
        items = self.items_by_host.get(host_id, [])
        matched = [
            item
            for item in items
            if any(item.key.startswith(prefix) for prefix in key_prefixes)
        ]
        if matched:
            result[host_id] = matched
    return result
```

Also import `HostItem` at the top of the module if not already imported.

- [ ] **Step 5: Run tests + lint + type**

Run: `.venv/bin/pytest tests/unit/sources/test_fake_monitoring_source.py -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/sources/`

Expected: PASS, no errors.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/sources/_testing.py tests/unit/sources/test_fake_monitoring_source.py
git commit -m "feat(sources): FakeMonitoringSource.fetch_items + items_by_host fixture"
```

### Task C.3: Pipeline pre-fetch step

**Files:**
- Modify: `src/zabbix_automap/contracts/enriched.py` (no shape change — only docstring update; skip if undesired)
- Modify: `src/zabbix_automap/pipeline.py:341-375` (`run` method)
- Test: `tests/unit/pipeline/test_prefetch_wan_items.py`

- [ ] **Step 1: Write the failing test**

Create `tests/unit/pipeline/test_prefetch_wan_items.py`:

```python
"""Pipeline.run: routers get extras['wan_items'] before TopologyEngine.build."""

from __future__ import annotations

from zabbix_automap.contracts import HostItem
from zabbix_automap.contracts.enriched import EnrichedHost
from zabbix_automap.pipeline import Pipeline
from zabbix_automap.sources._testing import FakeMonitoringSource

# We import factory helpers from existing pipeline test suites; if not exposed,
# inline-construct AppConfig minimal enough to run the pipeline.
from tests.unit.pipeline.conftest import build_minimal_config, sample_router_facts  # type: ignore[import-not-found]


def test_router_extras_get_wan_items_after_run() -> None:
    facts = sample_router_facts(host_id="100", groups=["Templates/OS"])
    fake = FakeMonitoringSource(
        hosts=[facts],
        items_by_host={
            "100": [
                HostItem(item_id="i1", key="net.if.in[eth0]", units="bps"),
                HostItem(item_id="i2", key="net.if.out[eth0]", units="bps"),
            ],
        },
    )
    captured: list[EnrichedHost] = []

    class _CapturingRenderer:
        def capabilities(self):
            from zabbix_automap.contracts import RendererCapabilities
            return RendererCapabilities(
                supports_nested_maps=False, supports_link_labels=True,
                supports_macros_in_labels=True, max_elements_per_map=None,
                supports_dynamic_metrics=False, supports_explicit_layout=True,
            )

        def render(self, plan):
            captured.extend(
                node.metadata.host
                for node in _walk(plan.layout.tree.root)
                if node.metadata.host is not None
            )
            from zabbix_automap.contracts import RenderedMap
            return RenderedMap(target_id="1", name=plan.descriptor.name, url=None)

        def cleanup(self, marker):
            from zabbix_automap.contracts import CleanupReport
            return CleanupReport(removed_maps=[], skipped_maps=[], errors=[])

    def _walk(n):
        yield n
        for c in n.children:
            yield from _walk(c)

    cfg = build_minimal_config()
    Pipeline(cfg, source=fake, renderer=_CapturingRenderer()).run()

    routers = [h for h in captured if h.role and h.role.value == "router"]
    assert routers, "router host not seen by renderer"
    wan = routers[0].extras.get("wan_items")
    assert wan is not None
    assert len(wan.value) == 2
```

`tests/unit/pipeline/conftest.py` is expected to provide `build_minimal_config`
and `sample_router_facts`. If neither exists, create
`tests/unit/pipeline/conftest.py` with minimal fixtures (the previous Phase
already had similar pipeline tests — copy the conftest pattern from
`tests/unit/pipeline/test_pipeline.py` if present).

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/pipeline/test_prefetch_wan_items.py -v`

Expected: FAIL — `extras["wan_items"]` does not exist.

- [ ] **Step 3: Add prefetch step to Pipeline.run**

In `src/zabbix_automap/pipeline.py:341-375`, replace the body of `run` such
that after `enriched = enricher.enrich(raw)` and before the for-loop on
`_render_targets`, call a new private method `_prefetch_wan_items`:

```python
        raw = source.fetch_hosts(HostQuery())
        enriched = enricher.enrich(raw)
        enriched = self._prefetch_wan_items(enriched, source)
```

Add the new private method (place it just before `_safe_render`):

```python
    @staticmethod
    def _prefetch_wan_items(
        enriched: list[EnrichedHost],
        source: MonitoringSource,
    ) -> list[EnrichedHost]:
        """Fetch WAN items for routers, returning a new list with extras populated.

        Failures (network, unknown items) leave ``extras['wan_items']`` unset
        so ``metric_stamping`` simply skips the link for that router.
        """
        from dataclasses import replace as dc_replace

        from zabbix_automap.contracts import ItemRef, ResolvedField
        from zabbix_automap.sources.wan_items import resolve_wan_item_keys

        router_ids: list[str] = [
            h.raw.host_id for h in enriched
            if h.role is not None and h.role.value == "router"
        ]
        if not router_ids:
            return enriched

        # Gather union of (in, out) key candidates for each router; one batch fetch.
        all_keys: set[str] = set()
        per_router_keys: dict[str, tuple[str, str]] = {}
        for h in enriched:
            if h.role is None or h.role.value != "router":
                continue
            in_key, out_key = resolve_wan_item_keys(h)
            per_router_keys[h.raw.host_id] = (in_key, out_key)
            all_keys.update({in_key, out_key})
        if not all_keys:
            return enriched

        try:
            items_by_host = source.fetch_items(
                host_ids=router_ids, key_prefixes=sorted(all_keys),
            )
        except (APIRequestError, ProcessingError, OSError) as exc:
            logger.warning("WAN item prefetch failed: %s", exc)
            return enriched

        new_enriched: list[EnrichedHost] = []
        for h in enriched:
            in_key, out_key = per_router_keys.get(h.raw.host_id, ("", ""))
            if not in_key:
                new_enriched.append(h)
                continue
            host_items = items_by_host.get(h.raw.host_id, [])
            in_item = next((i for i in host_items if i.key == in_key), None)
            out_item = next((i for i in host_items if i.key == out_key), None)
            if in_item is None or out_item is None:
                new_enriched.append(h)
                continue
            wan_refs = (
                ItemRef(item_id=in_item.item_id, technical_host=h.raw.technical_name, key=in_key),
                ItemRef(item_id=out_item.item_id, technical_host=h.raw.technical_name, key=out_key),
            )
            new_extras: dict[str, ResolvedField[object]] = dict(h.extras)
            new_extras["wan_items"] = ResolvedField[object](
                value=wan_refs,
                source="zabbix.fetch_items",
                confidence=1.0,
                detail=f"prefetch for router {h.raw.host_id}",
            )
            new_enriched.append(dc_replace(h, extras=new_extras))
        return new_enriched
```

Note: `ResolvedField` is generic; the `value` here is a tuple of `ItemRef`,
which mypy accepts since `ResolvedField` is `Generic[T]` and unparameterised
defaults to `object`.

- [ ] **Step 4: Run tests + lint + type**

Run: `.venv/bin/pytest tests/unit/pipeline/ -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/pipeline.py`

Expected: PASS, no errors.

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/pipeline.py tests/unit/pipeline/test_prefetch_wan_items.py
git commit -m "feat(pipeline): prefetch router WAN items into EnrichedHost.extras"
```

---

## Phase D — Topology rules (rewrite + new)

### Task D.1: Localnet placement ≥2 threshold

**Files:**
- Modify: `src/zabbix_automap/topology/rules/localnet_placement.py:48-104`
- Test: `tests/unit/topology/rules/test_localnet_placement.py`

- [ ] **Step 1: Write the failing test**

Append to (or create) `tests/unit/topology/rules/test_localnet_placement.py`:

```python
"""LocalnetPlacementRule: cloud only when subnet has >=2 hosts."""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode, NodeMetadata, NodeType, TopologyTree,
)
from zabbix_automap.contracts.enriched import EnrichedHost, ResolvedField
from zabbix_automap.contracts.facts import RawHostFacts
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.localnet_placement import (
    LocalnetPlacementParams,
    LocalnetPlacementRule,
)


def _vm_host(host_id: str, subnet: str) -> EnrichedHost:
    raw = RawHostFacts(
        source="z", host_id=host_id, technical_name=f"vm-{host_id}",
        display_name=f"vm-{host_id}", interfaces=[], inventory={},
        tags={}, macros={}, groups=[], items=[],
    )
    return EnrichedHost(
        raw=raw, location=None, city=None,
        role=ResolvedField(value="vm", source="x", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="x", confidence=1.0),
        networks=ResolvedField(value=[subnet], source="x", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="x", confidence=1.0),
    )


def _ctx_with_subnet_container(vm_count: int) -> tuple[TopologyContext, str]:
    hosts = [_vm_host(str(i), "10.0.0.0/24") for i in range(vm_count)]
    container = HierarchyNode(
        id="container:1", label="cluster", node_type=NodeType.CONTAINER,
        metadata=NodeMetadata(kind="hypervisor_cluster"),
    )
    for i, h in enumerate(hosts):
        container.children.append(HierarchyNode(
            id=f"host:{i}", label=h.raw.display_name, node_type=NodeType.HOST,
            metadata=NodeMetadata(host=h),
        ))
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[container])
    return TopologyContext(hosts=hosts, tree=TopologyTree(root=root, links=[])), container.id


def test_localnet_cloud_created_for_2_hosts() -> None:
    ctx, container_id = _ctx_with_subnet_container(2)
    LocalnetPlacementRule().execute(ctx, LocalnetPlacementParams())
    nodes = ctx.find_nodes(node_type=NodeType.LOCALNET)
    assert len(nodes) == 1


def test_localnet_cloud_NOT_created_for_1_host() -> None:
    ctx, container_id = _ctx_with_subnet_container(1)
    LocalnetPlacementRule().execute(ctx, LocalnetPlacementParams())
    nodes = ctx.find_nodes(node_type=NodeType.LOCALNET)
    assert nodes == []


def test_localnet_cloud_created_for_3_hosts() -> None:
    ctx, container_id = _ctx_with_subnet_container(3)
    LocalnetPlacementRule().execute(ctx, LocalnetPlacementParams())
    assert len(ctx.find_nodes(node_type=NodeType.LOCALNET)) == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/topology/rules/test_localnet_placement.py::test_localnet_cloud_NOT_created_for_1_host -v`

Expected: FAIL — current rule creates a cloud regardless of count.

- [ ] **Step 3: Add the threshold**

In `src/zabbix_automap/topology/rules/localnet_placement.py:69-78`, replace
the block starting at `if not vms_in_container:` with:

```python
            if len(vms_in_container) < 2:
                continue
```

(The `len < 2` covers both the 0-VM and 1-VM cases.)

- [ ] **Step 4: Run all localnet tests + lint + type**

Run: `.venv/bin/pytest tests/unit/topology/rules/test_localnet_placement.py -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/topology/rules/`

Expected: PASS for all three tests, no errors.

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/topology/rules/localnet_placement.py tests/unit/topology/rules/test_localnet_placement.py
git commit -m "feat(topology): localnet cloud threshold >=2 hosts per subnet"
```

### Task D.2: Rewrite `InternetCloudsRule` for per-city `:wan` / `:edge`

**Files:**
- Rewrite: `src/zabbix_automap/topology/rules/internet_clouds.py`
- Test: `tests/unit/topology/rules/test_internet_clouds.py`

- [ ] **Step 1: Write the failing test**

Replace (or create) `tests/unit/topology/rules/test_internet_clouds.py` with:

```python
"""InternetCloudsRule v2: max two shared clouds per city (:wan, :edge)."""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode, NodeMetadata, NodeType, TopologyTree,
)
from zabbix_automap.contracts.enriched import EnrichedHost, ResolvedField
from zabbix_automap.contracts.facts import RawHostFacts
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.internet_clouds import (
    InternetCloudsParams,
    InternetCloudsRule,
)


def _host(host_id: str, role: str, city: str = "Moscow", *,
          tags: dict[str, list[str]] | None = None,
          extras: dict[str, ResolvedField] | None = None,
          addressing: str | None = None) -> EnrichedHost:
    raw = RawHostFacts(
        source="z", host_id=host_id, technical_name=f"h-{host_id}",
        display_name=f"h-{host_id}", interfaces=[], inventory={},
        tags=tags or {}, macros={}, groups=[], items=[],
    )
    if addressing is not None and tags is not None:
        tags.setdefault("automap.addressing", [addressing])
    return EnrichedHost(
        raw=raw, location=None,
        city=ResolvedField(value=city, source="x", confidence=1.0),
        role=ResolvedField(value=role, source="x", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="x", confidence=1.0),
        networks=ResolvedField(value=[], source="x", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="x", confidence=1.0),
        extras=extras or {},
    )


def _city_tree(city: str, hosts: list[EnrichedHost]) -> tuple[TopologyContext, str]:
    city_container = HierarchyNode(
        id=f"city:{city}", label=city, node_type=NodeType.CONTAINER,
        metadata=NodeMetadata(kind="city"),
    )
    for h in hosts:
        node = HierarchyNode(
            id=f"host:{h.raw.host_id}", label=h.raw.display_name,
            node_type=NodeType.GATEWAY if h.role.value == "router" else NodeType.HOST,
            metadata=NodeMetadata(host=h),
        )
        city_container.children.append(node)
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[city_container])
    return TopologyContext(hosts=hosts, tree=TopologyTree(root=root, links=[])), city_container.id


def test_router_only_city_gets_only_wan_cloud() -> None:
    hosts = [_host("1", role="router")]
    ctx, _ = _city_tree("Moscow", hosts)
    InternetCloudsRule().execute(ctx, InternetCloudsParams())
    clouds = [n for n in ctx.find_nodes(node_type=NodeType.INTERNET)]
    ids = {c.id for c in clouds}
    assert ids == {"internet:Moscow:wan"}


def test_edge_only_city_gets_only_edge_cloud_with_left_edge_hint() -> None:
    hosts = [
        _host("2", role="hypervisor"),
        _host("3", role="server", tags={}, addressing="public"),
    ]
    ctx, _ = _city_tree("Moscow", hosts)
    InternetCloudsRule().execute(ctx, InternetCloudsParams())
    clouds = ctx.find_nodes(node_type=NodeType.INTERNET)
    assert len(clouds) == 1
    edge = clouds[0]
    assert edge.id == "internet:Moscow:edge"
    assert edge.metadata.geometry_hint == "left-edge"


def test_mixed_city_gets_both_clouds_independent() -> None:
    hosts = [
        _host("1", role="router"),
        _host("2", role="hypervisor"),
    ]
    ctx, _ = _city_tree("Moscow", hosts)
    InternetCloudsRule().execute(ctx, InternetCloudsParams())
    clouds = ctx.find_nodes(node_type=NodeType.INTERNET)
    ids = {c.id for c in clouds}
    assert ids == {"internet:Moscow:wan", "internet:Moscow:edge"}
    # No inter-cloud link
    pair_ids = {(link.source_id, link.target_id) for link in ctx.tree.links}
    assert ("internet:Moscow:wan", "internet:Moscow:edge") not in pair_ids
    assert ("internet:Moscow:edge", "internet:Moscow:wan") not in pair_ids


def test_no_per_host_clouds_created_anymore() -> None:
    hosts = [_host("1", role="router"), _host("2", role="hypervisor")]
    ctx, _ = _city_tree("Moscow", hosts)
    InternetCloudsRule().execute(ctx, InternetCloudsParams())
    leftover = [n for n in ctx.find_nodes(node_type=NodeType.INTERNET) if n.id.startswith("internet:host:")]
    assert leftover == []  # regression fence


def test_router_link_uses_link_line_placement() -> None:
    hosts = [_host("1", role="router")]
    ctx, _ = _city_tree("Moscow", hosts)
    InternetCloudsRule().execute(ctx, InternetCloudsParams())
    link = ctx.find_link("host:1", "internet:Moscow:wan")
    assert link is not None
    from zabbix_automap.contracts import LabelPlacement
    assert link.label_placement == LabelPlacement.LINK_LINE


def test_private_server_does_NOT_attach_to_edge() -> None:
    hosts = [_host("9", role="server", tags={}, addressing="private")]
    ctx, _ = _city_tree("Moscow", hosts)
    InternetCloudsRule().execute(ctx, InternetCloudsParams())
    assert ctx.find_nodes(node_type=NodeType.INTERNET) == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/topology/rules/test_internet_clouds.py -v`

Expected: FAIL — current rule creates per-host clouds, none have id pattern `:wan` / `:edge`.

- [ ] **Step 3: Rewrite the rule**

Replace `src/zabbix_automap/topology/rules/internet_clouds.py` with:

```python
"""internet.clouds — per-city consolidated Internet clouds.

Replaces per-host ``internet:<host_id>`` clouds with at most two shared
nodes per city:

- ``internet:<city>:wan``  — terminus for every router in the city; carries
  the bandwidth-labelled link.
- ``internet:<city>:edge`` — terminus for every internet-facing non-router
  host (hypervisors, internet-facing VMs by extras flag, ``addressing=public``
  servers); placed at the city's left edge via ``geometry_hint='left-edge'``.

The two clouds are independent terminals — there is no inter-cloud link.
"""

from __future__ import annotations

from collections.abc import Iterable

from pydantic import BaseModel, Field

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    LabelPlacement,
    NodeMetadata,
    NodeType,
)
from zabbix_automap.contracts.enriched import ResolvedExtras
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class InternetCloudsParams(BaseModel):
    gateway_role: str = "router"
    hypervisor_role: str = "hypervisor"
    server_role: str = "server"
    vm_role: str = "vm"
    internet_facing_extras_key: str = "internet_facing"
    internet_facing_truthy_values: list[str] = Field(
        default_factory=lambda: ["true", "yes", "1"]
    )
    public_addressing_value: str = "public"


def _truthy(value: str, truthy_values: list[str]) -> bool:
    return value.lower() in {v.lower() for v in truthy_values}


def _is_internet_facing_extras(host: EnrichedHost, cfg: InternetCloudsParams) -> bool:
    val = ResolvedExtras(host.extras).as_str(cfg.internet_facing_extras_key)
    return val is not None and _truthy(val, cfg.internet_facing_truthy_values)


def _is_public_server(host: EnrichedHost, cfg: InternetCloudsParams) -> bool:
    if host.role is None or host.role.value != cfg.server_role:
        return False
    addressing = host.raw.tags.get("automap.addressing", [])
    return cfg.public_addressing_value in addressing


def _is_edge_host(host: EnrichedHost, cfg: InternetCloudsParams) -> bool:
    role = host.role.value if host.role else None
    if role == cfg.hypervisor_role:
        return True
    if role == cfg.vm_role and _is_internet_facing_extras(host, cfg):
        return True
    if _is_public_server(host, cfg):
        return True
    return False


def _is_router(host: EnrichedHost, cfg: InternetCloudsParams) -> bool:
    return host.role is not None and host.role.value == cfg.gateway_role


def _hosts_by_city(hosts: Iterable[EnrichedHost]) -> dict[str, list[EnrichedHost]]:
    out: dict[str, list[EnrichedHost]] = {}
    for h in hosts:
        if h.city is None:
            continue
        out.setdefault(h.city.value, []).append(h)
    return out


class InternetCloudsRule:
    name: str = "internet.clouds"
    priority: int = 200
    description: str = (
        "Per-city consolidated Internet clouds: :wan for routers (bandwidth "
        "labelled), :edge for non-router internet-facing hosts (left-anchored)."
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        cfg = InternetCloudsParams()
        return any(_is_router(h, cfg) or _is_edge_host(h, cfg) for h in hosts)

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        cfg = coerce_params(params, InternetCloudsParams, self.name)

        for city, city_hosts in _hosts_by_city(ctx.hosts).items():
            routers = [h for h in city_hosts if _is_router(h, cfg)]
            edges = [h for h in city_hosts if _is_edge_host(h, cfg)]
            if not routers and not edges:
                continue

            # Resolve city container id by walking up from any host node
            city_container_id = self._city_container_id(ctx, city_hosts)
            if city_container_id is None:
                continue

            if routers:
                wan_id = f"internet:{city}:wan"
                if ctx.get_node(wan_id) is None:
                    ctx.add_node(
                        HierarchyNode(
                            id=wan_id, label="Internet",
                            node_type=NodeType.INTERNET,
                            metadata=NodeMetadata(kind="internet_cloud"),
                        ),
                        city_container_id,
                    )
                for r in routers:
                    host_node_id = f"host:{r.raw.host_id}"
                    if ctx.get_node(host_node_id) is None:
                        continue
                    ctx.add_link(
                        source_id=host_node_id, target_id=wan_id,
                        label_placement=LabelPlacement.LINK_LINE,
                    )

            if edges:
                edge_id = f"internet:{city}:edge"
                if ctx.get_node(edge_id) is None:
                    ctx.add_node(
                        HierarchyNode(
                            id=edge_id, label="Internet",
                            node_type=NodeType.INTERNET,
                            metadata=NodeMetadata(
                                kind="internet_cloud",
                                geometry_hint="left-edge",
                            ),
                        ),
                        city_container_id,
                    )
                for e in edges:
                    host_node_id = f"host:{e.raw.host_id}"
                    if ctx.get_node(host_node_id) is None:
                        continue
                    ctx.add_link(
                        source_id=host_node_id, target_id=edge_id,
                        label_placement=LabelPlacement.NODE,
                    )

    def _city_container_id(
        self, ctx: TopologyContext, city_hosts: list[EnrichedHost]
    ) -> str | None:
        for h in city_hosts:
            host_node_id = f"host:{h.raw.host_id}"
            host_node = ctx.get_node(host_node_id)
            if host_node is None:
                continue
            cur = ctx.parent_of(host_node_id)
            while cur is not None:
                if cur.metadata.kind == "city":
                    return cur.id
                cur = ctx.parent_of(cur.id)
        return None
```

- [ ] **Step 4: Run all internet_clouds tests + lint + type**

Run: `.venv/bin/pytest tests/unit/topology/rules/test_internet_clouds.py -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/topology/rules/`

Expected: PASS, no errors.

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/topology/rules/internet_clouds.py tests/unit/topology/rules/test_internet_clouds.py
git commit -m "refactor(topology): per-city :wan / :edge consolidated internet clouds"
```

### Task D.3: New rule `dedicated_servers`

**Files:**
- Create: `src/zabbix_automap/topology/rules/dedicated_servers.py`
- Modify: `src/zabbix_automap/topology/rules/__init__.py` (registration)
- Test: `tests/unit/topology/rules/test_dedicated_servers.py`

- [ ] **Step 1: Write the failing test**

Create `tests/unit/topology/rules/test_dedicated_servers.py`:

```python
"""DedicatedServersRule: container only when group has >1 server."""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode, NodeMetadata, NodeType, TopologyTree,
)
from zabbix_automap.contracts.enriched import EnrichedHost, ResolvedField
from zabbix_automap.contracts.facts import RawHostFacts
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.dedicated_servers import (
    DedicatedServersParams,
    DedicatedServersRule,
)


def _server(host_id: str, role: str = "server", city: str = "Moscow",
            addressing: str = "public") -> EnrichedHost:
    raw = RawHostFacts(
        source="z", host_id=host_id, technical_name=f"srv-{host_id}",
        display_name=f"srv-{host_id}", interfaces=[], inventory={},
        tags={"automap.primitive": ["server"], "automap.addressing": [addressing]},
        macros={}, groups=[], items=[],
    )
    return EnrichedHost(
        raw=raw, location=None,
        city=ResolvedField(value=city, source="x", confidence=1.0),
        role=ResolvedField(value=role, source="x", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="x", confidence=1.0),
        networks=ResolvedField(value=[], source="x", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="x", confidence=1.0),
    )


def _ctx_with_servers(hosts: list[EnrichedHost]) -> TopologyContext:
    city = HierarchyNode(
        id="city:Moscow", label="Moscow", node_type=NodeType.CONTAINER,
        metadata=NodeMetadata(kind="city"),
    )
    for h in hosts:
        city.children.append(HierarchyNode(
            id=f"host:{h.raw.host_id}", label=h.raw.display_name,
            node_type=NodeType.HOST, metadata=NodeMetadata(host=h),
        ))
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[city])
    return TopologyContext(hosts=hosts, tree=TopologyTree(root=root, links=[]))


def test_single_server_stays_at_city_level() -> None:
    ctx = _ctx_with_servers([_server("1")])
    DedicatedServersRule().execute(ctx, DedicatedServersParams())
    assert ctx.parent_of("host:1") is not None
    assert ctx.parent_of("host:1").id == "city:Moscow"
    containers = [n for n in ctx.find_nodes() if n.metadata.kind == "dedicated_servers"]
    assert containers == []


def test_two_servers_get_container() -> None:
    hosts = [_server("1"), _server("2")]
    ctx = _ctx_with_servers(hosts)
    DedicatedServersRule().execute(ctx, DedicatedServersParams())
    container = ctx.get_node("dedicated:Moscow:server")
    assert container is not None
    assert container.metadata.kind == "dedicated_servers"
    assert ctx.parent_of("host:1").id == container.id
    assert ctx.parent_of("host:2").id == container.id


def test_servers_grouped_by_role_separately() -> None:
    hosts = [_server("1", role="app"), _server("2", role="app"),
             _server("3", role="db"), _server("4", role="db")]
    ctx = _ctx_with_servers(hosts)
    DedicatedServersRule().execute(ctx, DedicatedServersParams())
    assert ctx.get_node("dedicated:Moscow:app") is not None
    assert ctx.get_node("dedicated:Moscow:db") is not None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/topology/rules/test_dedicated_servers.py -v`

Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement the rule**

Create `src/zabbix_automap/topology/rules/dedicated_servers.py`:

```python
"""dedicated_servers — group multi-server (city, role) sets into a container.

Reads the ``automap.primitive=server`` tag set by ``ServerGroupFactory`` and
collects hosts by ``(city, role)``. When a group has 2+ members, creates a
``dedicated:<city>:<role>`` container with ``NodeMetadata(kind=
'dedicated_servers')`` and reparents every member host into it. Single
servers are left at city level (no container, by design).
"""

from __future__ import annotations

from pydantic import BaseModel

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    NodeMetadata,
    NodeType,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class DedicatedServersParams(BaseModel):
    primitive_tag_key: str = "automap.primitive"
    primitive_tag_value: str = "server"


class DedicatedServersRule:
    name: str = "dedicated_servers"
    priority: int = 120
    description: str = (
        "Group hosts tagged automap.primitive=server by (city, role) into "
        "a dedicated:<city>:<role> container when the group has >=2 members"
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        cfg = DedicatedServersParams()
        return any(
            cfg.primitive_tag_value in h.raw.tags.get(cfg.primitive_tag_key, [])
            for h in hosts
        )

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        cfg = coerce_params(params, DedicatedServersParams, self.name)

        groups: dict[tuple[str, str], list[EnrichedHost]] = {}
        for h in ctx.hosts:
            if cfg.primitive_tag_value not in h.raw.tags.get(cfg.primitive_tag_key, []):
                continue
            if h.city is None or h.role is None:
                continue
            groups.setdefault((h.city.value, h.role.value), []).append(h)

        for (city, role), members in groups.items():
            if len(members) < 2:
                continue
            container_id = f"dedicated:{city}:{role}"
            if ctx.get_node(container_id) is None:
                # Resolve city container by walking from one of the member hosts.
                member_node_id = f"host:{members[0].raw.host_id}"
                city_container = self._find_city_container(ctx, member_node_id)
                if city_container is None:
                    continue
                ctx.add_node(
                    HierarchyNode(
                        id=container_id,
                        label=f"Dedicated {role.title()}s",
                        node_type=NodeType.CONTAINER,
                        metadata=NodeMetadata(kind="dedicated_servers"),
                    ),
                    city_container.id,
                )
            for m in members:
                node_id = f"host:{m.raw.host_id}"
                if ctx.get_node(node_id) is None:
                    continue
                if (parent := ctx.parent_of(node_id)) is not None and parent.id == container_id:
                    continue
                ctx.move_node(node_id, container_id)

    @staticmethod
    def _find_city_container(ctx: TopologyContext, host_node_id: str) -> HierarchyNode | None:
        cur = ctx.parent_of(host_node_id)
        while cur is not None:
            if cur.metadata.kind == "city":
                return cur
            cur = ctx.parent_of(cur.id)
        return None
```

- [ ] **Step 4: Register the rule in `RULES`**

In `src/zabbix_automap/topology/rules/__init__.py`, add the import and entry:

```python
from zabbix_automap.topology.rules.dedicated_servers import (
    DedicatedServersParams,
    DedicatedServersRule,
)
```

In the `RULES` dict add:

```python
    "dedicated_servers": RuleSpec(DedicatedServersRule, DedicatedServersParams),
```

In `__all__` add `"DedicatedServersParams"` and `"DedicatedServersRule"`.

- [ ] **Step 5: Run tests + lint + type**

Run: `.venv/bin/pytest tests/unit/topology/rules/test_dedicated_servers.py -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/topology/`

Expected: PASS, no errors.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/topology/rules/dedicated_servers.py src/zabbix_automap/topology/rules/__init__.py tests/unit/topology/rules/test_dedicated_servers.py
git commit -m "feat(topology): dedicated_servers rule (container when count>1)"
```

### Task D.4: New rule `vpn_localnet_links`

**Files:**
- Create: `src/zabbix_automap/topology/rules/vpn_localnet_links.py`
- Modify: `src/zabbix_automap/topology/rules/__init__.py` (registration)
- Test: `tests/unit/topology/rules/test_vpn_localnet_links.py`

- [ ] **Step 1: Write the failing test**

Create `tests/unit/topology/rules/test_vpn_localnet_links.py`:

```python
"""vpn_localnet_links: dashed link from server to localnet target."""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode, NodeMetadata, NodeType, TopologyTree,
)
from zabbix_automap.contracts.enriched import EnrichedHost, ResolvedField
from zabbix_automap.contracts.facts import RawHostFacts
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.vpn_localnet_links import (
    VpnLocalnetLinksParams,
    VpnLocalnetLinksRule,
)


def _server(host_id: str, vpn_segment: str | None) -> EnrichedHost:
    tags: dict[str, list[str]] = {"automap.primitive": ["server"]}
    if vpn_segment:
        tags["automap.vpn_localnet"] = [vpn_segment]
    raw = RawHostFacts(
        source="z", host_id=host_id, technical_name=f"srv-{host_id}",
        display_name=f"srv-{host_id}", interfaces=[], inventory={}, tags=tags,
        macros={}, groups=[], items=[],
    )
    return EnrichedHost(
        raw=raw, location=None,
        city=ResolvedField(value="Moscow", source="x", confidence=1.0),
        role=ResolvedField(value="server", source="x", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="x", confidence=1.0),
        networks=ResolvedField(value=[], source="x", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="x", confidence=1.0),
    )


def _build_ctx(hosts: list[EnrichedHost], *,
               localnet_node_for_segment: dict[str, str] | None = None,
               router_node_for_segment: dict[str, str] | None = None,
               ) -> TopologyContext:
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER)
    city = HierarchyNode(id="city:Moscow", label="Moscow",
                        node_type=NodeType.CONTAINER, metadata=NodeMetadata(kind="city"))
    root.children.append(city)
    for h in hosts:
        city.children.append(HierarchyNode(
            id=f"host:{h.raw.host_id}", label=h.raw.display_name,
            node_type=NodeType.HOST, metadata=NodeMetadata(host=h),
        ))
    for segment, node_id in (localnet_node_for_segment or {}).items():
        city.children.append(HierarchyNode(
            id=node_id, label=f"localnet\n{segment}",
            node_type=NodeType.LOCALNET,
            metadata=NodeMetadata(kind="subnet_localnet", extra={"subnet": segment}),
        ))
    for segment, router_id in (router_node_for_segment or {}).items():
        city.children.append(HierarchyNode(
            id=router_id, label=f"r-{segment}", node_type=NodeType.GATEWAY,
        ))
    return TopologyContext(hosts=hosts, tree=TopologyTree(root=root, links=[]))


def test_vpn_link_to_existing_localnet_cloud() -> None:
    hosts = [_server("1", vpn_segment="office-net")]
    ctx = _build_ctx(
        hosts,
        localnet_node_for_segment={"office-net": "localnet:city:Moscow/cluster"},
    )
    VpnLocalnetLinksRule().execute(ctx, VpnLocalnetLinksParams())
    link = ctx.find_link("host:1", "localnet:city:Moscow/cluster")
    assert link is not None


def test_vpn_link_falls_back_to_router_when_no_cloud() -> None:
    hosts = [_server("1", vpn_segment="office-net")]
    ctx = _build_ctx(
        hosts,
        router_node_for_segment={"office-net": "host:r-office"},
    )
    VpnLocalnetLinksRule().execute(ctx, VpnLocalnetLinksParams())
    assert ctx.find_link("host:1", "host:r-office") is not None


def test_no_vpn_tag_no_link() -> None:
    hosts = [_server("1", vpn_segment=None)]
    ctx = _build_ctx(hosts)
    VpnLocalnetLinksRule().execute(ctx, VpnLocalnetLinksParams())
    assert ctx.tree.links == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/topology/rules/test_vpn_localnet_links.py -v`

Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement the rule**

Create `src/zabbix_automap/topology/rules/vpn_localnet_links.py`:

```python
"""vpn_localnet_links — dashed link from server to its localnet target.

Reads ``automap.vpn_localnet=<segment>`` tag on each server. Resolves the
target by preferring an existing ``localnet`` cloud whose
``metadata.extra['subnet']`` equals the segment; falls back to a router node
whose label or extras carry the segment marker; otherwise records the
unresolved attempt as informational (rule does not fail the build).
"""

from __future__ import annotations

from pydantic import BaseModel

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    LabelPlacement,
    NodeType,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class VpnLocalnetLinksParams(BaseModel):
    primitive_tag_key: str = "automap.primitive"
    primitive_tag_value: str = "server"
    vpn_tag_key: str = "automap.vpn_localnet"


def _vpn_segment(host: EnrichedHost, key: str) -> str | None:
    values = host.raw.tags.get(key, [])
    return values[0] if values else None


def _localnet_for_segment(ctx: TopologyContext, segment: str) -> HierarchyNode | None:
    for node in ctx.find_nodes(node_type=NodeType.LOCALNET):
        if node.metadata.extra.get("subnet") == segment:
            return node
    return None


def _router_for_segment(ctx: TopologyContext, segment: str) -> HierarchyNode | None:
    # Heuristic fallback: any GATEWAY node whose label or extra mentions the segment.
    for node in ctx.find_nodes(node_type=NodeType.GATEWAY):
        if segment in node.label or node.metadata.extra.get("subnet") == segment:
            return node
    return None


class VpnLocalnetLinksRule:
    name: str = "vpn_localnet_links"
    priority: int = 240
    description: str = (
        "Add a dashed link from each server tagged with automap.vpn_localnet "
        "to the matching localnet cloud (or serving router fallback)"
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        cfg = VpnLocalnetLinksParams()
        return any(_vpn_segment(h, cfg.vpn_tag_key) for h in hosts)

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        cfg = coerce_params(params, VpnLocalnetLinksParams, self.name)

        for h in ctx.hosts:
            if cfg.primitive_tag_value not in h.raw.tags.get(cfg.primitive_tag_key, []):
                continue
            segment = _vpn_segment(h, cfg.vpn_tag_key)
            if segment is None:
                continue
            target = _localnet_for_segment(ctx, segment) or _router_for_segment(ctx, segment)
            if target is None:
                continue
            host_node_id = f"host:{h.raw.host_id}"
            if ctx.get_node(host_node_id) is None:
                continue
            ctx.add_link(
                source_id=host_node_id,
                target_id=target.id,
                label_placement=LabelPlacement.LINK_LINE,
            )
```

(The dashed style is selected by the link rule in render policy in Task F.2,
not here — rules carry topology, render policy chooses the style.)

- [ ] **Step 4: Register the rule**

In `src/zabbix_automap/topology/rules/__init__.py`, add the import and entry:

```python
from zabbix_automap.topology.rules.vpn_localnet_links import (
    VpnLocalnetLinksParams,
    VpnLocalnetLinksRule,
)
```

In `RULES`:

```python
    "vpn_localnet_links": RuleSpec(VpnLocalnetLinksRule, VpnLocalnetLinksParams),
```

In `__all__` add `"VpnLocalnetLinksParams"` and `"VpnLocalnetLinksRule"`.

- [ ] **Step 5: Run tests + lint + type**

Run: `.venv/bin/pytest tests/unit/topology/rules/test_vpn_localnet_links.py -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/topology/`

Expected: PASS, no errors.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/topology/rules/vpn_localnet_links.py src/zabbix_automap/topology/rules/__init__.py tests/unit/topology/rules/test_vpn_localnet_links.py
git commit -m "feat(topology): vpn_localnet_links rule (dashed link to localnet/router)"
```

### Task D.5: New rule `metric_stamping`

**Files:**
- Create: `src/zabbix_automap/topology/rules/metric_stamping.py`
- Modify: `src/zabbix_automap/topology/rules/__init__.py` (registration)
- Test: `tests/unit/topology/rules/test_metric_stamping.py`

- [ ] **Step 1: Write the failing test**

Create `tests/unit/topology/rules/test_metric_stamping.py`:

```python
"""metric_stamping: read extras['wan_items'], stamp ItemRef on router→:wan link."""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode, ItemRef, LabelPlacement, NodeMetadata, NodeType,
    TopologyTree,
)
from zabbix_automap.contracts.enriched import EnrichedHost, ResolvedField
from zabbix_automap.contracts.facts import RawHostFacts
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.metric_stamping import (
    MetricStampingParams,
    MetricStampingRule,
)


def _router_with_extras(*, with_items: bool) -> EnrichedHost:
    raw = RawHostFacts(
        source="z", host_id="100", technical_name="rtr",
        display_name="rtr", interfaces=[], inventory={}, tags={},
        macros={}, groups=[], items=[],
    )
    extras: dict[str, ResolvedField[object]] = {}
    if with_items:
        extras["wan_items"] = ResolvedField[object](
            value=(
                ItemRef(item_id="i1", technical_host="rtr", key="net.if.in[eth0]"),
                ItemRef(item_id="i2", technical_host="rtr", key="net.if.out[eth0]"),
            ),
            source="zabbix.fetch_items", confidence=1.0,
        )
    return EnrichedHost(
        raw=raw, location=None,
        city=ResolvedField(value="Moscow", source="x", confidence=1.0),
        role=ResolvedField(value="router", source="x", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="x", confidence=1.0),
        networks=ResolvedField(value=[], source="x", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="x", confidence=1.0),
        extras=extras,
    )


def _ctx_with_router_and_wan(host: EnrichedHost) -> TopologyContext:
    city = HierarchyNode(
        id="city:Moscow", label="Moscow", node_type=NodeType.CONTAINER,
        metadata=NodeMetadata(kind="city"),
    )
    city.children.append(HierarchyNode(
        id="host:100", label=host.raw.display_name, node_type=NodeType.GATEWAY,
        metadata=NodeMetadata(host=host),
    ))
    city.children.append(HierarchyNode(
        id="internet:Moscow:wan", label="Internet",
        node_type=NodeType.INTERNET,
        metadata=NodeMetadata(kind="internet_cloud"),
    ))
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[city])
    ctx = TopologyContext(hosts=[host], tree=TopologyTree(root=root, links=[]))
    ctx.add_link("host:100", "internet:Moscow:wan", label_placement=LabelPlacement.LINK_LINE)
    return ctx


def test_metric_stamping_populates_link_when_extras_present() -> None:
    h = _router_with_extras(with_items=True)
    ctx = _ctx_with_router_and_wan(h)
    MetricStampingRule().execute(ctx, MetricStampingParams())
    link = ctx.find_link("host:100", "internet:Moscow:wan")
    assert link is not None
    assert link.in_metric is not None
    assert link.in_metric.key == "net.if.in[eth0]"
    assert link.out_metric is not None
    assert link.out_metric.key == "net.if.out[eth0]"


def test_metric_stamping_skips_when_extras_missing() -> None:
    h = _router_with_extras(with_items=False)
    ctx = _ctx_with_router_and_wan(h)
    MetricStampingRule().execute(ctx, MetricStampingParams())
    link = ctx.find_link("host:100", "internet:Moscow:wan")
    assert link is not None
    assert link.in_metric is None
    assert link.out_metric is None


def test_metric_stamping_skips_when_link_missing() -> None:
    h = _router_with_extras(with_items=True)
    city = HierarchyNode(
        id="city:Moscow", label="Moscow", node_type=NodeType.CONTAINER,
        metadata=NodeMetadata(kind="city"),
    )
    city.children.append(HierarchyNode(
        id="host:100", label="rtr", node_type=NodeType.GATEWAY,
        metadata=NodeMetadata(host=h),
    ))
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[city])
    ctx = TopologyContext(hosts=[h], tree=TopologyTree(root=root, links=[]))
    # No :wan node, no link. The rule must not raise.
    MetricStampingRule().execute(ctx, MetricStampingParams())
    assert ctx.tree.links == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/topology/rules/test_metric_stamping.py -v`

Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement the rule**

Create `src/zabbix_automap/topology/rules/metric_stamping.py`:

```python
"""metric_stamping — fill in_metric/out_metric on router→:wan links.

Pure consumer of ``EnrichedHost.extras['wan_items']`` populated by
``Pipeline._prefetch_wan_items``. Stamps the matching link without making
any network calls.
"""

from __future__ import annotations

from pydantic import BaseModel

from zabbix_automap.contracts import EnrichedHost, ItemRef
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class MetricStampingParams(BaseModel):
    extras_key: str = "wan_items"
    metric_template: str = "${in}\n${out}"


class MetricStampingRule:
    name: str = "metric_stamping"
    priority: int = 250
    description: str = (
        "Stamp ItemRef pairs from EnrichedHost.extras['wan_items'] onto each "
        "router→internet:<city>:wan link"
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        cfg = MetricStampingParams()
        return any(cfg.extras_key in h.extras for h in hosts)

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        cfg = coerce_params(params, MetricStampingParams, self.name)

        for h in ctx.hosts:
            if h.role is None or h.role.value != "router":
                continue
            wan_items = h.extras.get(cfg.extras_key)
            if wan_items is None:
                continue
            value = wan_items.value
            if not isinstance(value, tuple) or len(value) < 2:
                continue
            in_ref, out_ref = value[0], value[1]
            if not isinstance(in_ref, ItemRef) or not isinstance(out_ref, ItemRef):
                continue
            if h.city is None:
                continue
            host_node_id = f"host:{h.raw.host_id}"
            wan_id = f"internet:{h.city.value}:wan"
            link = ctx.find_link(host_node_id, wan_id)
            if link is None:
                continue
            link.in_metric = in_ref
            link.out_metric = out_ref
```

- [ ] **Step 4: Register the rule**

In `src/zabbix_automap/topology/rules/__init__.py`, add the import:

```python
from zabbix_automap.topology.rules.metric_stamping import (
    MetricStampingParams,
    MetricStampingRule,
)
```

In `RULES`:

```python
    "metric_stamping": RuleSpec(MetricStampingRule, MetricStampingParams),
```

In `__all__` add `"MetricStampingParams"` and `"MetricStampingRule"`.

- [ ] **Step 5: Run tests + lint + type**

Run: `.venv/bin/pytest tests/unit/topology/rules/test_metric_stamping.py -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/topology/`

Expected: PASS, no errors.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/topology/rules/metric_stamping.py src/zabbix_automap/topology/rules/__init__.py tests/unit/topology/rules/test_metric_stamping.py
git commit -m "feat(topology): metric_stamping rule (router→:wan ItemRef from extras)"
```

### Task D.6: Wire new rules into the default app config

**Files:**
- Modify: `config.example.yaml`
- Modify: `src/zabbix_automap/config/app.py` (only if it has a `default_topology_rules` constant — most likely the user provides via YAML)

- [ ] **Step 1: Inspect default rule list**

Run: `grep -nE "topology|RULES|default_topology|topology_rules" /Users/vladislav/projects/my_project/zabbix-automap/src/zabbix_automap/config/app.py | head -20`

If the app config exposes a default list of rules in code, update it to include
the three new rule names in priority order. If defaults come from
`config.example.yaml`, modify only that file in step 2.

- [ ] **Step 2: Update `config.example.yaml`**

In the topology section of `config.example.yaml`, after the existing rule list,
ensure the following three new rules appear (priority is registered in code,
but the YAML order serves as documentation):

```yaml
topology:
  rules:
    - rule: initial_placement
      enabled: true
    - rule: dedicated_servers
      enabled: true
    - rule: hypervisor.subnet_subblocks
      enabled: true
    - rule: router.inner_placement
      enabled: true
    - rule: internet.clouds
      enabled: true
    - rule: vpn_localnet_links
      enabled: true
    - rule: metric_stamping
      enabled: true
    - rule: internet.peer_links
      enabled: true
    - rule: router.outer_connectivity
      enabled: true
    - rule: localnet.placement
      enabled: true
    - rule: router.subnet_references
      enabled: true
```

(If the existing file has different ordering, preserve the existing rules and
inject `dedicated_servers` after `initial_placement`, `vpn_localnet_links`
after `internet.clouds`, and `metric_stamping` immediately after that.)

- [ ] **Step 3: Run a quick pipeline smoke**

Run: `.venv/bin/python -m zabbix_automap --help`

Expected: prints help (no import-time errors from missing rule registrations).

- [ ] **Step 4: Commit**

```bash
git add config.example.yaml src/zabbix_automap/config/app.py
git commit -m "docs(config): wire new rules into example topology section"
```

(If `app.py` was unchanged, omit it from the commit.)

---

## Phase E — Renderer

### Task E.1: Closeness-aware `_resolve_icon`

**Files:**
- Modify: `src/zabbix_automap/renderers/zabbix_sysmap.py:74-79` (`_prefetch_images`)
- Modify: `src/zabbix_automap/renderers/zabbix_sysmap.py:306-324` (`_resolve_icon`)
- Test: `tests/unit/renderers/test_resolve_icon_closeness.py`

- [ ] **Step 1: Write the failing test**

Create `tests/unit/renderers/test_resolve_icon_closeness.py`:

```python
"""_resolve_icon picks the size closest to the requested size."""

from __future__ import annotations

import pytest

from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer


class _FakeImageZapi:
    def __init__(self, names_to_ids: dict[str, str]) -> None:
        self._image = _FakeImageEndpoint(names_to_ids)

    @property
    def image(self):
        return self._image

    @property
    def map(self):
        raise NotImplementedError


class _FakeImageEndpoint:
    def __init__(self, names_to_ids: dict[str, str]) -> None:
        self._n2i = names_to_ids

    def get(self, **_kwargs):
        return [{"name": n, "imageid": i} for n, i in self._n2i.items()]


@pytest.fixture
def renderer_with_clouds() -> ZabbixSysmapRenderer:
    zapi = _FakeImageZapi({
        "Cloud_(24)": "1001",
        "Cloud_(64)": "1002",
        "Cloud_(96)": "1003",
        "Cloud_(128)": "1004",
        "Server_(48)": "149",
    })
    return ZabbixSysmapRenderer(zapi=zapi)


def test_cloud_at_48_resolves_to_64_not_server_fallback(
    renderer_with_clouds: ZabbixSysmapRenderer,
) -> None:
    imageid = renderer_with_clouds._resolve_icon("Cloud", 48)
    assert imageid == "1002"  # Cloud_(64) is closest to 48


def test_cloud_at_96_resolves_exactly(
    renderer_with_clouds: ZabbixSysmapRenderer,
) -> None:
    assert renderer_with_clouds._resolve_icon("Cloud", 96) == "1003"


def test_cloud_at_24_resolves_exactly(
    renderer_with_clouds: ZabbixSysmapRenderer,
) -> None:
    assert renderer_with_clouds._resolve_icon("Cloud", 24) == "1001"


def test_unknown_icon_falls_back(
    renderer_with_clouds: ZabbixSysmapRenderer,
) -> None:
    # Server has only 48; requesting 64 should pick 48 by closeness.
    assert renderer_with_clouds._resolve_icon("Server", 64) == "149"


def test_completely_unknown_icon_uses_fallback_imageid(
    renderer_with_clouds: ZabbixSysmapRenderer,
) -> None:
    assert renderer_with_clouds._resolve_icon("DoesNotExist", 48) == "149"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/renderers/test_resolve_icon_closeness.py::test_cloud_at_48_resolves_to_64_not_server_fallback -v`

Expected: FAIL — current `_resolve_icon` returns `_ICON_FALLBACK_IMAGEID` (149) for `Cloud@48`.

- [ ] **Step 3: Replace the image index + resolver**

In `src/zabbix_automap/renderers/zabbix_sysmap.py:74-79` replace
`_prefetch_images` with:

```python
    def _prefetch_images(self) -> dict[str, list[tuple[int, str]]]:
        """Fetch every icon image once. Index keyed by base name -> sorted [(size, imageid)].

        The base name is the part before ``_(<size>)`` in the image name.
        Images without the ``_(<size>)`` suffix are indexed at size 0 and
        used only as last-resort fallbacks for that base name.
        """
        images: list[dict[str, Any]] = self._zapi.image.get(
            filter={"imagetype": 1}, output=["imageid", "name"]
        )
        index: dict[str, list[tuple[int, str]]] = {}
        for img in images:
            name = str(img["name"])
            base, size = self._split_icon_name(name)
            index.setdefault(base, []).append((size, str(img["imageid"])))
        for entries in index.values():
            entries.sort(key=lambda t: t[0])
        return index

    @staticmethod
    def _split_icon_name(name: str) -> tuple[str, int]:
        """Split ``"Cloud_(64)"`` into ``("Cloud", 64)``; bare names return size 0."""
        if "_(" in name and name.endswith(")"):
            head, _, tail = name.rpartition("_(")
            try:
                return head, int(tail[:-1])
            except ValueError:
                return name, 0
        return name, 0
```

In `src/zabbix_automap/renderers/zabbix_sysmap.py:306-324` replace
`_resolve_icon`:

```python
    def _resolve_icon(self, icon_name: str, size: int) -> str:
        """Return the imageid whose size is closest to ``size`` (ties prefer larger)."""
        entries = self._image_index.get(icon_name)
        if not entries:
            logger.warning(
                "icon %r not found in Zabbix image library; using fallback imageid %s",
                icon_name, _ICON_FALLBACK_IMAGEID,
            )
            return _ICON_FALLBACK_IMAGEID
        # Closest by absolute size delta; ties broken by preferring larger size.
        chosen = min(entries, key=lambda t: (abs(t[0] - size), -t[0]))
        return chosen[1]
```

Also update the type annotation on `self._image_index` if it's separately
hinted (e.g. `self._image_index: dict[str, list[tuple[int, str]]] = ...`).

- [ ] **Step 4: Run all renderer tests + lint + type**

Run: `.venv/bin/pytest tests/unit/renderers/ -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/renderers/`

Expected: PASS, no errors. Existing renderer tests continue to pass since
exact-size matches still resolve identically.

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/renderers/zabbix_sysmap.py tests/unit/renderers/test_resolve_icon_closeness.py
git commit -m "fix(renderer): closeness-aware _resolve_icon (Cloud@48 picks Cloud_(64) not Server)"
```

### Task E.2: Native trigger-status icon plumbing

**Files:**
- Modify: `src/zabbix_automap/renderers/zabbix_sysmap.py:238-264` (`_leaf_selement`)
- Test: `tests/unit/renderers/test_native_trigger_icons.py`

- [ ] **Step 1: Write the failing test**

Create `tests/unit/renderers/test_native_trigger_icons.py`:

```python
"""ZabbixSysmapRenderer populates all four iconid_* fields per element."""

from __future__ import annotations

from zabbix_automap.contracts import (
    ElementVisual, Geometry, HierarchyNode, NodeMetadata, NodeType,
)
from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer


class _FakeImageZapi:
    def __init__(self) -> None:
        self._n2i = {
            "Server_(48)": "100",
            "Server_off_(48)": "101",
            "Server_disabled_(48)": "102",
            "Server_maintenance_(48)": "103",
        }

    @property
    def image(self):
        return _Endpoint(self._n2i)

    @property
    def map(self):
        raise NotImplementedError


class _Endpoint:
    def __init__(self, n2i): self._n2i = n2i

    def get(self, **_):
        return [{"name": n, "imageid": i} for n, i in self._n2i.items()]


def test_all_four_iconid_fields_populated_with_overrides() -> None:
    renderer = ZabbixSysmapRenderer(zapi=_FakeImageZapi())
    visual = ElementVisual(
        icon_id="Server", label_text="x",
        icon_off="Server_off",
        icon_disabled="Server_disabled",
        icon_maintenance="Server_maintenance",
    )
    node = HierarchyNode(
        id="h", label="x", node_type=NodeType.HOST,
        metadata=NodeMetadata(),
        geometry=Geometry(x=0, y=0, width=48, height=48),
    )
    elt = renderer._leaf_selement(
        selementid="1", node=node, geom=node.geometry, visual=visual,
        ox=0, oy=0, scale=1.0, icon_size=48,
    )
    assert elt["iconid_off"] == "101"
    assert elt["iconid_on"] == "100"
    assert elt["iconid_disabled"] == "102"
    assert elt["iconid_maintenance"] == "103"


def test_overrides_default_to_icon_id_when_not_set() -> None:
    renderer = ZabbixSysmapRenderer(zapi=_FakeImageZapi())
    visual = ElementVisual(icon_id="Server", label_text="x")  # no overrides
    node = HierarchyNode(
        id="h", label="x", node_type=NodeType.HOST,
        metadata=NodeMetadata(),
        geometry=Geometry(x=0, y=0, width=48, height=48),
    )
    elt = renderer._leaf_selement(
        selementid="1", node=node, geom=node.geometry, visual=visual,
        ox=0, oy=0, scale=1.0, icon_size=48,
    )
    # All four iconid fields default to icon_id when overrides absent.
    assert elt["iconid_off"] == "100"
    assert elt["iconid_on"] == "100"
    assert elt["iconid_disabled"] == "100"
    assert elt["iconid_maintenance"] == "100"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/renderers/test_native_trigger_icons.py -v`

Expected: FAIL — `iconid_disabled` / `iconid_maintenance` keys missing.

- [ ] **Step 3: Update `_leaf_selement`**

In `src/zabbix_automap/renderers/zabbix_sysmap.py:238-264`, replace
`_leaf_selement`:

```python
    def _leaf_selement(
        self,
        *,
        selementid: str,
        node: HierarchyNode,
        geom: Geometry,
        visual: ElementVisual,
        ox: int,
        oy: int,
        scale: float,
        icon_size: int,
    ) -> dict[str, Any]:
        elementtype = self._elementtype_for(node)

        def _iconid_for(override: str | None) -> str:
            return self._resolve_icon(override or visual.icon_id, icon_size)

        selement: dict[str, Any] = {
            "selementid": selementid,
            "elementtype": elementtype,
            "iconid_off": _iconid_for(visual.icon_off),
            "iconid_on": self._resolve_icon(visual.icon_id, icon_size),
            "iconid_disabled": _iconid_for(visual.icon_disabled),
            "iconid_maintenance": _iconid_for(visual.icon_maintenance),
            "x": self._scaled(geom.x, ox, scale),
            "y": self._scaled(geom.y, oy, scale),
            "label": visual.label_text,
            "elements": [],
        }
        if elementtype == SELEM_HOST:
            host = node.metadata.host
            if host is not None:
                selement["elements"] = [{"hostid": host.raw.host_id}]
        return selement
```

- [ ] **Step 4: Run tests + lint + type**

Run: `.venv/bin/pytest tests/unit/renderers/ -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/renderers/`

Expected: PASS, no errors.

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/renderers/zabbix_sysmap.py tests/unit/renderers/test_native_trigger_icons.py
git commit -m "feat(renderer): populate all four iconid_* slots from ElementVisual"
```

### Task E.3: Dashed-link drawtype mapping

**Files:**
- Modify: `src/zabbix_automap/renderers/zabbix_sysmap.py:281-286` (`_link_payload`)
- Test: `tests/unit/renderers/test_dashed_link.py`

- [ ] **Step 1: Discover the dashed `drawtype` enum value**

Run: `.venv/bin/python -c "from zabbix_utils import ZabbixAPI; help(ZabbixAPI)"`
to check API docstrings, or query a live Zabbix once available. As of
Zabbix 7.x, sysmap link `drawtype` accepts: `0` (line, default), `2`
(bold line), `3` (dot), `4` (dashed line). We use `4` for dashed.

(If your local Zabbix shows different enum values, check
`https://www.zabbix.com/documentation/current/en/manual/api/reference/map/object#map-link`.)

- [ ] **Step 2: Write the failing test**

Create `tests/unit/renderers/test_dashed_link.py`:

```python
"""Dashed LinkVisual.style maps to drawtype=4; solid/default omits the field."""

from __future__ import annotations

from zabbix_automap.contracts import LinkVisual
from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer


def test_dashed_style_emits_drawtype_4() -> None:
    visual = LinkVisual(label_text="VPN: office-net", style="dashed")
    payload = ZabbixSysmapRenderer._link_payload("1", "2", visual)
    assert payload.get("drawtype") == 4


def test_solid_style_omits_drawtype() -> None:
    visual = LinkVisual(label_text="x", style="solid")
    payload = ZabbixSysmapRenderer._link_payload("1", "2", visual)
    assert "drawtype" not in payload
```

- [ ] **Step 3: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/renderers/test_dashed_link.py -v`

Expected: FAIL — `drawtype` key not produced today.

- [ ] **Step 4: Update `_link_payload`**

In `src/zabbix_automap/renderers/zabbix_sysmap.py:281-286` replace
`_link_payload` with:

```python
    @staticmethod
    def _link_payload(src: str, tgt: str, visual: LinkVisual) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "selementid1": src,
            "selementid2": tgt,
            "label": ZabbixSysmapRenderer._link_label(visual),
        }
        if visual.style == "dashed":
            payload["drawtype"] = 4
        return payload
```

- [ ] **Step 5: Run tests + lint + type**

Run: `.venv/bin/pytest tests/unit/renderers/ -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/renderers/`

Expected: PASS, no errors.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/renderers/zabbix_sysmap.py tests/unit/renderers/test_dashed_link.py
git commit -m "feat(renderer): dashed link emits drawtype=4 for VPN-localnet annotations"
```

---

## Phase F — Render policy defaults (kind-based)

### Task F.1: Default policy uses `match_node_metadata_kind` for clouds

**Files:**
- Modify: `src/zabbix_automap/render_policy/defaults.py:40-72`
- Test: `tests/unit/render_policy/test_defaults_kind_based.py`

- [ ] **Step 1: Write the failing test**

Create `tests/unit/render_policy/test_defaults_kind_based.py`:

```python
"""Default policy matches clouds by NodeMetadata.kind, not by label string."""

from __future__ import annotations

from zabbix_automap.render_policy.defaults import default_render_policy


def test_internet_cloud_rule_matches_kind() -> None:
    cfg = default_render_policy()
    rule = next(r for r in cfg.element_rules if r.name == "internet_cloud")
    assert rule.match_node_metadata_kind == "internet_cloud"


def test_localnet_cloud_rule_matches_kind() -> None:
    cfg = default_render_policy()
    rule = next(r for r in cfg.element_rules if r.name == "localnet_cloud")
    assert rule.match_node_metadata_kind == "subnet_localnet"


def test_dedicated_servers_container_rule_present() -> None:
    cfg = default_render_policy()
    rule = next(r for r in cfg.element_rules if r.name == "dedicated_servers_container")
    assert rule.match_node_metadata_kind == "dedicated_servers"
    assert rule.visual.background_color == "F4F0FF"
    assert rule.visual.border_color == "9070C0"


def test_dashed_link_rule_for_link_line_with_no_metric() -> None:
    cfg = default_render_policy()
    # The vpn link rule covers the case where metric_template == "" but the
    # underlying link wants dashed style. We add a separate matched-by-style
    # link rule below, but for now the link policy at LINK_LINE keeps
    # metric_template intact and the *link* style flows from the topology
    # rule's chosen style. Test that solid is the default for LINK_LINE.
    rule = next(r for r in cfg.link_rules if r.match_label_placement.value == "link_line")
    assert rule.visual.style == "solid"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/render_policy/test_defaults_kind_based.py -v`

Expected: FAIL — current default policy uses `match_node_type` for clouds; no
`dedicated_servers_container` rule.

- [ ] **Step 3: Update default render policy**

In `src/zabbix_automap/render_policy/defaults.py:40-72`, replace the
`element_rules=[...]` list with:

```python
        element_rules=[
            ElementRule(
                name="host_with_ip",
                match_node_type=NodeType.HOST,
                visual=ElementVisualSpec(label_template="${name}\n${ip}"),
            ),
            ElementRule(
                name="gateway_with_ip",
                match_node_type=NodeType.GATEWAY,
                visual=ElementVisualSpec(label_template="${name}\n${ip}"),
            ),
            ElementRule(
                name="internet_cloud",
                match_node_metadata_kind="internet_cloud",
                visual=ElementVisualSpec(icon_id="Cloud", label_template="Internet"),
            ),
            ElementRule(
                name="localnet_cloud",
                match_node_metadata_kind="subnet_localnet",
                visual=ElementVisualSpec(icon_id="Cloud", label_template="${label}"),
            ),
            ElementRule(
                name="dedicated_servers_container",
                match_node_metadata_kind="dedicated_servers",
                visual=ElementVisualSpec(
                    label_template="${label}",
                    background_color="F4F0FF",
                    border_color="9070C0",
                ),
            ),
            ElementRule(
                name="container",
                match_node_type=NodeType.CONTAINER,
                visual=ElementVisualSpec(
                    label_template="${label}",
                    background_color="EAF4FF",
                    border_color="5A8AC6",
                ),
            ),
        ],
```

(Order matters: more specific rules first — kind-based clouds and
dedicated_servers must precede the generic `container` fall-through.)

- [ ] **Step 4: Run tests + lint + type**

Run: `.venv/bin/pytest tests/unit/render_policy/ -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/render_policy/`

Expected: PASS, no errors. Note: existing `test_defaults.py` may include a
test asserting the older `match_node_type` for cloud rules — update it to
match the new kind-based form (single line change).

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/render_policy/defaults.py tests/unit/render_policy/test_defaults_kind_based.py tests/unit/render_policy/test_defaults.py
git commit -m "feat(render-policy): kind-based default rules for clouds + dedicated container"
```

### Task F.2: Dashed style for `vpn_localnet` links

**Files:**
- Modify: `src/zabbix_automap/render_policy/defaults.py` (link_rules section)
- Modify: `src/zabbix_automap/render_policy/policy.py:111-134` (`_link_visual`)
- Modify: `src/zabbix_automap/render_policy/matchers.py:50-63` (LinkMatcher with applied_rules)
- Modify: `src/zabbix_automap/config/render_policy.py` (LinkRule)
- Test: `tests/unit/render_policy/test_link_rules_dashed.py`

- [ ] **Step 1: Write the failing test**

Create `tests/unit/render_policy/test_link_rules_dashed.py`:

```python
"""LinkRule matched by applied_rule selects dashed style for VPN links."""

from __future__ import annotations

from zabbix_automap.contracts import (
    Geometry, HierarchyNode, LabelPlacement, LayoutResult, NodeMetadata,
    NodeType, RendererCapabilities, TopologyLink, TopologyTree,
)
from zabbix_automap.config.render_policy import (
    ElementRule, ElementVisualSpec, LinkRule, LinkVisualSpec, RenderPolicyConfig,
)
from zabbix_automap.render_policy.policy import RenderPolicy


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False, supports_link_labels=True,
        supports_macros_in_labels=True, max_elements_per_map=None,
        supports_dynamic_metrics=False, supports_explicit_layout=True,
    )


def test_vpn_localnet_link_uses_dashed_style() -> None:
    cfg = RenderPolicyConfig(
        element_rules=[
            ElementRule(name="anything", match_node_type=NodeType.HOST,
                        visual=ElementVisualSpec()),
            ElementRule(name="ln", match_node_metadata_kind="subnet_localnet",
                        visual=ElementVisualSpec()),
        ],
        link_rules=[
            LinkRule(name="vpn_localnet_dashed",
                     match_applied_rule="vpn_localnet_links",
                     visual=LinkVisualSpec(style="dashed", label_template="VPN")),
            LinkRule(name="default",
                     match_label_placement=LabelPlacement.LINK_LINE,
                     visual=LinkVisualSpec(style="solid", label_template="")),
        ],
    )
    src = HierarchyNode(id="h", label="srv", node_type=NodeType.HOST,
                       metadata=NodeMetadata(),
                       geometry=Geometry(x=0, y=0, width=48, height=48))
    tgt = HierarchyNode(id="ln", label="ln", node_type=NodeType.LOCALNET,
                       metadata=NodeMetadata(kind="subnet_localnet"),
                       geometry=Geometry(x=200, y=0, width=48, height=48))
    root = HierarchyNode(id="root", label="root",
                        node_type=NodeType.CONTAINER, children=[src, tgt],
                        geometry=Geometry(x=0, y=0, width=400, height=200))
    link = TopologyLink(
        source_id="h", target_id="ln", lca_node_id="root",
        in_metric=None, out_metric=None,
        label_placement=LabelPlacement.LINK_LINE,
        applied_rules=["vpn_localnet_links"],
    )
    layout = LayoutResult(
        tree=TopologyTree(root=root, links=[link]),
        canvas=Geometry(x=0, y=0, width=400, height=200),
        icon_size=48, scale=1.0,
    )
    plan = RenderPolicy(cfg, capabilities=_caps()).build_plan(layout, map_name="m")
    visual = plan.link_visuals[("h", "ln")]
    assert visual.style == "dashed"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/render_policy/test_link_rules_dashed.py -v`

Expected: FAIL — `match_applied_rule` not yet a valid LinkRule field.

- [ ] **Step 3: Add `match_applied_rule` to LinkRule schema**

In `src/zabbix_automap/config/render_policy.py:45-52`, replace `LinkRule`:

```python
class LinkRule(BaseModel):
    """Match-then-style rule for a link."""

    name: str
    match_label_placement: LabelPlacement | None = None
    match_source_node_type: NodeType | None = None
    match_target_node_type: NodeType | None = None
    match_applied_rule: str | None = None
    visual: LinkVisualSpec
```

- [ ] **Step 4: Add applied_rule matching to LinkMatcher**

In `src/zabbix_automap/render_policy/matchers.py:50-63`, replace `LinkMatcher`:

```python
@dataclass(frozen=True)
class LinkMatcher:
    """Matches a TopologyLink by label_placement, node types, and applied rule."""

    label_placement: LabelPlacement | None = None
    source_node_type: NodeType | None = None
    target_node_type: NodeType | None = None
    applied_rule: str | None = None

    def matches(self, link: TopologyLink, source: HierarchyNode, target: HierarchyNode) -> bool:
        if self.label_placement is not None and link.label_placement != self.label_placement:
            return False
        if self.source_node_type is not None and source.node_type != self.source_node_type:
            return False
        if self.target_node_type is not None and target.node_type != self.target_node_type:
            return False
        if self.applied_rule is not None and self.applied_rule not in link.applied_rules:
            return False
        return True
```

- [ ] **Step 5: Thread the new field through `_find_link_rule`**

In `src/zabbix_automap/render_policy/policy.py:160-174`, replace
`_find_link_rule`:

```python
    def _find_link_rule(
        self,
        link: TopologyLink,
        source: HierarchyNode,
        target: HierarchyNode,
    ) -> LinkRule | None:
        for rule in self._config.link_rules:
            matcher = LinkMatcher(
                label_placement=rule.match_label_placement,
                source_node_type=rule.match_source_node_type,
                target_node_type=rule.match_target_node_type,
                applied_rule=rule.match_applied_rule,
            )
            if matcher.matches(link, source, target):
                return rule
        return None
```

- [ ] **Step 6: Add the dashed VPN rule to default policy**

In `src/zabbix_automap/render_policy/defaults.py`, in the `link_rules=[...]`
list, prepend (more specific first) a new rule:

```python
            LinkRule(
                name="vpn_localnet_dashed",
                match_applied_rule="vpn_localnet_links",
                visual=LinkVisualSpec(label_template="VPN", style="dashed"),
            ),
```

- [ ] **Step 7: Run tests + lint + type**

Run: `.venv/bin/pytest tests/unit/render_policy/ -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/render_policy/`

Expected: PASS, no errors.

- [ ] **Step 8: Commit**

```bash
git add src/zabbix_automap/config/render_policy.py src/zabbix_automap/render_policy/matchers.py src/zabbix_automap/render_policy/policy.py src/zabbix_automap/render_policy/defaults.py tests/unit/render_policy/test_link_rules_dashed.py
git commit -m "feat(render-policy): match LinkRule by applied_rule; dashed VPN link default"
```

---

## Phase G — Layout (left-edge geometry hint)

### Task G.1: Implement `geometry_hint="left-edge"` partition

**Files:**
- Modify: `src/zabbix_automap/layout/adaptive.py:30-51` (constants and helpers)
- Modify: `src/zabbix_automap/layout/adaptive.py:281-349` (`_place_children`)
- Test: `tests/unit/layout/test_left_edge_hint.py`

- [ ] **Step 1: Write the failing test**

Create `tests/unit/layout/test_left_edge_hint.py`:

```python
"""AdaptiveLayoutAlgorithm: left-edge children sit in column 0 of parent."""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode, NodeMetadata, NodeType, RendererCapabilities, TopologyTree,
)
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False, supports_link_labels=True,
        supports_macros_in_labels=True, max_elements_per_map=None,
        supports_dynamic_metrics=False, supports_explicit_layout=True,
    )


def _node(id: str, kind: str | None = None, hint: str | None = None,
          node_type: NodeType = NodeType.HOST) -> HierarchyNode:
    return HierarchyNode(
        id=id, label=id, node_type=node_type,
        metadata=NodeMetadata(kind=kind, geometry_hint=hint),
    )


def test_left_edge_child_sits_left_of_other_children() -> None:
    edge = _node("edge", hint="left-edge", node_type=NodeType.INTERNET)
    h1 = _node("h1")
    h2 = _node("h2")
    parent = HierarchyNode(
        id="city:Moscow", label="Moscow", node_type=NodeType.CONTAINER,
        children=[h1, h2, edge], metadata=NodeMetadata(kind="city"),
    )
    root = HierarchyNode(
        id="root", label="root", node_type=NodeType.CONTAINER, children=[parent],
    )
    AdaptiveLayoutAlgorithm(auto_size=True).compute(
        TopologyTree(root=root, links=[]), capabilities=_caps(),
    )
    assert edge.geometry is not None
    assert h1.geometry is not None
    assert h2.geometry is not None
    # left-edge x must be strictly less than every other regular child's x
    assert edge.geometry.x < h1.geometry.x
    assert edge.geometry.x < h2.geometry.x


def test_left_edge_child_with_no_other_regular_children_lays_out() -> None:
    edge = _node("edge", hint="left-edge", node_type=NodeType.INTERNET)
    parent = HierarchyNode(
        id="city:Moscow", label="Moscow", node_type=NodeType.CONTAINER,
        children=[edge], metadata=NodeMetadata(kind="city"),
    )
    root = HierarchyNode(id="root", label="root",
                        node_type=NodeType.CONTAINER, children=[parent])
    AdaptiveLayoutAlgorithm(auto_size=True).compute(
        TopologyTree(root=root, links=[]), capabilities=_caps(),
    )
    assert edge.geometry is not None  # placed without crashing
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/layout/test_left_edge_hint.py -v`

Expected: FAIL — left-edge child currently flows in regular grid order, no
guarantee it is in column 0.

- [ ] **Step 3: Update `_is_bottom_hinted` neighbour function and add `_is_left_edge_hinted`**

In `src/zabbix_automap/layout/adaptive.py:41-51`, after `_is_bottom_hinted`,
add:

```python
def _is_left_edge_hinted(node: ContractsHierarchyNode) -> bool:
    """A node is left-anchored if it carries ``geometry_hint='left-edge'``."""
    return node.metadata.geometry_hint == "left-edge"
```

- [ ] **Step 4: Update `_place_children` to partition children**

In `src/zabbix_automap/layout/adaptive.py:281-349`, replace `_place_children`
with the version below. The new version computes three buckets — `left_edge`,
`regular`, `gateways` — places `left_edge` children in column 0 of the
container's working area, then runs the existing regular grid logic on
`regular`, with cursor offset adjusted to start past the left-edge column,
and finally places gateways at the bottom.

```python
    def _place_children(
        self,
        node: ContractsHierarchyNode,
        rects: dict[int, _Rect],
        host_size: int,
        root_max_columns: int | None,
        *,
        depth: int,
    ) -> None:
        if node.node_type in _LEAF_TYPES:
            return

        left_edge = [c for c in node.children if _is_left_edge_hinted(c)]
        non_left_edge = [c for c in node.children if not _is_left_edge_hinted(c)]
        regular = [c for c in non_left_edge if not _is_bottom_hinted(c)]
        gateways = [c for c in non_left_edge if _is_bottom_hinted(c)]
        padding = self._padding_at_depth(depth)
        node_rect = rects[id(node)]

        # Place left-edge children stacked vertically in the leftmost column.
        left_col_width = 0
        cursor_y = node_rect.y + padding
        for child in left_edge:
            child_rect = rects[id(child)]
            child_rect.x = node_rect.x + padding
            child_rect.y = cursor_y
            left_col_width = max(left_col_width, child_rect.width)
            cursor_y += child_rect.height + padding

        regular_offset_x = left_col_width + padding if left_edge else 0

        cols = self._effective_max_cols(node, len(regular), root_max_columns) if regular else 1

        leaf_children = [c for c in regular if c.node_type in _LEAF_TYPES]
        max_leaf_cell_w = max(
            (self._leaf_cell_width(c, host_size) for c in leaf_children),
            default=0,
        )

        cursor_x = node_rect.x + padding + regular_offset_x
        cursor_y = node_rect.y + padding
        col = 0
        row_height = 0

        for child in regular:
            child_rect = rects[id(child)]
            if child.node_type in _LEAF_TYPES:
                child_rect.x = cursor_x + (max_leaf_cell_w - host_size) // 2
                child_rect.y = cursor_y
                row_height = max(row_height, child_rect.height)
                col += 1
                cursor_x += max_leaf_cell_w + padding
            else:
                child_rect.x = cursor_x
                child_rect.y = cursor_y
                row_height = max(row_height, child_rect.height)
                col += 1
                cursor_x += child_rect.width + padding

            if col >= cols:
                col = 0
                cursor_x = node_rect.x + padding + regular_offset_x
                cursor_y += row_height + padding
                row_height = 0

        if gateways:
            gw_y = (
                node_rect.y
                + node_rect.height
                - padding
                - host_size
                - self._caps.label_below_icon_px
            )
            total_w = sum(rects[id(g)].width for g in gateways) + padding * (len(gateways) - 1)
            gw_x = node_rect.x + (node_rect.width - total_w) // 2
            for gw in gateways:
                gw_rect = rects[id(gw)]
                gw_rect.x = gw_x
                gw_rect.y = gw_y
                gw_x += gw_rect.width + padding

        for child in node.children:
            self._place_children(child, rects, host_size, root_max_columns, depth=depth + 1)
```

- [ ] **Step 5: Update `_compute_size` to widen container by left_col_width**

In the same file, locate the `_compute_size` method (lines ~212-268). The
existing computation already sums child widths via `_grid_dims(regular)`. To
account for the new left-edge column, replace the `regular = [c for c in
node.children if not _is_bottom_hinted(c)]` line with:

```python
        left_edge_children = [c for c in node.children if _is_left_edge_hinted(c)]
        non_left_edge = [c for c in node.children if not _is_left_edge_hinted(c)]
        regular = [c for c in non_left_edge if not _is_bottom_hinted(c)]
        gateways = [c for c in non_left_edge if _is_bottom_hinted(c)]
```

Then, after `reg_w, reg_h = _grid_dims(regular)` and `gw_w, gw_h = _grid_dims(gateways)`,
add:

```python
        left_w = max((rects[id(c)].width for c in left_edge_children), default=0)
        left_h = sum(rects[id(c)].height + padding for c in left_edge_children)
```

And change `inner_w = max(reg_w, gw_w, self._min_container_width - 2 * padding)` to:

```python
        inner_w = max(
            reg_w + (left_w + padding if left_edge_children else 0),
            gw_w,
            self._min_container_width - 2 * padding,
        )
```

And change `inner_h = reg_h + (padding + gw_h + self._caps.label_below_icon_px if gateways else 0)` to:

```python
        inner_h = max(reg_h, left_h)
        inner_h += padding + gw_h + self._caps.label_below_icon_px if gateways else 0
```

- [ ] **Step 6: Run all layout tests + lint + type**

Run: `.venv/bin/pytest tests/unit/layout/ -v && .venv/bin/ruff check src tests && .venv/bin/mypy src/zabbix_automap/layout/`

Expected: PASS, no errors. The two new left-edge tests pass; existing
property tests for nested containers continue to pass (left-edge does not
affect a tree without left-edge children).

- [ ] **Step 7: Commit**

```bash
git add src/zabbix_automap/layout/adaptive.py tests/unit/layout/test_left_edge_hint.py
git commit -m "feat(layout): geometry_hint='left-edge' anchors node in parent's column 0"
```

### Task G.2: Hypothesis property — left-edge x is minimal

**Files:**
- Modify: `tests/unit/layout/test_left_edge_hint.py` (extend with property test)

- [ ] **Step 1: Add the Hypothesis property**

Append to `tests/unit/layout/test_left_edge_hint.py`:

```python
from hypothesis import given
from hypothesis import strategies as st


@given(
    n_left=st.integers(min_value=1, max_value=3),
    n_regular=st.integers(min_value=1, max_value=5),
)
def test_property_left_edge_x_strictly_less_than_regular_x(
    n_left: int, n_regular: int
) -> None:
    edges = [
        _node(f"e{i}", hint="left-edge", node_type=NodeType.INTERNET)
        for i in range(n_left)
    ]
    regs = [_node(f"r{i}") for i in range(n_regular)]
    parent = HierarchyNode(
        id="city", label="city", node_type=NodeType.CONTAINER,
        children=[*regs, *edges], metadata=NodeMetadata(kind="city"),
    )
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER,
                        children=[parent])
    AdaptiveLayoutAlgorithm(auto_size=True).compute(
        TopologyTree(root=root, links=[]), capabilities=_caps(),
    )
    edge_max_x = max(e.geometry.x for e in edges)
    reg_min_x = min(r.geometry.x for r in regs)
    assert edge_max_x < reg_min_x
```

- [ ] **Step 2: Run + lint**

Run: `.venv/bin/pytest tests/unit/layout/test_left_edge_hint.py::test_property_left_edge_x_strictly_less_than_regular_x -v && .venv/bin/ruff check src tests`

Expected: PASS, no errors.

- [ ] **Step 3: Commit**

```bash
git add tests/unit/layout/test_left_edge_hint.py
git commit -m "test(layout): hypothesis property — left-edge.x < regular.x"
```

---

## Phase H — Integration / Round-trip / Property invariants

### Task H.1: Round-trip cases for new server addressing

**Files:**
- Modify: `tests/unit/test_round_trip.py`

- [ ] **Step 1: Append round-trip cases**

In `tests/unit/test_round_trip.py`, locate the existing pattern that exercises
`server_group` (search for `ServerGroupPrimitive` or `server_group` in that
file). Below the existing case, add three new cases mirroring the existing
shape:

```python
def test_round_trip_server_group_public_default() -> None:
    spec = TopologySpec(
        clients=[ClientSpec(name="demo", cities=[CitySpec(
            name="Moscow", location="EU",
            blocks=[ServerGroupPrimitive(count=3, role="app")],
        )])],
    )
    tree, _ = run_round_trip(spec)
    server_nodes = [n for n in walk(tree.root) if n.metadata.host
                    and n.metadata.host.role.value == "app"]
    assert len(server_nodes) == 3
    # All are public-addressed -> attach to :edge cloud
    edge_links = [link for link in tree.links
                  if link.target_id == "internet:Moscow:edge"]
    assert len(edge_links) == 3


def test_round_trip_server_group_private_does_not_attach_to_edge() -> None:
    spec = TopologySpec(
        clients=[ClientSpec(name="demo", cities=[CitySpec(
            name="Moscow", location="EU",
            blocks=[ServerGroupPrimitive(count=2, role="rack", addressing="private")],
        )])],
    )
    tree, _ = run_round_trip(spec)
    edge_links = [link for link in tree.links
                  if link.target_id == "internet:Moscow:edge"]
    assert edge_links == []


def test_round_trip_server_group_public_with_vpn_localnet_dashed_link() -> None:
    spec = TopologySpec(
        clients=[ClientSpec(name="demo", cities=[CitySpec(
            name="Moscow", location="EU",
            blocks=[ServerGroupPrimitive(
                count=2, role="app", addressing="public",
                vpn_localnet="office-net",
            )],
        )])],
    )
    tree, _ = run_round_trip(spec)
    vpn_links = [link for link in tree.links
                 if "vpn_localnet_links" in link.applied_rules]
    assert len(vpn_links) == 2
```

(`run_round_trip` and `walk` are existing helpers in that file; the imports
are already in place.)

- [ ] **Step 2: Run round-trip suite**

Run: `.venv/bin/pytest tests/unit/test_round_trip.py -v`

Expected: PASS, all three new cases plus existing.

- [ ] **Step 3: Commit**

```bash
git add tests/unit/test_round_trip.py
git commit -m "test(round-trip): server_group public/private/vpn_localnet cases"
```

### Task H.2: Property invariants for the rebuilt tree

**Files:**
- Modify: `tests/unit/topology/test_invariants.py`

- [ ] **Step 1: Add the four new invariant assertions**

Append to `tests/unit/topology/test_invariants.py`:

```python
def test_invariant_at_most_two_internet_nodes_per_city(
    rebuilt_tree_factory,
) -> None:
    """For every city container, count INTERNET children <= 2 (`:wan` + `:edge`)."""
    tree = rebuilt_tree_factory()
    for node in walk(tree.root):
        if node.metadata.kind != "city":
            continue
        internet_children = [
            c for c in node.children if c.node_type == NodeType.INTERNET
        ]
        assert len(internet_children) <= 2, (
            f"city {node.id} has {len(internet_children)} internet clouds; "
            f"expected at most 2 ({[c.id for c in internet_children]})"
        )


def test_invariant_no_per_host_internet_clouds(rebuilt_tree_factory) -> None:
    """Regression fence for finding 4: no `internet:host:*` ids."""
    tree = rebuilt_tree_factory()
    for node in walk(tree.root):
        if node.node_type == NodeType.INTERNET:
            assert not node.id.startswith("internet:host:"), (
                f"per-host internet cloud detected: {node.id}"
            )


def test_invariant_every_node_has_kind(rebuilt_tree_factory) -> None:
    """Every non-root node has metadata.kind set (lint-style invariant)."""
    tree = rebuilt_tree_factory()
    for node in walk(tree.root):
        if node.id == "root":
            continue
        if node.node_type == NodeType.HOST or node.node_type == NodeType.GATEWAY:
            # leaf hosts can have None kind today; not strictly required
            continue
        assert node.metadata.kind is not None, f"node {node.id} missing kind"


def test_invariant_localnet_clouds_have_at_least_two_hosts(
    rebuilt_tree_factory,
) -> None:
    """Every LOCALNET cloud has at least 2 host links (threshold rule)."""
    tree = rebuilt_tree_factory()
    cloud_to_link_count: dict[str, int] = {}
    for link in tree.links:
        cloud_to_link_count[link.target_id] = cloud_to_link_count.get(link.target_id, 0) + 1
    for node in walk(tree.root):
        if node.node_type != NodeType.LOCALNET:
            continue
        # Some clouds might still receive only 1 inbound link if a router also
        # attaches; allow that. The threshold applies to the *VM count*.
        # We approximate by: cloud exists -> count of HOST links >= 2.
        host_links = sum(
            1 for link in tree.links
            if link.target_id == node.id
            and (host_node := next((n for n in walk(tree.root) if n.id == link.source_id), None)) is not None
            and host_node.node_type == NodeType.HOST
        )
        if host_links > 0:
            assert host_links >= 2, (
                f"localnet {node.id} has only {host_links} host links; threshold is 2"
            )
```

The fixture `rebuilt_tree_factory` builds a tree from a representative
`TopologySpec` covering routers, hypervisors, server_groups, and a single-VM
subnet. Add it to the fixture file in this test directory if not already
present (mirror the previous Phase's pattern).

- [ ] **Step 2: Run + lint**

Run: `.venv/bin/pytest tests/unit/topology/test_invariants.py -v && .venv/bin/ruff check src tests && .venv/bin/mypy tests/unit/topology/`

Expected: PASS, no errors.

- [ ] **Step 3: Commit**

```bash
git add tests/unit/topology/test_invariants.py tests/unit/topology/conftest.py
git commit -m "test(topology): invariants — <=2 internet clouds/city, kind on every node, localnet>=2"
```

### Task H.3: Visual smoke screenshot update

**Files:**
- Modify: `tests/integration/test_visual_smoke.py`

- [ ] **Step 1: Inspect the existing smoke test**

Run: `cat tests/integration/test_visual_smoke.py`

Note where the test asserts on element/edge counts or labels.

- [ ] **Step 2: Update assertions for the new model**

Edit the smoke test so it asserts:

```python
# (replace any existing assert about per-host internet clouds)
internet_count = page.locator("[data-node-type='internet']").count()
city_count = page.locator("[data-node-kind='city']").count()
assert internet_count <= 2 * city_count, (
    f"too many internet clouds: {internet_count} vs <= 2 * {city_count}"
)

# At least one link must carry the metric template's macro substitution
labels = page.locator("text/.*\\{\\?last\\(/.*\\)\\}.*/").all_inner_texts()
assert any("net.if.in" in label for label in labels), (
    "expected a router link with bandwidth macro, found none"
)
```

(The exact selectors depend on what the smoke test renders today; preserve
the existing locator pattern. Adjust assertion strings accordingly.)

- [ ] **Step 3: Run the smoke test**

Run: `.venv/bin/pytest tests/integration/test_visual_smoke.py -v`

Expected: PASS. If the integration stack is not running, the test should
auto-start it (per `scripts/test-integration.sh`).

- [ ] **Step 4: Commit**

```bash
git add tests/integration/test_visual_smoke.py
git commit -m "test(visual): smoke asserts <=2 internet clouds/city + bandwidth macro present"
```

---

## Phase I — Documentation

### Task I.1: CLAUDE.md updates

**Files:**
- Modify: `CLAUDE.md`

- [ ] **Step 1: Update the `topology_spec block types` table**

In `CLAUDE.md`, locate the `### topology_spec block types (generator vocabulary)`
section. Replace the `server_group` row in the table with:

```markdown
| `server_group` | `count`, `role`, `addressing` (`public`/`private`, default `public`), `vpn_localnet` | N server hosts. `addressing=public` allocates from `203.0.113.0/24` (TEST-NET-3) and creates a city-level `:edge` Internet cloud link; `addressing=private` keeps `10.99.99.x` for legacy rack scenarios. `vpn_localnet=<segment>` adds a dashed link to the matching localnet cloud (or serving router fallback). When `count > 1`, hosts are grouped in a `Dedicated <Role>s` container. |
```

Add a new sub-section after the table:

```markdown
### Internet cloud model

Every city has at most two consolidated Internet clouds (rule
`internet.clouds`):

- `internet:<city>:wan` — single cloud terminus for **all** routers in the
  city. Each router→cloud link carries bandwidth metric labels
  (`net.if.in[...]` / `net.if.out[...]`) populated by the
  `metric_stamping` rule using items prefetched in `Pipeline.run`.
- `internet:<city>:edge` — single cloud terminus for **all** non-router
  internet-facing hosts (hypervisors, internet-facing VMs by
  `extras.internet_facing=true`, `addressing=public` servers). Anchored at
  the city's left edge via `geometry_hint='left-edge'` so its links don't
  cross the layout.

The two clouds are independent terminals — no inter-cloud link.

### Localnet cloud threshold

`localnet.placement` creates a `localnet:<container>` cloud only when the
subnet has 2+ hosts. With one host, the host's existing direct link to its
serving router is sufficient; introducing a cloud would just add noise.
The same threshold drives the `vpn_localnet_links` target choice: 2+
hosts → cloud target, 1 host → router target.
```

- [ ] **Step 2: Commit**

```bash
git add CLAUDE.md
git commit -m "docs(claude): document server_group addressing + internet cloud model"
```

### Task I.2: docs/architecture.md updates

**Files:**
- Modify: `docs/architecture.md`

- [ ] **Step 1: Append two new sections**

Append to the end of `docs/architecture.md`:

```markdown
## Internet cloud model (post 2026-05)

The first iteration of `internet.clouds` produced one cloud per
internet-facing host, leading to large maps with many duplicated icons. The
current rule consolidates these to **at most two clouds per city**:

- `internet:<city>:wan` — bandwidth-labelled router uplink terminus.
- `internet:<city>:edge` — non-router internet exposure terminus, anchored
  at the city's left column.

The two clouds are independent (no inter-cloud link). Routers attach to
`:wan`, hypervisors and internet-facing servers attach to `:edge`. Layout
uses `geometry_hint="left-edge"` to keep `:edge` in the city's first
column so its links don't cross other producers.

## Metric stamping (pre-fetch pattern)

`metric_stamping` is a pure-data topology rule: it does not call
`MonitoringSource`. Instead, `Pipeline.run` prefetches WAN items for every
router after enrichment and stores them in `EnrichedHost.extras['wan_items']`
as `ResolvedField[tuple[ItemRef, ItemRef]]`. The rule then reads those
ItemRefs and stamps them on the matching `host:<id> -> internet:<city>:wan`
link. This keeps rules I/O-free (testable with no FakeMonitoringSource) and
restricts network calls to the pipeline orchestration layer.

Item key resolution (`sources/wan_items.py`) consults the host macro
`{$AUTOMAP_WAN_IF}` first; falls back to per-template defaults
(Linux → `net.if.in[eth0]/out[eth0]`, MikroTik SNMP →
`ifHCInOctets[ether1]/ifHCOutOctets[ether1]`).
```

- [ ] **Step 2: Commit**

```bash
git add docs/architecture.md
git commit -m "docs(architecture): internet cloud model + metric stamping pre-fetch"
```

### Task I.3: docs/plugins.md kind requirement

**Files:**
- Modify: `docs/plugins.md`

- [ ] **Step 1: Add the kind requirement section**

In `docs/plugins.md`, locate the topology rule author section. Add a
sub-section:

```markdown
### NodeMetadata.kind is required

Every rule that creates a node via `ctx.add_node(...)` or
`ctx.ensure_container(...)` MUST set `NodeMetadata.kind` to a stable string
identifying the structural class of the node. Default render policy and
downstream rules rely on `kind` to locate nodes without parsing labels.

Conventions in use:

- `kind="city"` — top-level location container.
- `kind="hypervisor_cluster"` — hypervisor cluster container.
- `kind="dedicated_servers"` — dedicated servers container (count > 1).
- `kind="subnet_localnet"` — localnet cloud node inside a subnet container.
- `kind="internet_cloud"` — `:wan` or `:edge` Internet cloud node.

When extending the vocabulary, keep `kind` snake_case and document the new
value here.
```

- [ ] **Step 2: Commit**

```bash
git add docs/plugins.md
git commit -m "docs(plugins): document NodeMetadata.kind requirement + vocabulary"
```

### Task I.4: config.example.yaml + config.local.yaml

**Files:**
- Modify: `config.example.yaml`
- Modify: `config.local.yaml`

- [ ] **Step 1: Add a server_group example with public addressing + VPN**

In `config.example.yaml`, in the `topology_spec` section, add (or update) one
sample block:

```yaml
- type: server_group
  count: 5
  role: app
  addressing: public            # default; alternative: "private"
  vpn_localnet: office-net      # optional; segment must exist elsewhere in the topology
# Legacy rack scenario (kept for hardware-router infra; rare):
- type: server_group
  count: 3
  role: rack
  addressing: private
```

- [ ] **Step 2: Update `config.local.yaml` (the demo config)**

In `config.local.yaml`, change one `server_group` block to demonstrate
`addressing: public` and one to demonstrate `vpn_localnet`. Match the
current local topology shape.

- [ ] **Step 3: Run the generator dry-run to verify YAML parses**

Run: `.venv/bin/zabbix-automap generate --config config.local.yaml --dry-run --yes 2>&1 | head -40`

Expected: prints the planned host list without errors.

- [ ] **Step 4: Commit**

```bash
git add config.example.yaml config.local.yaml
git commit -m "docs(config): example + local YAML use server_group public/private + vpn_localnet"
```

---

## Phase J — Final QA

### Task J.1: Run full QA gate, fix drift

**Files:** none modified directly; only fixes if QA finds real issues.

- [ ] **Step 1: Run full QA**

Run: `bash scripts/qa.sh`

Expected: GREEN on ruff (lint + format), mypy strict, pylint 10/10, bandit
`-ll`, vulture min-confidence 80, deptry, pip-audit (advisories don't block),
pytest with `--cov-fail-under=90`.

- [ ] **Step 2: If a check fails**

For each failing check, fix the underlying issue (NO suppressions). Common
drift candidates after this refactor:

- **vulture**: unused imports left over from old `internet.clouds`
  per-host code. Remove them.
- **mypy**: untyped `extras` access in new code. Use `ResolvedExtras`.
- **pylint**: too-many-locals in the rewritten `InternetCloudsRule` if the
  helper functions weren't extracted as proposed. Re-extract.

After every fix, re-run `bash scripts/qa.sh` until green.

- [ ] **Step 3: Commit any fixes**

```bash
git add <files-changed>
git commit -m "chore(qa): post-refactor lint/type/coverage drift fixes"
```

### Task J.2: End-to-end demo + screenshot review

**Files:** none modified.

- [ ] **Step 1: Bring up the Zabbix stack**

Run: `bash scripts/stack-up.sh`

Expected: stack reports ready.

- [ ] **Step 2: Generate test data**

Run: `bash scripts/generate.sh --config config.local.yaml --seed 42`

Expected: hosts created in Zabbix; report lists counts by primitive type.

- [ ] **Step 3: Push synthetic metric values**

Run: `.venv/bin/zabbix-automap metrics --config config.local.yaml --snapshot`

Expected: metrics pushed; renderer is unaffected by this step but the live
map will pick up `last()` macro values from these items.

- [ ] **Step 4: Build maps**

Run: `bash scripts/map.sh --config config.local.yaml`

Expected: per-client + admin overview maps printed.

- [ ] **Step 5: Capture screenshots**

Run: `bash scripts/test-visual.sh -k smoke`

Expected: screenshots saved under `tests/integration/screenshots/`.
Manual review: open admin-overview.png and any per-client.png and verify:

- Internet clouds render as **cloud icons**, not Server fallback.
- Each city shows **at most two** Internet nodes (`:wan` + `:edge`).
- Bandwidth labels appear on **router→`:wan`** links (e.g., text
  containing `Bps`).
- `Dedicated <Role>s` container appears with **distinct color** when
  `count > 1`; single dedicated server sits at city level (no container).
- Single-host subnets do **not** show a localnet cloud.
- `vpn_localnet` server has a **dashed link** to localnet/router.
- Element-status iconid_* slots are populated (visible only when status
  changes; no regression test, but verify by stopping a host in Zabbix
  and reloading the map).

- [ ] **Step 6: Stop the stack**

Run: `bash scripts/stack-down.sh`

- [ ] **Step 7: Commit screenshots**

```bash
git add tests/integration/screenshots/
git commit -m "test(visual): refresh screenshots after map visual follow-ups"
```

---

## Definition of Done (mirrors spec)

- [ ] All 30 tasks shipped; branch ready to merge.
- [ ] `scripts/qa.sh` green: ruff (check + format-check), mypy strict (no
      suppressions), pylint 10/10, bandit `-ll`, vulture min-confidence 80,
      deptry, pip-audit (advisories don't block), pytest with
      `--cov-fail-under=90`.
- [ ] No `# type: ignore`, `# noqa`, `# pylint: disable`, `# nosec`,
      `# pragma: no cover` added anywhere under `src/`.
- [ ] Demo on Zabbix 7.x stack reproduces the eight expected effects above.
- [ ] CLAUDE.md, docs/architecture.md, docs/plugins.md,
      config.example.yaml, config.local.yaml updated.
- [ ] Visual smoke screenshot reviewed and committed.
