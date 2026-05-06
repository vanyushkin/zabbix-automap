# Cloud Connectivity, French Transit Router & Visual Chaos Tests

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add internet/localnet cloud nodes with throughput labels to network maps, introduce a French transit router hub, and run visual tests under both healthy and chaotic metric seeds.

**Architecture:** Three independent parts implemented in order B → A → C. Part B is a pure config change. Part A extends the data model, builder, generator, and renderer to represent cloud connectivity nodes as first-class `HierarchyNode` objects with reference copies at each hierarchy level. Part C parametrises existing visual tests by metrics seed.

**Tech Stack:** Python 3.11+, pydantic v2, zabbix-utils, pytest-playwright, existing project architecture.

---

## Part B: French Transit Router

### Goal
Replace direct Moscow↔Frankfurt and SPb↔Frankfurt peering with a Paris transit hub.

### Topology change
**Before:** Moscow↔Frankfurt, SPb↔Frankfurt  
**After:** Moscow↔Paris, SPb↔Paris, Frankfurt↔Paris, Paris↔(Moscow, SPb, Frankfurt)

### Files changed
- Modify: `config.local.yaml`
- Modify: `tests/integration/conftest.py`

### Config changes

**`config.local.yaml`:**
```yaml
# Moscow block
- type: router
  peer_cities: [Paris]          # was [Frankfurt]
  os_type: snmp

# SPb block
- type: router
  peer_cities: [Paris]          # was [Frankfurt]

# Frankfurt block
- type: router
  peer_cities: [Paris]          # was [Moscow, SPb]

# New city — France/Paris
- location: France
  city: Paris
  blocks:
    - type: router
      peer_cities: [Moscow, SPb, Frankfurt]
    - type: server_group
      count: 2
```

**`conftest.py`:** identical peer_cities changes + new `CityConfig` for Paris.

### Notes
- `GeneratorConfig._validate_topology` already validates peer_cities reference; no schema changes needed.
- `{$AUTOMAP_PEER}` macros are still written by the generator (informational) but Part A removes their use in builder link resolution.
- Future: `RouterBlockConfig` may gain `hypervisor: str` to support VM-routers nested inside a hypervisor container. The builder will handle this automatically because it computes LCA from actual tree position.

---

## Part A: Cloud Connectivity Visualization

### Goal
Replace direct router-to-router links with internet/localnet cloud nodes. Each city map shows `router → internet cloud` and `router → localnet cloud → hypervisor container`. Each hypervisor sub-map shows `router reference → localnet cloud → each VM`, with throughput labels on all links.

### Key decisions
1. Direct peer-to-peer links (builder's first pass) are **removed**. `peer_cities` config and `{$AUTOMAP_PEER}` macros remain in the generator as documentation but are no longer consumed by the builder.
2. `localnet` is a first-class `NodeType`. Cloud nodes are plain `HierarchyNode` objects placed as children of the container where they are needed. No special renderer logic.
3. Cross-level inclusion (router appearing inside a hypervisor sub-map) is solved by **reference nodes**: `HierarchyNode` with `id="ref:{source_id}@{parent_id}"` and `metadata={"raw_host": ..., "is_ref": True}`. The renderer renders them as normal `SELEM_HOST` elements pointing to the same Zabbix host.
4. Hypervisors connect to internet cloud (they have public IPs). VMs connect to localnet cloud (internal interface).

### A1. `models.py`

Add `localnet` to `NodeType`:
```python
NodeType = Literal["container", "host", "gateway", "internet", "localnet"]
```

Extend `RawHost` with five new fields (all have defaults for backward compat):
```python
host_type: str = ""               # inventory["type"]: router|hypervisor|vm|server
host_networks: list[str] = field(default_factory=list)  # parsed from inventory["host_networks"]
is_hypervisor: bool = False       # True if host is in hypervisor_group
lan_in_item_id: str = ""          # internal interface inbound item id (routers only)
lan_out_item_id: str = ""         # internal interface outbound item id (routers only)
```

### A2. `config/schema.py`

**`ConnectivityConfig`** — three new fields:
```python
localnet_node: bool = True
lan_in_item: str = "net.if.in[{$LINK_LAN_IF}]"
lan_out_item: str = "net.if.out[{$LINK_LAN_IF}]"
hypervisor_group: str = "Hypervisors"
```

**`RouterBlockConfig`** — one new field:
```python
host_networks: list[str] = Field(default_factory=list)
# Empty list means: serve all hypervisor subnets in the same city (fallback)
```

### A3. `collector/zabbix.py`

For every host, additionally parse:
- `inventory.get("type", "")` → `host_type`
- `inventory.get("host_networks", "")` split by `,`, strip, filter empty → `host_networks`
- `hypervisor_group in groups` → `is_hypervisor`

Resolve item IDs:
- **Routers** (`is_gateway=True`): existing `link_in_item_id`/`link_out_item_id` + new `lan_in_item_id`/`lan_out_item_id` via `conn.lan_in_item`/`conn.lan_out_item`
- **Hypervisors** (`is_hypervisor=True`): resolve `link_in_item_id`/`link_out_item_id` (for internet cloud link) via `conn.link_in_item`/`conn.link_out_item`
- **VMs** (`host_type=="vm"`): resolve `link_in_item_id`/`link_out_item_id` (for localnet cloud link) via `conn.link_in_item`/`conn.link_out_item`

Item resolution uses the existing `_resolve_item_id()` function unchanged.

### A4. `builder/graph.py`

**Remove** the two existing passes (peer-to-peer links and internet fallback). The entire `peer_connected` / `seen_pairs` / `_resolve_peer_hostnames` logic is deleted.

**Add** three new helper functions:

```python
def _find_parent(root: HierarchyNode, node_id: str) -> HierarchyNode | None:
    """Return direct parent of node_id in the tree."""

def _get_or_create_cloud(
    parent: HierarchyNode, node_id: str, label: str, node_type: NodeType
) -> HierarchyNode:
    """Find or create a cloud node (internet/localnet) as a child of parent."""

def _get_or_create_ref(
    parent: HierarchyNode, source_node: HierarchyNode, raw_host: RawHost
) -> HierarchyNode:
    """Create/return a reference copy of a gateway node inside parent.
    id = "ref:{source_node.id}@{parent.id}"
    metadata = {"raw_host": raw_host, "is_ref": True}
    """
```

**Pre-build indices** (constructed during the initial host-to-node loop):
```python
city_to_hypervisors: dict[str, list[RawHost]]  # site_city → hypervisor hosts
subnet_to_hyp_container: dict[str, HierarchyNode]  # subnet → container node
#   populated when a VM host is placed: its tag points to hyp container label,
#   and its host_networks[0] is the subnet key
subnet_to_router: dict[str, tuple[HierarchyNode, RawHost]]  # built in Pass 2
```

**New build logic** (replaces old passes):

```
Pass 1 — Internet links for routers and hypervisors:
  root-level internet node is NOT created (city-level internet@{city.id} nodes are used instead)
  for each host where is_gateway OR is_hypervisor:
    parent = _find_parent(root, host_node.id)
    internet_ref = _get_or_create_cloud(
        parent, f"internet@{parent.id}", "Internet", "internet"
    )
    append TopologyLink(
        source=host_node, target=internet_ref,
        items=link_in/out_item_id,
        lca=parent.id
    )

Pass 2 — Localnet links at city level:
  for each router (is_gateway=True):
    city_container = _find_parent(root, router_node.id)
    city = router_raw_host.inventory["site_city"]
    served_subnets = (
        router_raw_host.host_networks          # explicit from inventory
        or [s for hyp in city_to_hypervisors[city]
               for s in hyp.host_networks]     # fallback: all city subnets
    )
    for subnet in served_subnets:
        subnet_to_router[subnet] = (router_node, router_raw_host)  # record for Pass 3
        localnet_city = _get_or_create_cloud(
            city_container, f"localnet:{subnet}@{city_container.id}",
            f"localnet\n{subnet}", "localnet"
        )
        append TopologyLink(
            source=router_node, target=localnet_city,
            items=lan_in/out_item_id,
            lca=city_container.id
        )
        hyp_container = subnet_to_hyp_container.get(subnet)
        if hyp_container:
            append TopologyLink(
                source=localnet_city, target=hyp_container,
                items="",
                lca=city_container.id
            )

Pass 3 — Localnet + router reference inside hypervisor containers:
  for each hypervisor container (node_type=="container" with VM children):
    subnet = first VM child's host_networks
    router = router that serves this subnet (from Pass 2 mapping)
    if not router: skip
    localnet_hyp = _get_or_create_cloud(
        hyp_container, f"localnet:{subnet}@{hyp_container.id}",
        f"localnet\n{subnet}", "localnet"
    )
    router_ref = _get_or_create_ref(hyp_container, router_node, router_raw_host)
    append TopologyLink(
        source=router_ref, target=localnet_hyp,
        items=lan_in/out_item_id,
        lca=hyp_container.id
    )
    for each VM in hyp_container:
        append TopologyLink(
            source=vm_node, target=localnet_hyp,
            items=vm.link_in/out_item_id,
            lca=hyp_container.id
        )
```

**Identifying hypervisor containers:** a container is treated as a hypervisor container when at least one direct host child has `host_type=="vm"`. The `subnet_to_hyp_container` index is populated during the initial host-to-node placement loop: when a VM is appended to a container, record `host_networks[0] → container`.

**"Same city" lookup:** `city_to_hypervisors` is keyed by `inventory["site_city"]`, populated during the initial host-to-node placement loop alongside `hostname_to_node`.

### A5. Generator — Templates

**`linux_synthetic.yaml`** — add two items (routers use them via `{$LINK_LAN_IF}=eth1`; other Linux hosts have the items but no macro, so `lan_in_item_id` stays `""`):
```yaml
- name: 'eth1 inbound traffic'
  key: 'net.if.in[eth1]'
  type: TRAP
  value_type: UNSIGNED
  units: bps

- name: 'eth1 outbound traffic'
  key: 'net.if.out[eth1]'
  type: TRAP
  value_type: UNSIGNED
  units: bps
```

**`snmp_synthetic.yaml`** — no changes; `ether1`/`ether2` already present.

### A6. Generator — Topology blocks

**`router.py`:**
```python
# Add to macros dict:
macros["{$LINK_IF}"] = "ether1" if os == "snmp" else "eth0"
macros["{$LINK_LAN_IF}"] = "ether2" if os == "snmp" else "eth1"

# Populate host_networks from RouterBlockConfig:
inventory["host_networks"] = ",".join(self.host_networks)
```

**`hypervisor_cluster.py`** (`_create_hypervisor`):
```python
macros = {"{$LINK_IF}": "eth0"}
```

**`hypervisor_cluster.py`** (`_create_vm`):
```python
macros = {"{$LINK_IF}": "eth0"}
```

**`server_group.py`** — no macros added; servers do not participate in cloud connectivity.

### A7. Generator — Metrics pusher

`pusher.py` — add push of `net.if.in[eth1]`/`net.if.out[eth1]` values for Linux routers. LAN traffic values use a lower range than WAN traffic (LAN typically aggregates internal subnets; the pusher uses the existing `_walk()` method with a narrower bandwidth range).

### A8. Renderer — `zabbix_sysmap.py`

Add `_localnet_elem()` — identical to `_internet_elem()` but uses `node.label` directly (contains the subnet string):
```python
def _localnet_elem(self, elem_id, node, ox, oy, scale, icon_size):
    return {
        "selementid": elem_id,
        "elementtype": SELEM_IMAGE,
        "iconid_off": self._icon_id("internet", icon_size),  # Cloud icon
        "x": self._sx(node.x, ox, scale),
        "y": self._sx(node.y, oy, scale),
        "label": node.label,
    }
```

In `_build_global_elements` and `_render_level_map`, add branch:
```python
elif node.node_type == "localnet":
    elem_id = self._next_elem_id()
    node_to_elem_id[node.id] = elem_id
    elements.append(self._localnet_elem(elem_id, node, ox, oy, scale, result.host_size))
```

Reference gateway nodes (`metadata.get("is_ref")`) are handled by the existing `_host_elem()` path — no special casing needed since `raw_host` in metadata already points to the correct Zabbix host.

---

## Part C: Visual Tests with Metric Seeds

### Goal
Run visual tests twice per map: once with seed=42 (healthy baseline) and once with seed=90 (chaos), saving separate screenshots for each. Integrity checks run for both seeds to surface layout weaknesses under load.

### Files changed
- Modify: `tests/integration/test_visual.py`

### Changes

Add a `_push_metrics()` helper:
```python
def _push_metrics(zapi: ZabbixAPI, app_config: AppConfig, seed: int) -> None:
    from zabbix_automap.generator.metrics.pusher import MetricsPusher
    pusher = MetricsPusher(
        zapi=zapi,
        topology=app_config.generator.topology,
        seed=seed,
        tag_prefix=app_config.generator.tag_prefix,
    )
    pusher.push_snapshot()
```

Parametrise `test_global_map` and `test_hierarchical_maps` by `metrics_seed`:
```python
@pytest.mark.parametrize("metrics_seed", [42, 90])
def test_global_map(logged_in_page, generated_maps, app_config, zapi, metrics_seed):
    _push_metrics(zapi, app_config, metrics_seed)
    sysmapid = generated_maps[app_config.map.global_map_name]
    logged_in_page.goto(...)
    logged_in_page.wait_for_selector("svg", timeout=10_000)
    _screenshot(logged_in_page, f"{app_config.map.global_map_name}_seed{metrics_seed}")
    _check_layout_integrity(logged_in_page, app_config.map.global_map_name)
```

`generated_maps` fixture remains session-scoped (topology created once). Metrics are pushed fresh per test invocation.

### Screenshot naming
```
Test_Global_seed42.png
Test_Global_seed90.png
test-automap_Russia_Moscow_seed42.png
test-automap_Russia_Moscow_seed90.png
...
```

---

## Testing strategy

- **Unit tests** for builder: mock `collect_hosts` output, assert that `HierarchyTree` contains expected cloud nodes and reference nodes, correct `lca_node_id` on all links.
- **Unit tests** for collector: assert that `lan_in_item_id` is resolved for gateways and `""` for non-gateways.
- **Integration + visual tests**: Part C provides the end-to-end validation — screenshots confirm visual correctness under both healthy and chaotic metrics.
