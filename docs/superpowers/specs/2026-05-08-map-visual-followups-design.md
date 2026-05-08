# Map Visual Follow-ups — Design

**Date:** 2026-05-08
**Status:** Approved (brainstorming)
**Predecessor:** `2026-05-08-topology-followups-design.md` (closed)

## Goal

Address eight visual and semantic gaps identified after running the post-refactor
demo against a live Zabbix 7.x instance:

1. **Cloud icon falls back to Server.** Stock Zabbix has `Cloud_(24/64/96/128)`
   but no `Cloud_(48)`; current `_resolve_icon` ladder misses and returns
   `Server_(48)` (image id 149) for every Internet/Localnet cloud.
2. **Speed labels missing on links.** `LinkVisual.metric_template` plumbing
   reaches the renderer (Phase F.1 of the prior refactor), but no rule populates
   `link.in_metric/out_metric`, so every link comes out unlabeled.
3. **`ElementMatcher` matches on `label`.** Default render policy decides
   "is this a cloud" by string-matching the label `"Internet"` / `"Localnet"`,
   which is brittle (any localised label breaks matching).
4. **Per-host Internet clouds clutter every city.** `InternetCloudsRule` creates
   one `internet:<host_id>` per internet-facing host. For a city with one router
   and four internet-facing VMs you get five "Internet" icons.
5. **`server_group` is not visually distinct.** Hosts from `ServerGroupPrimitive`
   render identically to hypervisor cluster VMs, with no container framing.
6. **Server addressing is unrealistic.** Generator hard-codes
   `ip=10.99.99.{i+1}` (private RFC 1918) for every server in a `server_group`,
   regardless of intent. In real production a "server" is most often a
   dedicated/colo machine with a public IP, optionally tunnelled into a localnet
   via VPN.
7. **No status indicator.** Element visuals carry one icon for all states; the
   renderer fills `iconid_off/disabled/maintenance/on` with the same image, so
   Zabbix has nothing to switch when the host status changes.
8. **Localnet clouds appear for single-host segments.** A segment with one host
   gets a full `localnet:<segment>` cloud node, which is visual noise.

The unifying outcome: fewer cloud nodes, semantically anchored close to their
producer, with bandwidth metrics on the one link that carries them; cleaner
distinction between dedicated servers and clustered VMs; richer rendering by
`NodeMetadata.kind` rather than label-string heuristics; and a documented effect
on layout/scale.

## Non-Goals

- No new layout algorithm. `AdaptiveLayoutAlgorithm` stays; we add **one** new
  `geometry_hint` value (`"left-edge"`) and one new internal node type concept
  (city-level shared internet clouds), nothing more.
- No new monitoring backend. Pre-fetch of WAN items uses
  `ZabbixMonitoringSource.fetch_items` (already exists, currently uncalled).
- No backwards-compatibility shims. This is a coherent breaking change to the
  topology vocabulary and render policy; defaults are updated in lock-step.
- No multi-VPN per server group. `vpn_localnet` is a single optional segment
  name. Multi-VPN can be added later as `list[str]` without changing the
  semantic model.
- Status icons stay as native Zabbix trigger switching. We do not add overlay
  status nodes to the map.

## Architecture Overview

The eight findings split into three layers, all already present in the
pipeline. None require a new layer or new Protocol.

```
config.yaml
    │
    ▼
ZabbixMonitoringSource ─► fetch_items() pre-fetch (D)
        │                       │
        ▼                       ▼
  RawHostFacts          (router-only WAN items)
        │                       │
        ▼                       ▼
  MetadataEnricher ─► EnrichedHost.extras["wan_items"]: ResolvedField[list[ItemRef]]
        │
        ▼
  ClientScope
        │
        ▼
  TopologyEngine
    ├─ initial_placement
    ├─ router_*
    ├─ hypervisor_subnet_subblocks
    ├─ localnet_placement       (C: ≥2 hosts gate)
    ├─ internet_clouds          (B: rewritten — :wan / :edge per city)
    ├─ dedicated_servers        (A: NEW — container if count>1, single at city)
    ├─ vpn_localnet_links       (A: NEW — dashed link for dedicated servers)
    ├─ metric_stamping          (D: NEW — stamp ItemRef on router→:wan link)
    └─ internet_peer_links
        │
        ▼
  AdaptiveLayoutAlgorithm  (H: handle "left-edge" hint)
        │
        ▼
  RenderPolicy (F: kind-based ElementMatcher; G: 4-state ElementVisual)
        │
        ▼
  ZabbixSysmapRenderer
    ├─ _resolve_icon  (E: closeness-aware ladder)
    └─ apply 4-state icons (G: native trigger switching)
```

## Detailed Design

### A. Server addressing semantics (`ServerGroupPrimitive` extended)

**Contract.** `src/zabbix_automap/contracts/primitives.py`:

```python
class ServerGroupPrimitive(TopologyPrimitive):
    type: Literal["server_group"] = "server_group"
    count: int
    role: str = "server"
    addressing: Literal["public", "private"] = "public"  # NEW
    vpn_localnet: str | None = None                      # NEW
```

**Generator (`generator/factories/server_group.py`).**

- `addressing="public"` (default): IP from `203.0.113.0/24` (TEST-NET-3, RFC 5737).
  Slot allocation: `203.0.113.{(group_index*16) + i + 1}` where `group_index` is
  a deterministic ordinal of the (city, role) pair within the run. Tag
  `automap.addressing=public`.
- `addressing="private"`: existing `10.99.99.{i+1}` behavior. Tag
  `automap.addressing=private`. Documented as legacy/rack scenario.
- `vpn_localnet="<segment>"` (any addressing mode): tag
  `automap.vpn_localnet=<segment>`. Generator does **not** validate that the
  segment exists elsewhere in the topology spec — that is the builder's
  responsibility (warning, not error).
- Hostname unchanged: `<role>-<city3>-<NN>`.
- Macros: when `addressing=public` add `{$AUTOMAP_PUBLIC_IF}=eth0` and keep
  `{$LINK_IF}=eth0`. When `addressing=private` only `{$LINK_IF}=eth0`.
  When `vpn_localnet` is set add `{$AUTOMAP_VPN_IF}=tun0`.
- Inventory `host_networks` field (currently empty): when `addressing=public`
  set to `203.0.113.0/24`; when `addressing=private` to `10.99.99.0/24`.
- `RouterPrimitive` is unchanged (still has its own `os_type`/`peer_cities`).

**Topology rules (builder side).**

- New `dedicated_servers` rule (`topology/rules/dedicated_servers.py`,
  priority `120`, after `initial_placement` priority `100`):
  - Detect server hosts via `automap.primitive=server` tag (already standard).
  - Group by `(city, role)`.
  - When `count(group) > 1`: create container node `dedicated:<city>:<role>`
    with `NodeMetadata(kind="dedicated_servers")`; reparent group hosts into it.
  - When `count(group) == 1`: leave host at city level (no container).
  - Round-trip parity: pure read of tags, no side-effects on monitoring.
- New `vpn_localnet_links` rule (priority `220`, after `internet.clouds`):
  - Read tag `automap.vpn_localnet` from each server host.
  - For each tagged host, look up the localnet target:
    - If segment has ≥2 hosts → target is `localnet:<segment>` cloud
      (already created by `localnet_placement`).
    - If segment has 1 host → target is the host's serving router
      (resolved via existing `router_subnet_references` link map; if not found,
      log a `RuleFailure` and skip).
  - Add link with `LabelPlacement.LINK_LINE`, `style="dashed"` (new
    `LinkVisual.style` value — currently `"solid"` is implicit), label template
    `VPN: <segment>`.

**Render policy.**

- Default policy gains rule `name="dedicated_servers_container"` with
  `match_node_metadata_kind="dedicated_servers"`, `background_color="F4F0FF"`,
  `border_color="9070C0"`. Visually distinct from the cluster container
  (`EAF4FF/5A8AC6`).
- Server hosts inside the container use the same `Server` icon as today.
- Dashed-link styling: `LinkVisual.style="dashed"` is mapped in the renderer to
  the Zabbix sysmap link's dashed `drawtype` (numeric value resolved against
  the running Zabbix server's API enum at implementation time, not hard-coded
  in the spec).

### B. Internet clouds — max two shared clouds per city

**Replace `InternetCloudsRule` (priority `200`) entirely.** The rewrite reads:

```python
# pseudocode
for city in cities_in_topology(ctx):
    routers = [h for h in hosts_in_city(city) if h.role == "router"]
    edge_hosts = [h for h in hosts_in_city(city)
                  if is_internet_facing_non_router(h)]

    if routers:
        wan_id = f"internet:{city}:wan"
        ctx.add_node(HierarchyNode(
            id=wan_id, label="Internet", node_type=INTERNET,
            metadata=NodeMetadata(kind="internet_cloud"),
        ), parent_id=city_container_id)
        for r in routers:
            ctx.add_link(host_node_id(r), wan_id,
                         label_placement=LabelPlacement.LINK_LINE)
            # metric_stamping rule will fill in_metric/out_metric later

    if edge_hosts:
        edge_id = f"internet:{city}:edge"
        ctx.add_node(HierarchyNode(
            id=edge_id, label="Internet", node_type=INTERNET,
            metadata=NodeMetadata(
                kind="internet_cloud",
                geometry_hint="left-edge",
            ),
        ), parent_id=city_container_id)
        for h in edge_hosts:
            ctx.add_link(host_node_id(h), edge_id,
                         label_placement=LabelPlacement.NODE)
```

Definitions:
- `is_internet_facing_non_router(h)`: host is **not** role `router`, **and**
  matches one of: role is `hypervisor`, role is `vm` and tag
  `automap.internet_facing=true`, role is `server` and `addressing=public`.
- `cities_in_topology(ctx)`: derived from existing city container nodes
  (`NodeMetadata.kind="city"`, set in `initial_placement`).

The previous per-host `internet:<host_id>` clouds disappear. No chain
between `:wan` and `:edge` — they are independent terminals representing
"router uplink" vs "edge exposure".

### C. Localnet threshold ≥2

**Modify `LocalnetPlacementRule`.** Currently the rule creates a
`localnet:<segment>` cloud whenever any host references the segment. Add a
gate: only create the cloud when the segment has **≥ 2** hosts attached. For
single-host segments, hosts retain their existing direct link to the serving
router (which already exists via `router_subnet_references`); no localnet cloud
is added.

The same threshold applies to the VPN-localnet target resolution in (A).

### D. Metric stamping (pre-fetch + new rule)

**Pre-fetch (pipeline-level, no I/O in rules).**
`src/zabbix_automap/pipeline.py`:

After enrichment and before `TopologyEngine.build`, walk `enriched` once and
for every host with `role.value == "router"` (resolved via the role
ResolvedField) call:

```python
items = self._source.fetch_items(host.raw.host_id, key_pattern=...)
host.extras["wan_items"] = ResolvedField(
    value=tuple(items),
    source="zabbix.fetch_items",
    confidence=1.0,
    detail=f"prefetch for router {host.raw.host_id}",
)
```

Note: `EnrichedHost` is `frozen=True`, so the pipeline rebuilds the host with
`dataclasses.replace` and an updated `extras` dict. Existing `extras` keys are
preserved.

**Item key resolution.** A new helper module
`src/zabbix_automap/sources/wan_items.py`:

```python
def resolve_wan_item_keys(host: EnrichedHost) -> tuple[str, str]:
    """Return (in_key, out_key) for this router's WAN interface.

    Resolution order (first match wins):
    1. Macro {$AUTOMAP_WAN_IF} present:
       - Linux template:    net.if.in[<wan_if>], net.if.out[<wan_if>]
       - MikroTik SNMP:     ifHCInOctets[<wan_if>], ifHCOutOctets[<wan_if>]
    2. Template-specific default:
       - Linux:              net.if.in[eth0], net.if.out[eth0]
       - MikroTik SNMP:      ifHCInOctets[ether1], ifHCOutOctets[ether1]
    """
```

The function inspects `host.raw.macros` for `{$AUTOMAP_WAN_IF}` and
`host.raw.tags` (or template list, derivable from `groups`/`templates` already
in `RawHostFacts`) for OS/template detection. Pure function, deterministic.

The pipeline calls `fetch_items` with the resolved keys and stores the two
`ItemRef` instances as a tuple **ordered as `(in, out)`** (or empty tuple on
failure — failure is non-fatal). `metric_stamping` indexes by position
(`value[0]` = inbound, `value[1]` = outbound) without inspecting key strings.

**`metric_stamping` rule.** New `topology/rules/metric_stamping.py`,
priority `250` (after `internet.clouds` at 200):

```python
class MetricStampingRule:
    name = "metric_stamping"
    priority = 250

    def applies_to(self, hosts):
        return any(h.role and h.role.value == "router" for h in hosts)

    def execute(self, ctx, params):
        for host in ctx.hosts:
            if not host.role or host.role.value != "router":
                continue
            wan_items = ResolvedExtras(host.extras).raw.get("wan_items")
            if wan_items is None or not wan_items.value:
                continue  # no items prefetched, skip silently
            in_ref, out_ref = wan_items.value[0], wan_items.value[1]
            host_node_id = f"host:{host.raw.host_id}"
            wan_cloud_id = f"internet:{host.city.value}:wan"
            link = ctx.find_link(host_node_id, wan_cloud_id)
            if link is None:
                continue
            link.in_metric = in_ref
            link.out_metric = out_ref
            link.metric_template = "${in}\\n${out}"
```

`ctx.find_link(source_id, target_id)` is a thin helper (1-line linear scan;
acceptable for current link counts; can be indexed later if needed).

### E. Cloud icon fix — closeness-aware `_resolve_icon`

**`renderers/zabbix_sysmap.py`.**

Replace the current single-string image index `dict[str, str]` with a
size-aware index `dict[str, list[tuple[int, str]]]`, populated once in
`_prefetch_images`:

```python
# during prefetch:
for image in image_list:  # full Zabbix image library
    name, size = _split_icon_name(image["name"])  # "Cloud_(64)" → ("Cloud", 64)
    self._image_index.setdefault(name, []).append((size, image["imageid"]))
for entries in self._image_index.values():
    entries.sort(key=lambda t: t[0])

# resolve:
def _resolve_icon(self, icon_name: str, size: int) -> str:
    entries = self._image_index.get(icon_name)
    if not entries:
        return _ICON_FALLBACK_IMAGEID
    # closest by absolute size delta, ties broken by prefer-larger
    return min(
        entries,
        key=lambda t: (abs(t[0] - size), -t[0]),
    )[1]
```

For requested `("Cloud", 48)` and library `[(24,..),(64,..),(96,..),(128,..)]`,
distances are `[24, 16, 48, 80]` → 64 wins (closest). `Server_(48)` fallback
goes away for clouds; clouds now look like clouds.

`_ICON_FALLBACK_IMAGEID` retained for the fully-missing-icon-name case.

### F. kind-based ElementMatcher

**Contract (`render_policy/types.py` or equivalent).** Extend `ElementRule`:

```python
@dataclass(frozen=True)
class ElementRule:
    name: str
    visual: ElementVisual
    match_node_type: NodeType | None = None
    match_role: str | None = None
    match_node_metadata_kind: str | None = None  # NEW
```

Matching priority (most specific wins): `kind` > `role` > `node_type` > unmatched.

**Default policy update (`render_policy/defaults.py`).** Replace label-based
matching for clouds and containers with kind-based matching:

| Rule | Match | Notes |
|---|---|---|
| `internet_cloud` | `kind="internet_cloud"` | replaces label-string match |
| `localnet_cloud` | `kind="localnet_cloud"` | replaces label-string match |
| `hypervisor_cluster` | `kind="hypervisor_cluster"` | container colors |
| `dedicated_servers` | `kind="dedicated_servers"` | NEW container, distinct color |
| `subnet` | `kind="subnet"` | for HypervisorCluster sub-blocks |
| `host_with_ip` | `node_type=HOST` | unchanged |
| `gateway_with_ip` | `node_type=GATEWAY` | unchanged |

Lint-style invariant: every existing rule that creates a node (`add_node`,
`ensure_container`) MUST set `NodeMetadata.kind`. A property test in
`tests/unit/topology/test_invariants.py` walks the built tree and asserts
every non-root node has a non-`None` `kind`.

### G. Native trigger-status icons

**Contract.** `ElementVisual` (currently single `icon_id: str`) extended:

```python
@dataclass(frozen=True)
class ElementVisual:
    icon_id: str           # default / "OK" state — currently named `icon_id`
    icon_off: str | None = None    # NEW; falls back to icon_id when None
    icon_disabled: str | None = None
    icon_maintenance: str | None = None
    label_template: str = "${label}"
    background_color: str | None = None
    border_color: str | None = None
```

**Renderer mapping.** `_render_element`:

```python
elt["iconid_off"]         = self._resolve_icon(visual.icon_id, size)
elt["iconid_on"]          = self._resolve_icon(visual.icon_id, size)
# the four below fall back to icon_id when None:
elt["iconid_disabled"]    = self._resolve_icon(visual.icon_disabled or visual.icon_id, size)
elt["iconid_maintenance"] = self._resolve_icon(visual.icon_maintenance or visual.icon_id, size)
```

(Note: in the current code `iconid_off` is the only one set; we now set all
four. Naming in `ElementVisual` keeps `icon_id` as the default to avoid a
sweeping rename, with three optional override slots.)

**Default policy.** All four states resolve to the same icon by default — no
visual change unless a custom policy overrides. Future role-specific overrides
(e.g., `Router` red on disabled) live in user policy.

### H. Layout — `geometry_hint="left-edge"`

**`AdaptiveLayoutAlgorithm`.** Existing hint values: `None` (default flow),
`"bottom"` (anchor at bottom row of parent). Add `"left-edge"`: anchor at
**first column** of parent's grid, all other children flow to the right of it.

Implementation sketch (`layout/adaptive.py`):

- During grid layout of a parent's children, partition children into three
  buckets by `metadata.geometry_hint`: `left-edge`, `default` (None), `bottom`.
- Place `left-edge` children in column 0 (one per row, top-down).
- Place `default` children starting from column 1 (or column 0 if no
  left-edge).
- Place `bottom` children in the bottom row spanning available columns
  (existing behavior).
- No-overlap invariant unchanged; property tests already cover it.

The `:edge` cloud uses `geometry_hint="left-edge"`, lives at city-container
level, becomes the leftmost child of the city. The `:wan` cloud has no hint
(default flow).

### I. Documentation updates

- `CLAUDE.md` `topology_spec block types` table: add `addressing` and
  `vpn_localnet` columns to the `server_group` row; explain when the
  `Dedicated Servers` container appears.
- `docs/architecture.md` (main architecture doc): new section "Internet cloud
  model" describing per-city `:wan` and `:edge` clouds, the rationale
  (per-producer placement vs single-cloud spaghetti), and the localnet ≥2
  threshold. New section "Metric stamping" describing the pre-fetch pattern.
- `config.example.yaml`: a `server_group` block with `addressing: public` and
  `vpn_localnet: office-net`, plus a comment block explaining the legacy
  `addressing: private` mode.
- `docs/plugins.md`: reference the new `kind` requirement on every
  `add_node`/`ensure_container` call; example in the rule-author guide.

## Data Flow Summary

| Stage | Reads | Produces |
|---|---|---|
| `Pipeline.fetch` | `config.source` | `RawHostFacts[]` |
| `Pipeline.enrich` | `RawHostFacts[]` | `EnrichedHost[]` |
| **Pipeline.prefetch_wan_items** (NEW) | `EnrichedHost[]`, `MonitoringSource` | `EnrichedHost[]` with `extras["wan_items"]` for routers |
| `TopologyEngine.build` | `EnrichedHost[]`, rules | `BuildReport(tree, rule_failures)` |
| `Layout` | `tree`, `RendererCapabilities` | `LayoutResult` |
| `RenderPolicy.apply` | `LayoutResult` | `RenderPlan` (kind-based matching) |
| `Renderer.render` | `RenderPlan`, image library | `RenderedMap` (4-state icons, closeness-aware resolve) |

## Error Handling

- **`fetch_items` raises (network/auth)**: pipeline catches, logs WARN, leaves
  `extras` without `wan_items`. `metric_stamping` skips silently. Map renders
  with unlabeled router→`:wan` link (graceful degradation).
- **`vpn_localnet` references unknown segment**: `vpn_localnet_links` rule
  records a `RuleFailure(error_type="unknown_segment", ...)` and skips. Build
  succeeds.
- **Cluster has 0 internet-facing children**: `internet_clouds` rule does not
  create `:edge` for that city (existing behavior preserved for the case
  with no edge hosts).
- **Single dedicated server (count=1)**: no container created; server stays at
  city level. `vpn_localnet` link, if any, originates from the host node.

## Testing Strategy

- **Unit tests per rule**:
  - `tests/unit/topology/rules/test_dedicated_servers.py` — count=1 (no
    container), count=N (container), tags propagate.
  - `tests/unit/topology/rules/test_vpn_localnet_links.py` — segment with ≥2
    hosts (link to cloud), segment with 1 host (link to router), unknown
    segment (rule failure).
  - `tests/unit/topology/rules/test_metric_stamping.py` — fake host with
    `extras["wan_items"]` populated → link gets ItemRef; no extras → link
    unchanged.
  - `tests/unit/topology/rules/test_internet_clouds_rewrite.py` — city with
    routers only → only `:wan`; city with edge only → only `:edge`; city
    with both → both clouds, no inter-cloud link; per-host clouds **not**
    created (regression fence).
  - `tests/unit/topology/rules/test_localnet_threshold.py` — 1 host
    (no cloud, direct router link), 2 hosts (cloud created), 3+ hosts (cloud).
- **Round-trip**: `tests/unit/test_round_trip.py` extended with three
  `server_group` cases (public, private, public+vpn_localnet).
- **Property invariants** (`tests/unit/topology/test_invariants.py`):
  - Every node has `metadata.kind != None` (post-build).
  - Each city has at most one `:wan` cloud and at most one `:edge` cloud.
  - No `internet:<host_id>` nodes exist (regression fence for finding 4).
- **Renderer**: `tests/unit/renderers/test_resolve_icon_closeness.py` —
  request `("Cloud", 48)` against a fake library missing 48 → returns 64;
  request `("Server", 48)` → returns 48 unchanged.
- **Renderer**: `tests/unit/renderers/test_native_trigger_icons.py` — element
  has all four `iconid_*` populated; missing override falls back to default.
- **Layout property**: `tests/unit/layout/test_left_edge_hint.py` —
  Hypothesis: every `left-edge` child has `x == parent.x + padding`; no
  overlap; `default` children all have `x > left_edge_max_x`.
- **Visual smoke** (`tests/integration/test_visual_smoke.py`): snapshot the
  per-city DOM and assert: ≤2 internet nodes per city, ≥1 link with
  metric-template label macro, dedicated-servers container present when
  generator emits count>1.
- **Generator**: `tests/unit/generator/factories/test_server_group.py` —
  `addressing=public` → IPs in 203.0.113.0/24; `addressing=private` → IPs
  in 10.99.99.0/24; `vpn_localnet` → tag set.
- **Coverage gate**: 90% (unchanged from current QA).

## Migration / Breaking Changes

This is a coherent breaking change. Consumers running existing
`config.local.yaml` will get:

- New IPs for any `server_group` host (was 10.99.99.x, now 203.0.113.x by
  default). To preserve old behavior add `addressing: private` to the YAML.
- Internet clouds reduced from N per city to ≤2 per city. Map URLs (Zabbix
  sysmap IDs) survive (idempotent renderer keyed by name).
- `LinkVisual.style` is a new field with default `"solid"` — existing
  serialised maps unaffected.
- `ElementVisual.icon_off/disabled/maintenance` are new optional fields —
  defaults preserve current rendering when unset.

No back-compat shims. `config.example.yaml` updates document the new keys.

## Out of Scope (Documented for Future Work)

- Multi-VPN per server group (`vpn_localnet: list[str]`).
- Custom icon palettes (only stock Zabbix images today).
- Per-role native trigger-status icons (e.g., distinct red/green icons for
  routers in error vs OK).
- Adaptive consolidation of `:wan` and `:edge` into a single cloud when the
  city has no edge hosts.
- Latency/jitter metrics on links (only bandwidth `${in}/${out}` for now).

## Phase Order (for implementation plan)

1. **Contracts**: extend `ServerGroupPrimitive`, add `geometry_hint="left-edge"`,
   add `match_node_metadata_kind` and `ElementVisual` 4-state fields, add
   `LinkVisual.style`.
2. **Generator**: rewrite `ServerGroupFactory` for public/private addressing
   and VPN tags; add `wan_items` resolver for routers.
3. **Pipeline**: prefetch `wan_items` into router `extras`.
4. **Topology rules**: rewrite `internet.clouds`; add `dedicated_servers`,
   `vpn_localnet_links`, `metric_stamping`; modify `localnet_placement` for
   ≥2 threshold.
5. **Renderer**: closeness-aware `_resolve_icon`; native trigger icon
   plumbing; dashed-link drawtype.
6. **Render policy defaults**: kind-based matching, `dedicated_servers`
   container rule.
7. **Layout**: `left-edge` hint handling.
8. **Tests**: per-rule, round-trip, property invariants, layout property,
   visual smoke, generator.
9. **Documentation**: CLAUDE.md, architecture.md, plugins.md,
   config.example.yaml.
10. **Final QA**: full `scripts/qa.sh` green; demo end-to-end with new config
    snippets in `config.local.yaml`; manual screenshot review.

## Definition of Done

- All 10 phases shipped, branch merged.
- 90%+ coverage, all QA gates green (ruff, mypy, pylint, bandit, vulture,
  deptry, pip-audit, pytest).
- No suppressions added (`# type: ignore`, `# noqa`, `# pylint: disable`,
  `# nosec`, `# pragma: no cover`).
- Demo run on Zabbix 7.x stack produces:
  - Internet clouds rendered as actual cloud icons (not Server fallback).
  - At most 2 internet nodes per city (`:wan` + `:edge`, either may be absent).
  - Bandwidth labels visible on every router→`:wan` link.
  - Dedicated-servers container with distinct color when `count>1`.
  - Single dedicated server sits loose at city level when `count==1`.
  - Localnet cloud absent for single-host segments.
  - Dashed VPN link from dedicated server to localnet cloud or router.
  - Element status icons populate four iconid slots.
- Documentation updated: CLAUDE.md, architecture.md, plugins.md,
  config.example.yaml.
- Visual smoke test screenshot reviewed and committed.
