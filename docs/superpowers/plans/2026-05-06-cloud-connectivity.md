# Cloud Connectivity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add internet/localnet cloud nodes to network maps, introduce a French transit router hub (Paris), and parametrize visual tests by metrics seed.

**Architecture:** Three independent features implemented in order B → A → C. Part B changes config files only. Part A extends the data pipeline (models → config → collector → builder → templates → generator → renderer). Part C parametrises existing visual tests.

**Tech Stack:** Python 3.11+, pydantic v2, zabbix-utils, pytest-playwright, existing project architecture.

---

## File Map

| File | Role in this plan |
|---|---|
| `config.local.yaml` | Add Paris; update peer_cities (Part B) |
| `tests/integration/conftest.py` | Mirror config topology changes (Part B) |
| `src/zabbix_automap/models.py` | Add `localnet` NodeType; 5 new RawHost fields |
| `tests/conftest.py` | Extend `make_host` factory |
| `src/zabbix_automap/config/schema.py` | 4 new ConnectivityConfig fields; host_networks on RouterBlockConfig |
| `src/zabbix_automap/collector/zabbix.py` | Parse host_type/host_networks/is_hypervisor; resolve lan items; resolve link items for hypervisors/VMs |
| `tests/unit/collector/test_zabbix.py` | Update gateway test; add hypervisor/VM/host_networks tests |
| `src/zabbix_automap/builder/graph.py` | Delete peer passes; add 3 helpers + 3 new passes |
| `tests/unit/builder/test_graph.py` | Remove peer tests; add cloud connectivity tests |
| `src/zabbix_automap/generator/templates/linux_synthetic.yaml` | Add eth1 TRAP items |
| `src/zabbix_automap/generator/metrics/schema.py` | Add eth1 to INTERFACES["linux"] |
| `src/zabbix_automap/generator/topology/router.py` | Add {$LINK_IF}/{$LINK_LAN_IF} macros; write host_networks to inventory |
| `src/zabbix_automap/generator/topology/hypervisor_cluster.py` | Add {$LINK_IF} macro |
| `src/zabbix_automap/generator/presets/topology.py` | Pass host_networks to RouterNode |
| `src/zabbix_automap/renderer/zabbix_sysmap.py` | Add `_localnet_elem`; add localnet branches |
| `tests/unit/renderer/test_zabbix_sysmap.py` | Add localnet rendering test |
| `tests/integration/test_visual.py` | Add `_push_metrics`; parametrize by seed |

---

## Task 1: Part B — French Transit Router (Config Changes)

**Files:**
- Modify: `config.local.yaml`
- Modify: `tests/integration/conftest.py`

- [ ] **Step 1: Update `config.local.yaml`**

Replace the three existing city blocks and add Paris:

```yaml
# Moscow block: was peer_cities: [Frankfurt], now:
- type: router
  peer_cities: [Paris]
  os_type: snmp

# SPb block: was peer_cities: [Frankfurt], now:
- type: router
  peer_cities: [Paris]

# Frankfurt block: was peer_cities: [Moscow, SPb], now:
- type: router
  peer_cities: [Paris]

# New city — add after Frankfurt block:
- location: France
  city: Paris
  blocks:
    - type: router
      peer_cities: [Moscow, SPb, Frankfurt]
    - type: server_group
      count: 2
```

Full resulting `generator.topology` in `config.local.yaml`:
```yaml
generator:
  tag_prefix: "automap-generated"
  seed: 42
  topology:
    - location: Russia
      city: Moscow
      blocks:
        - type: router
          peer_cities: [Paris]
          os_type: snmp
        - type: hypervisor_cluster
          mode: large
          vms_per_subnet: 3

    - location: Russia
      city: SPb
      blocks:
        - type: router
          peer_cities: [Paris]
        - type: server_group
          count: 5

    - location: Germany
      city: Frankfurt
      blocks:
        - type: router
          peer_cities: [Paris]
        - type: hypervisor_cluster
          mode: small
          vms_per_subnet: 3
        - type: server_group
          count: 3

    - location: France
      city: Paris
      blocks:
        - type: router
          peer_cities: [Moscow, SPb, Frankfurt]
        - type: server_group
          count: 2
```

- [ ] **Step 2: Update `tests/integration/conftest.py` topology**

Replace the three existing `CityConfig` entries in `app_config` and add Paris:

```python
generator=GeneratorConfig(
    seed=42,
    topology=[
        CityConfig(
            location="Russia",
            city="Moscow",
            blocks=[
                RouterBlockConfig(peer_cities=["Paris"], os_type="snmp"),
                HypervisorBlockConfig(mode="large", vms_per_subnet=3),
            ],
        ),
        CityConfig(
            location="Russia",
            city="SPb",
            blocks=[
                RouterBlockConfig(peer_cities=["Paris"]),
                ServerGroupConfig(count=5),
            ],
        ),
        CityConfig(
            location="Germany",
            city="Frankfurt",
            blocks=[
                RouterBlockConfig(peer_cities=["Paris"]),
                HypervisorBlockConfig(mode="small", vms_per_subnet=3),
                ServerGroupConfig(count=3),
            ],
        ),
        CityConfig(
            location="France",
            city="Paris",
            blocks=[
                RouterBlockConfig(peer_cities=["Moscow", "SPb", "Frankfurt"]),
                ServerGroupConfig(count=2),
            ],
        ),
    ],
),
```

- [ ] **Step 3: Run unit tests to verify import-level correctness**

```bash
.venv/bin/pytest tests/unit/ -v
```

Expected: all tests pass (config changes don't break existing unit tests).

- [ ] **Step 4: Commit**

```bash
git add config.local.yaml tests/integration/conftest.py
git commit -m "feat(config): add Paris transit router; Moscow/SPb/Frankfurt now peer via Paris"
```

---

## Task 2: Extend Data Model

**Files:**
- Modify: `src/zabbix_automap/models.py`
- Modify: `tests/conftest.py`

- [ ] **Step 1: Update `src/zabbix_automap/models.py`**

```python
# Line 6 — add "localnet":
NodeType = Literal["container", "host", "gateway", "internet", "localnet"]

# RawHost dataclass — add 5 fields after link_out_item_id:
@dataclass
class RawHost:
    host_id: str
    hostname: str
    display_name: str
    inventory: dict[str, str]
    groups: list[str]
    macros: dict[str, str]
    is_gateway: bool
    ip: str
    link_in_item_id: str
    link_out_item_id: str
    # new fields — all have defaults for backward compat
    host_type: str = ""               # inventory["type"]: router|hypervisor|vm|server
    host_networks: list[str] = field(default_factory=list)  # parsed from inventory["host_networks"]
    is_hypervisor: bool = False       # True if host is in hypervisor_group
    lan_in_item_id: str = ""          # LAN interface inbound item id (routers only)
    lan_out_item_id: str = ""         # LAN interface outbound item id (routers only)
```

- [ ] **Step 2: Update `tests/conftest.py` to accept new fields**

```python
# tests/conftest.py
from zabbix_automap.models import RawHost


def make_host(
    host_id: str = "1",
    hostname: str = "host-01",
    inventory: dict[str, str] | None = None,
    groups: list[str] | None = None,
    macros: dict[str, str] | None = None,
    is_gateway: bool = False,
    link_in_item_id: str = "",
    link_out_item_id: str = "",
    host_type: str = "",
    host_networks: list[str] | None = None,
    is_hypervisor: bool = False,
    lan_in_item_id: str = "",
    lan_out_item_id: str = "",
) -> RawHost:
    return RawHost(
        host_id=host_id,
        hostname=hostname,
        display_name=hostname,
        inventory=inventory or {},
        groups=groups or [],
        macros=macros or {},
        is_gateway=is_gateway,
        ip="",
        link_in_item_id=link_in_item_id,
        link_out_item_id=link_out_item_id,
        host_type=host_type,
        host_networks=host_networks or [],
        is_hypervisor=is_hypervisor,
        lan_in_item_id=lan_in_item_id,
        lan_out_item_id=lan_out_item_id,
    )
```

- [ ] **Step 3: Run unit tests**

```bash
.venv/bin/pytest tests/unit/ -v
```

Expected: all tests pass (new fields have defaults; no existing callers break).

- [ ] **Step 4: Commit**

```bash
git add src/zabbix_automap/models.py tests/conftest.py
git commit -m "feat(models): add localnet NodeType and 5 new RawHost fields for cloud connectivity"
```

---

## Task 3: Extend Config Schema

**Files:**
- Modify: `src/zabbix_automap/config/schema.py`

- [ ] **Step 1: Write failing test**

Create `tests/unit/config/test_schema_cloud.py`:

```python
# tests/unit/config/test_schema_cloud.py
import pytest
from zabbix_automap.config.schema import ConnectivityConfig, RouterBlockConfig


def test_connectivity_defaults() -> None:
    conn = ConnectivityConfig(gateway_group="Routers")
    assert conn.localnet_node is True
    assert conn.lan_in_item == "net.if.in[{$LINK_LAN_IF}]"
    assert conn.lan_out_item == "net.if.out[{$LINK_LAN_IF}]"
    assert conn.hypervisor_group == "Hypervisors"


def test_router_block_host_networks_default() -> None:
    block = RouterBlockConfig()
    assert block.host_networks == []


def test_router_block_host_networks_set() -> None:
    block = RouterBlockConfig(host_networks=["10.0.1.0/24", "10.0.2.0/24"])
    assert block.host_networks == ["10.0.1.0/24", "10.0.2.0/24"]
```

- [ ] **Step 2: Run test to verify it fails**

```bash
.venv/bin/pytest tests/unit/config/test_schema_cloud.py -v
```

Expected: FAIL — `ConnectivityConfig` has no `localnet_node` attribute.

- [ ] **Step 3: Add fields to `ConnectivityConfig` and `RouterBlockConfig`**

In `src/zabbix_automap/config/schema.py`, update `ConnectivityConfig`:

```python
class ConnectivityConfig(BaseModel):
    internet_node: bool = True
    gateway_group: str = "Routers"
    peer_macro: str = "{$AUTOMAP_PEER}"
    peer_inventory_field: str = "notes"
    link_in_item: str = "net.if.in[{$LINK_IF}]"
    link_out_item: str = "net.if.out[{$LINK_IF}]"
    localnet_node: bool = True
    lan_in_item: str = "net.if.in[{$LINK_LAN_IF}]"
    lan_out_item: str = "net.if.out[{$LINK_LAN_IF}]"
    hypervisor_group: str = "Hypervisors"
```

Update `RouterBlockConfig` — add after `os_type`:

```python
class RouterBlockConfig(BaseModel):
    type: Literal["router"] = "router"
    index: int = 0
    peer_cities: list[str] = Field(default_factory=list)
    os_type: Literal["linux", "snmp"] = "linux"
    host_networks: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _normalise_peer_city(cls, data: object) -> object:
        if isinstance(data, dict) and "peer_city" in data:
            city = data.get("peer_city")
            result = {k: v for k, v in data.items() if k != "peer_city"}
            if "peer_cities" in result:
                raise ValueError(
                    "Provide either 'peer_city' (singular alias) or 'peer_cities', not both"
                )
            result["peer_cities"] = [city] if city is not None else []
            return result
        return data
```

- [ ] **Step 4: Run tests**

```bash
.venv/bin/pytest tests/unit/config/test_schema_cloud.py tests/unit/ -v
```

Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/config/schema.py tests/unit/config/test_schema_cloud.py
git commit -m "feat(config): add localnet/hypervisor_group to ConnectivityConfig; host_networks to RouterBlockConfig"
```

---

## Task 4: Extend Collector

**Files:**
- Modify: `src/zabbix_automap/collector/zabbix.py`
- Modify: `tests/unit/collector/test_zabbix.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/unit/collector/test_zabbix.py`:

```python
@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_gateway_resolves_four_items(mock_api_cls: MagicMock) -> None:
    """Router (gateway) resolves link_in, link_out, lan_in, lan_out."""
    mock_api = mock_api_cls.return_value
    mock_api.host.get.return_value = [_make_api_host(groups=[{"name": "Routers"}])]
    mock_api.item.get.side_effect = [
        [{"itemid": "101", "key_": "net.if.in[eth0]"}],   # link_in
        [{"itemid": "102", "key_": "net.if.out[eth0]"}],  # link_out
        [{"itemid": "103", "key_": "net.if.in[eth1]"}],   # lan_in
        [{"itemid": "104", "key_": "net.if.out[eth1]"}],  # lan_out
    ]

    hosts = collect_hosts(_zabbix_cfg(), _conn())

    assert hosts[0].link_in_item_id == "101"
    assert hosts[0].link_out_item_id == "102"
    assert hosts[0].lan_in_item_id == "103"
    assert hosts[0].lan_out_item_id == "104"


@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_hypervisor_resolves_link_items(mock_api_cls: MagicMock) -> None:
    """Hypervisor resolves link_in/out but not lan items."""
    mock_api = mock_api_cls.return_value
    mock_api.host.get.return_value = [
        _make_api_host(groups=[{"name": "Hypervisors"}])
    ]
    mock_api.item.get.side_effect = [
        [{"itemid": "201", "key_": "net.if.in[eth0]"}],   # link_in
        [{"itemid": "202", "key_": "net.if.out[eth0]"}],  # link_out
    ]
    conn = ConnectivityConfig(gateway_group="Routers", hypervisor_group="Hypervisors")

    hosts = collect_hosts(_zabbix_cfg(), conn)

    assert hosts[0].is_hypervisor is True
    assert hosts[0].link_in_item_id == "201"
    assert hosts[0].link_out_item_id == "202"
    assert hosts[0].lan_in_item_id == ""


@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_vm_resolves_link_items(mock_api_cls: MagicMock) -> None:
    """VM resolves link_in/out for localnet cloud link."""
    mock_api = mock_api_cls.return_value
    mock_api.host.get.return_value = [
        _make_api_host(inventory={"type": "vm"})
    ]
    mock_api.item.get.side_effect = [
        [{"itemid": "301", "key_": "net.if.in[eth0]"}],
        [{"itemid": "302", "key_": "net.if.out[eth0]"}],
    ]

    hosts = collect_hosts(_zabbix_cfg(), _conn())

    assert hosts[0].host_type == "vm"
    assert hosts[0].link_in_item_id == "301"
    assert hosts[0].link_out_item_id == "302"


@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_host_networks_parsed_from_inventory(mock_api_cls: MagicMock) -> None:
    mock_api = mock_api_cls.return_value
    mock_api.host.get.return_value = [
        _make_api_host(inventory={"host_networks": "10.0.1.0/24, 10.0.2.0/24"})
    ]
    mock_api.item.get.return_value = []

    hosts = collect_hosts(_zabbix_cfg(), _conn())

    assert hosts[0].host_networks == ["10.0.1.0/24", "10.0.2.0/24"]


@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_plain_server_resolves_no_items(mock_api_cls: MagicMock) -> None:
    """Plain server (not gateway/hypervisor/vm) → zero item.get calls."""
    mock_api = mock_api_cls.return_value
    mock_api.host.get.return_value = [_make_api_host()]
    mock_api.item.get.return_value = []

    collect_hosts(_zabbix_cfg(), _conn())

    mock_api.item.get.assert_not_called()
```

Also update the existing `test_gateway_detection_by_group` to use `side_effect` since the collector now makes 4 `item.get` calls for a gateway:

```python
@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_gateway_detection_by_group(mock_api_cls: MagicMock) -> None:
    mock_api = mock_api_cls.return_value
    mock_api.host.get.return_value = [_make_api_host(groups=[{"name": "Routers"}])]
    mock_api.item.get.side_effect = [
        [{"itemid": "55001", "key_": "net.if.in[eth0]"}],
        [{"itemid": "55002", "key_": "net.if.out[eth0]"}],
        [],  # lan_in — not found
        [],  # lan_out — not found
    ]

    hosts = collect_hosts(_zabbix_cfg(), _conn())

    assert hosts[0].is_gateway is True
    assert hosts[0].link_in_item_id == "55001"
```

- [ ] **Step 2: Run tests to verify failures**

```bash
.venv/bin/pytest tests/unit/collector/test_zabbix.py -v
```

Expected: `test_gateway_detection_by_group` fails (StopIteration from side_effect count mismatch), new tests fail (AttributeError on missing fields).

- [ ] **Step 3: Rewrite `src/zabbix_automap/collector/zabbix.py`**

```python
from __future__ import annotations

from typing import Any

from zabbix_utils import ZabbixAPI

from zabbix_automap.config.schema import ConnectivityConfig, ZabbixConfig
from zabbix_automap.models import RawHost


def _resolve_item_id(zapi: ZabbixAPI, host_id: str, item_key_template: str) -> str:
    # Match by key prefix up to first '{' (macro placeholder)
    prefix = item_key_template.split("{")[0]
    items: list[dict[str, str]] = zapi.item.get(
        hostids=[host_id],
        search={"key_": prefix},
        searchWildcardsEnabled=True,
        output=["itemid", "key_"],
    )
    return items[0]["itemid"] if items else ""


def collect_hosts(cfg: ZabbixConfig, conn: ConnectivityConfig) -> list[RawHost]:
    zapi = ZabbixAPI(url=cfg.url)
    try:
        if cfg.api_token:
            zapi.login(token=cfg.api_token)
        else:
            zapi.login(user=cfg.user, password=cfg.password)

        raw: list[dict[str, Any]] = zapi.host.get(
            filter={"status": 0},
            selectInventory="extend",
            selectHostGroups=["name"],
            selectMacros=["macro", "value"],
            selectInterfaces=["ip", "main", "type"],
            output=["hostid", "host", "name"],
        )

        hosts: list[RawHost] = []
        for h in raw:
            groups = [g["name"] for g in h.get("hostgroups", [])]
            is_gateway = conn.gateway_group in groups
            is_hypervisor = conn.hypervisor_group in groups
            macros = {m["macro"]: m["value"] for m in h.get("macros", [])}
            inventory: dict[str, str] = {k: v for k, v in (h.get("inventory") or {}).items() if v}

            ifaces: list[dict[str, str]] = h.get("interfaces", [])
            main_iface = next((i for i in ifaces if i.get("main") == "1"), None)
            ip = main_iface["ip"] if main_iface else ""

            raw_networks = inventory.get("host_networks", "")
            host_networks = [s.strip() for s in raw_networks.split(",") if s.strip()]
            host_type = inventory.get("type", "")

            in_item_id = ""
            out_item_id = ""
            lan_in_item_id = ""
            lan_out_item_id = ""

            if is_gateway:
                in_item_id = _resolve_item_id(zapi, h["hostid"], conn.link_in_item)
                out_item_id = _resolve_item_id(zapi, h["hostid"], conn.link_out_item)
                lan_in_item_id = _resolve_item_id(zapi, h["hostid"], conn.lan_in_item)
                lan_out_item_id = _resolve_item_id(zapi, h["hostid"], conn.lan_out_item)
            elif is_hypervisor or host_type == "vm":
                in_item_id = _resolve_item_id(zapi, h["hostid"], conn.link_in_item)
                out_item_id = _resolve_item_id(zapi, h["hostid"], conn.link_out_item)

            hosts.append(
                RawHost(
                    host_id=h["hostid"],
                    hostname=h["host"],
                    display_name=h["name"],
                    inventory=inventory,
                    groups=groups,
                    macros=macros,
                    is_gateway=is_gateway,
                    is_hypervisor=is_hypervisor,
                    host_type=host_type,
                    host_networks=host_networks,
                    ip=ip,
                    link_in_item_id=in_item_id,
                    link_out_item_id=out_item_id,
                    lan_in_item_id=lan_in_item_id,
                    lan_out_item_id=lan_out_item_id,
                )
            )
        return hosts
    finally:
        zapi.logout()
```

- [ ] **Step 4: Run tests**

```bash
.venv/bin/pytest tests/unit/collector/test_zabbix.py -v
```

Expected: all 11 tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/collector/zabbix.py tests/unit/collector/test_zabbix.py
git commit -m "feat(collector): parse host_type/host_networks/is_hypervisor; resolve lan items for routers; link items for hypervisors/VMs"
```

---

## Task 5: Rewrite Builder

**Files:**
- Modify: `src/zabbix_automap/builder/graph.py`
- Modify: `tests/unit/builder/test_graph.py`

- [ ] **Step 1: Write failing tests for new cloud connectivity behavior**

Replace the content of `tests/unit/builder/test_graph.py` with:

```python
# tests/unit/builder/test_graph.py
from typing import Any

from tests.conftest import make_host
from zabbix_automap.builder.graph import build_tree
from zabbix_automap.config.schema import (
    ConnectivityConfig,
    GroupingConfig,
    GroupingLevel,
)
from zabbix_automap.models import HierarchyNode


def _grouping(*fields: str) -> GroupingConfig:
    return GroupingConfig(
        strategy="inventory",
        levels=[GroupingLevel(inventory_field=f) for f in fields],
        fallback_label="Unknown",
    )


def _grouping_with_fallback(*fields_and_flags: tuple[str, bool]) -> GroupingConfig:
    levels = [
        GroupingLevel(inventory_field=f, fallback_to_parent=flag) for f, flag in fields_and_flags
    ]
    return GroupingConfig(strategy="inventory", levels=levels, fallback_label="Unknown")


def _conn(**kwargs: Any) -> ConnectivityConfig:
    return ConnectivityConfig(**kwargs)


# ─── Existing placement tests (keep) ─────────────────────────────────────────


def test_single_host_placed_under_container() -> None:
    hosts = [make_host("1", "web-01", inventory={"location": "Russia"})]
    tree = build_tree(hosts, _grouping("location"), _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    assert any(n.label == "web-01" for n in russia.children)


def test_hosts_grouped_by_inventory() -> None:
    hosts = [
        make_host("1", "web-01", inventory={"location": "Russia"}),
        make_host("2", "web-02", inventory={"location": "Germany"}),
    ]
    tree = build_tree(hosts, _grouping("location"), _conn())
    labels = {n.label for n in tree.root.children}
    assert "Russia" in labels
    assert "Germany" in labels


def test_gateway_node_type() -> None:
    hosts = [make_host("1", "router-msk", groups=["Routers"], is_gateway=True)]
    tree = build_tree(hosts, _grouping("location"), _conn())
    all_nodes: list[HierarchyNode] = []

    def collect(node: HierarchyNode) -> None:
        all_nodes.append(node)
        for c in node.children:
            collect(c)

    collect(tree.root)
    gw = next((n for n in all_nodes if n.label == "router-msk"), None)
    assert gw is not None
    assert gw.node_type == "gateway"


def test_fallback_to_parent_places_host_in_parent_container() -> None:
    host = make_host(
        "1",
        "router-01",
        inventory={"location": "Russia", "site_city": "Moscow", "tag": ""},
    )
    grouping = _grouping_with_fallback(
        ("location", False),
        ("site_city", False),
        ("tag", True),
    )
    tree = build_tree([host], grouping, _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    moscow = next(n for n in russia.children if n.label == "Moscow")
    assert any(n.label == "router-01" for n in moscow.children)
    assert not any(n.node_type == "container" for n in moscow.children)


def test_fallback_to_parent_false_still_emits_fallback_label() -> None:
    host = make_host(
        "1",
        "router-01",
        inventory={"location": "Russia", "site_city": "Moscow", "tag": ""},
    )
    grouping = _grouping_with_fallback(
        ("location", False),
        ("site_city", False),
        ("tag", False),
    )
    tree = build_tree([host], grouping, _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    moscow = next(n for n in russia.children if n.label == "Moscow")
    assert any(n.label == "Unknown" for n in moscow.children)


def test_fallback_to_parent_mixed_hosts() -> None:
    hosts = [
        make_host(
            "1",
            "vm-01",
            inventory={"location": "Russia", "site_city": "Moscow", "tag": "hyp-mos-00"},
        ),
        make_host(
            "2", "router-01", inventory={"location": "Russia", "site_city": "Moscow", "tag": ""}
        ),
    ]
    grouping = _grouping_with_fallback(
        ("location", False),
        ("site_city", False),
        ("tag", True),
    )
    tree = build_tree(hosts, grouping, _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    moscow = next(n for n in russia.children if n.label == "Moscow")
    child_labels = {n.label for n in moscow.children}
    assert "hyp-mos-00" in child_labels
    assert "router-01" in child_labels


# ─── New cloud connectivity tests ─────────────────────────────────────────────


def _all_nodes(root: HierarchyNode) -> list[HierarchyNode]:
    result = [root]
    for child in root.children:
        result.extend(_all_nodes(child))
    return result


def test_internet_cloud_created_per_gateway() -> None:
    hosts = [
        make_host(
            "1",
            "router-msk",
            is_gateway=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
            link_in_item_id="101",
            link_out_item_id="102",
        )
    ]
    tree = build_tree(hosts, _grouping("location", "site_city"), _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    moscow = next(n for n in russia.children if n.label == "Moscow")
    internet_nodes = [n for n in moscow.children if n.node_type == "internet"]
    assert len(internet_nodes) == 1
    assert internet_nodes[0].label == "Internet"


def test_internet_cloud_created_per_hypervisor() -> None:
    hosts = [
        make_host(
            "1",
            "hyp-mos-00",
            is_hypervisor=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
            link_in_item_id="201",
            link_out_item_id="202",
        )
    ]
    tree = build_tree(hosts, _grouping("location", "site_city"), _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    moscow = next(n for n in russia.children if n.label == "Moscow")
    internet_nodes = [n for n in moscow.children if n.node_type == "internet"]
    assert len(internet_nodes) == 1


def test_no_direct_peer_to_peer_links() -> None:
    hosts = [
        make_host(
            "1",
            "router-msk",
            is_gateway=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
            macros={"{$AUTOMAP_PEER}": "router-fra"},
        ),
        make_host(
            "2",
            "router-fra",
            is_gateway=True,
            inventory={"location": "Germany", "site_city": "Frankfurt"},
        ),
    ]
    tree = build_tree(hosts, _grouping("location", "site_city"), _conn())
    peer_link_ids = {frozenset([lnk.source_id, lnk.target_id]) for lnk in tree.links}
    assert frozenset(["host:1", "host:2"]) not in peer_link_ids


def test_internet_link_lca_is_parent_container() -> None:
    hosts = [
        make_host(
            "1",
            "router-msk",
            is_gateway=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
            link_in_item_id="101",
            link_out_item_id="102",
        )
    ]
    tree = build_tree(hosts, _grouping("location", "site_city"), _conn())
    internet_links = [lnk for lnk in tree.links if "internet" in lnk.target_id]
    assert len(internet_links) == 1
    assert internet_links[0].lca_node_id == "root/Russia/Moscow"


def test_localnet_cloud_at_city_level() -> None:
    hosts = [
        make_host(
            "1",
            "router-msk",
            is_gateway=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
            host_networks=["10.0.1.0/24"],
            lan_in_item_id="201",
            lan_out_item_id="202",
        ),
        make_host(
            "2",
            "vm-msk-00-00",
            host_type="vm",
            inventory={
                "location": "Russia",
                "site_city": "Moscow",
                "tag": "hyp-mos-00",
                "host_networks": "10.0.1.0/24",
            },
            host_networks=["10.0.1.0/24"],
        ),
    ]
    grouping = _grouping_with_fallback(
        ("location", False), ("site_city", False), ("tag", True)
    )
    tree = build_tree(hosts, grouping, _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    moscow = next(n for n in russia.children if n.label == "Moscow")
    localnet_nodes = [n for n in moscow.children if n.node_type == "localnet"]
    assert len(localnet_nodes) == 1
    assert "10.0.1.0/24" in localnet_nodes[0].label


def test_localnet_link_from_router_at_city_level() -> None:
    hosts = [
        make_host(
            "1",
            "router-msk",
            is_gateway=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
            host_networks=["10.0.1.0/24"],
            lan_in_item_id="201",
            lan_out_item_id="202",
        ),
    ]
    grouping = _grouping_with_fallback(
        ("location", False), ("site_city", False), ("tag", True)
    )
    tree = build_tree(hosts, grouping, _conn())
    localnet_links = [lnk for lnk in tree.links if "localnet" in lnk.target_id]
    assert len(localnet_links) == 1
    assert localnet_links[0].in_item_id == "201"
    assert localnet_links[0].out_item_id == "202"


def test_router_ref_created_in_hypervisor_container() -> None:
    hosts = [
        make_host(
            "1",
            "router-msk",
            is_gateway=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
            host_networks=["10.0.1.0/24"],
            lan_in_item_id="201",
            lan_out_item_id="202",
        ),
        make_host(
            "2",
            "hyp-mos-00",
            is_hypervisor=True,
            inventory={"location": "Russia", "site_city": "Moscow", "tag": ""},
            host_networks=["10.0.1.0/24"],
        ),
        make_host(
            "3",
            "vm-msk-00-00",
            host_type="vm",
            inventory={"location": "Russia", "site_city": "Moscow", "tag": "hyp-mos-00"},
            host_networks=["10.0.1.0/24"],
            link_in_item_id="301",
            link_out_item_id="302",
        ),
    ]
    grouping = _grouping_with_fallback(
        ("location", False), ("site_city", False), ("tag", True)
    )
    tree = build_tree(hosts, grouping, _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    moscow = next(n for n in russia.children if n.label == "Moscow")
    hyp_container = next(
        n for n in moscow.children if n.node_type == "container" and n.label == "hyp-mos-00"
    )
    ref_nodes = [n for n in hyp_container.children if n.metadata.get("is_ref")]
    assert len(ref_nodes) == 1
    assert ref_nodes[0].node_type == "gateway"


def test_vm_linked_to_localnet_in_hypervisor_container() -> None:
    hosts = [
        make_host(
            "1",
            "router-msk",
            is_gateway=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
            host_networks=["10.0.1.0/24"],
            lan_in_item_id="201",
            lan_out_item_id="202",
        ),
        make_host(
            "3",
            "vm-msk-00-00",
            host_type="vm",
            inventory={"location": "Russia", "site_city": "Moscow", "tag": "hyp-mos-00"},
            host_networks=["10.0.1.0/24"],
            link_in_item_id="301",
            link_out_item_id="302",
        ),
    ]
    grouping = _grouping_with_fallback(
        ("location", False), ("site_city", False), ("tag", True)
    )
    tree = build_tree(hosts, grouping, _conn())
    vm_links = [
        lnk
        for lnk in tree.links
        if lnk.source_id == "host:3" and "localnet" in lnk.target_id
    ]
    assert len(vm_links) == 1
    assert vm_links[0].in_item_id == "301"


def test_internet_cloud_shared_per_city_container() -> None:
    """Two gateways in the same city share one internet cloud node."""
    hosts = [
        make_host(
            "1",
            "router-msk-00",
            is_gateway=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
        ),
        make_host(
            "2",
            "hyp-mos-00",
            is_hypervisor=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
        ),
    ]
    tree = build_tree(hosts, _grouping("location", "site_city"), _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    moscow = next(n for n in russia.children if n.label == "Moscow")
    internet_nodes = [n for n in moscow.children if n.node_type == "internet"]
    assert len(internet_nodes) == 1
```

- [ ] **Step 2: Run tests to verify failures**

```bash
.venv/bin/pytest tests/unit/builder/test_graph.py -v
```

Expected: new cloud connectivity tests fail (builder still creates peer-to-peer links).

- [ ] **Step 3: Rewrite `src/zabbix_automap/builder/graph.py`**

```python
from __future__ import annotations

from zabbix_automap.builder.strategies.base import GroupingStrategy
from zabbix_automap.builder.strategies.hostgroup import HostGroupStrategy
from zabbix_automap.builder.strategies.inventory import InventoryStrategy
from zabbix_automap.config.schema import ConnectivityConfig, GroupingConfig
from zabbix_automap.models import HierarchyNode, HierarchyTree, NodeType, RawHost, TopologyLink


def _make_strategy(config: GroupingConfig) -> GroupingStrategy:
    if config.strategy == "inventory":
        return InventoryStrategy(config)
    return HostGroupStrategy(config)


def _get_or_create_container(parent: HierarchyNode, label: str) -> HierarchyNode:
    for child in parent.children:
        if child.node_type == "container" and child.label == label:
            return child
    node = HierarchyNode(
        id=f"{parent.id}/{label}",
        label=label,
        node_type="container",
    )
    parent.children.append(node)
    return node


def _find_parent(root: HierarchyNode, node_id: str) -> HierarchyNode | None:
    """Return the direct parent of node_id in the tree, or None."""
    if any(c.id == node_id for c in root.children):
        return root
    for child in root.children:
        result = _find_parent(child, node_id)
        if result is not None:
            return result
    return None


def _get_or_create_cloud(
    parent: HierarchyNode, node_id: str, label: str, node_type: NodeType
) -> HierarchyNode:
    """Find or create a cloud node (internet/localnet) as a direct child of parent."""
    for child in parent.children:
        if child.id == node_id:
            return child
    cloud = HierarchyNode(id=node_id, label=label, node_type=node_type)
    parent.children.append(cloud)
    return cloud


def _get_or_create_ref(
    parent: HierarchyNode, source_node: HierarchyNode, raw_host: RawHost
) -> HierarchyNode:
    """Create or return a reference copy of a gateway inside parent.
    id = "ref:{source_node.id}@{parent.id}"
    metadata = {"raw_host": raw_host, "is_ref": True}
    """
    ref_id = f"ref:{source_node.id}@{parent.id}"
    for child in parent.children:
        if child.id == ref_id:
            return child
    ref = HierarchyNode(
        id=ref_id,
        label=source_node.label,
        node_type="gateway",
        metadata={"raw_host": raw_host, "is_ref": True},
    )
    parent.children.append(ref)
    return ref


def _iter_containers(node: HierarchyNode) -> list[HierarchyNode]:
    result: list[HierarchyNode] = []
    for child in node.children:
        if child.node_type == "container":
            result.append(child)
            result.extend(_iter_containers(child))
    return result


def build_tree(
    hosts: list[RawHost],
    grouping: GroupingConfig,
    connectivity: ConnectivityConfig,
) -> HierarchyTree:
    strategy = _make_strategy(grouping)
    root = HierarchyNode(id="root", label="Network", node_type="container")

    hostname_to_node: dict[str, HierarchyNode] = {}
    city_to_hypervisors: dict[str, list[RawHost]] = {}
    subnet_to_hyp_container: dict[str, HierarchyNode] = {}

    # Initial placement: build tree and populate pre-build indices
    for host in hosts:
        path = strategy.get_path(host)
        container = root
        for segment in path:
            container = _get_or_create_container(container, segment)
        label = f"{host.display_name}\n{host.ip}" if host.ip else host.display_name
        node = HierarchyNode(
            id=f"host:{host.host_id}",
            label=label,
            node_type="gateway" if host.is_gateway else "host",
            metadata={"raw_host": host},
        )
        container.children.append(node)
        hostname_to_node[host.hostname] = node

        city = host.inventory.get("site_city", "")
        if host.is_hypervisor:
            city_to_hypervisors.setdefault(city, []).append(host)
        if host.host_type == "vm" and host.host_networks:
            subnet_to_hyp_container[host.host_networks[0]] = container

    links: list[TopologyLink] = []
    subnet_to_router: dict[str, tuple[HierarchyNode, RawHost]] = {}

    # Pass 1: Internet cloud links for routers and hypervisors
    for host in hosts:
        if not host.is_gateway and not host.is_hypervisor:
            continue
        host_node = hostname_to_node.get(host.hostname)
        if host_node is None:
            continue
        parent = _find_parent(root, host_node.id)
        if parent is None:
            continue
        internet_cloud = _get_or_create_cloud(
            parent, f"internet@{parent.id}", "Internet", "internet"
        )
        links.append(
            TopologyLink(
                source_id=host_node.id,
                target_id=internet_cloud.id,
                in_item_id=host.link_in_item_id,
                out_item_id=host.link_out_item_id,
                lca_node_id=parent.id,
            )
        )

    # Pass 2: Localnet cloud at city level (for routers)
    for host in hosts:
        if not host.is_gateway:
            continue
        host_node = hostname_to_node.get(host.hostname)
        if host_node is None:
            continue
        city_container = _find_parent(root, host_node.id)
        if city_container is None:
            continue
        city = host.inventory.get("site_city", "")
        served_subnets = host.host_networks or [
            s for hyp in city_to_hypervisors.get(city, []) for s in hyp.host_networks
        ]
        for subnet in served_subnets:
            subnet_to_router[subnet] = (host_node, host)
            localnet_city = _get_or_create_cloud(
                city_container,
                f"localnet:{subnet}@{city_container.id}",
                f"localnet\n{subnet}",
                "localnet",
            )
            links.append(
                TopologyLink(
                    source_id=host_node.id,
                    target_id=localnet_city.id,
                    in_item_id=host.lan_in_item_id,
                    out_item_id=host.lan_out_item_id,
                    lca_node_id=city_container.id,
                )
            )
            hyp_container = subnet_to_hyp_container.get(subnet)
            if hyp_container is not None:
                links.append(
                    TopologyLink(
                        source_id=localnet_city.id,
                        target_id=hyp_container.id,
                        in_item_id="",
                        out_item_id="",
                        lca_node_id=city_container.id,
                    )
                )

    # Pass 3: Localnet + router ref inside hypervisor containers
    for container in _iter_containers(root):
        vm_children = [
            c
            for c in container.children
            if c.node_type in ("host", "gateway")
            and isinstance(c.metadata.get("raw_host"), RawHost)
            and c.metadata["raw_host"].host_type == "vm"  # type: ignore[union-attr]
        ]
        if not vm_children:
            continue
        first_vm_host: RawHost = vm_children[0].metadata["raw_host"]  # type: ignore[assignment]
        if not first_vm_host.host_networks:
            continue
        subnet = first_vm_host.host_networks[0]
        router_entry = subnet_to_router.get(subnet)
        if router_entry is None:
            continue
        router_node, router_raw_host = router_entry
        localnet_hyp = _get_or_create_cloud(
            container,
            f"localnet:{subnet}@{container.id}",
            f"localnet\n{subnet}",
            "localnet",
        )
        router_ref = _get_or_create_ref(container, router_node, router_raw_host)
        links.append(
            TopologyLink(
                source_id=router_ref.id,
                target_id=localnet_hyp.id,
                in_item_id=router_raw_host.lan_in_item_id,
                out_item_id=router_raw_host.lan_out_item_id,
                lca_node_id=container.id,
            )
        )
        for vm_child in vm_children:
            vm_host: RawHost = vm_child.metadata["raw_host"]  # type: ignore[assignment]
            links.append(
                TopologyLink(
                    source_id=vm_child.id,
                    target_id=localnet_hyp.id,
                    in_item_id=vm_host.link_in_item_id,
                    out_item_id=vm_host.link_out_item_id,
                    lca_node_id=container.id,
                )
            )

    return HierarchyTree(root=root, links=links)
```

- [ ] **Step 4: Run all builder and renderer tests**

```bash
.venv/bin/pytest tests/unit/builder/ tests/unit/renderer/ -v
```

Expected: all tests pass (renderer tests use `internet_node=False` so they're unaffected).

- [ ] **Step 5: Run full unit test suite**

```bash
.venv/bin/pytest tests/unit/ -v
```

Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/builder/graph.py tests/unit/builder/test_graph.py
git commit -m "feat(builder): replace peer-to-peer logic with internet/localnet cloud node passes"
```

---

## Task 6: Linux Template eth1 Items + INTERFACES Update

**Files:**
- Modify: `src/zabbix_automap/generator/templates/linux_synthetic.yaml`
- Modify: `src/zabbix_automap/generator/metrics/schema.py`

- [ ] **Step 1: Add eth1 TRAP items to `linux_synthetic.yaml`**

Add the two items before the `'Synthetic host availability'` item (near line 628 in the template's items list). Insert after the existing availability trigger block and before the `synthetic.availability` item:

```yaml
    - uuid: a1b2c3d4e5f64a7b8c9d0e1f2a3b4c51
      name: 'eth1 inbound traffic'
      type: TRAP
      key: 'net.if.in[eth1]'
      value_type: UNSIGNED
      units: bps
      tags:
      - tag: component
        value: network
    - uuid: a1b2c3d4e5f64a7b8c9d0e1f2a3b4c52
      name: 'eth1 outbound traffic'
      type: TRAP
      key: 'net.if.out[eth1]'
      value_type: UNSIGNED
      units: bps
      tags:
      - tag: component
        value: network
```

Use a text editor to insert these items into the `items:` list. Place them after the existing memory/CPU/system items and before `'Synthetic host availability'`.

- [ ] **Step 2: Update `INTERFACES["linux"]` in `src/zabbix_automap/generator/metrics/schema.py`**

```python
INTERFACES: dict[str, list[str]] = {
    "linux": ["eth0", "eth1", "lo"],
    "windows": ["Ethernet0"],
    "snmp": ["ether1", "ether2"],
}
```

- [ ] **Step 3: Run unit tests**

```bash
.venv/bin/pytest tests/unit/ -v
```

Expected: all tests pass (no unit tests directly test template YAML content or INTERFACES dict).

- [ ] **Step 4: Commit**

```bash
git add src/zabbix_automap/generator/templates/linux_synthetic.yaml \
        src/zabbix_automap/generator/metrics/schema.py
git commit -m "feat(generator): add eth1 items to linux template; extend INTERFACES for lan metrics"
```

---

## Task 7: Generator Topology Blocks — Macros and host_networks

**Files:**
- Modify: `src/zabbix_automap/generator/topology/router.py`
- Modify: `src/zabbix_automap/generator/topology/hypervisor_cluster.py`
- Modify: `src/zabbix_automap/generator/presets/topology.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/unit/generator/test_topology_blocks.py`:

```python
class TestRouterNodeMacros:
    def test_link_if_macro_set_for_snmp(self) -> None:
        factory = _make_factory()
        RouterNode(os_type="snmp").generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["macros"]["{$LINK_IF}"] == "ether1"

    def test_link_if_macro_set_for_linux(self) -> None:
        factory = _make_factory()
        RouterNode(os_type="linux").generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["macros"]["{$LINK_IF}"] == "eth0"

    def test_link_lan_if_macro_set_for_snmp(self) -> None:
        factory = _make_factory()
        RouterNode(os_type="snmp").generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["macros"]["{$LINK_LAN_IF}"] == "ether2"

    def test_link_lan_if_macro_set_for_linux(self) -> None:
        factory = _make_factory()
        RouterNode(os_type="linux").generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["macros"]["{$LINK_LAN_IF}"] == "eth1"

    def test_host_networks_written_to_inventory(self) -> None:
        factory = _make_factory()
        RouterNode(host_networks=["10.0.1.0/24", "10.0.2.0/24"]).generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["inventory"]["host_networks"] == "10.0.1.0/24,10.0.2.0/24"

    def test_host_networks_empty_by_default(self) -> None:
        factory = _make_factory()
        RouterNode().generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["inventory"]["host_networks"] == ""


class TestHypervisorClusterMacros:
    def test_hypervisor_has_link_if_macro(self) -> None:
        factory = _make_factory()
        HypervisorCluster(mode="small", vms_per_subnet=1).generate(_ctx(factory))
        calls = factory.create_host.call_args_list
        hyp_call = next(c for c in calls if "hyp-" in c[1]["hostname"])
        assert hyp_call[1]["macros"]["{$LINK_IF}"] == "eth0"

    def test_vm_has_link_if_macro(self) -> None:
        factory = _make_factory()
        HypervisorCluster(mode="small", vms_per_subnet=1).generate(_ctx(factory))
        calls = factory.create_host.call_args_list
        vm_call = next(c for c in calls if "vm-" in c[1]["hostname"])
        assert vm_call[1]["macros"]["{$LINK_IF}"] == "eth0"
```

- [ ] **Step 2: Run tests to verify failures**

```bash
.venv/bin/pytest tests/unit/generator/test_topology_blocks.py::TestRouterNodeMacros \
                 tests/unit/generator/test_topology_blocks.py::TestHypervisorClusterMacros -v
```

Expected: FAIL — `RouterNode` has no `{$LINK_IF}` macro in output.

- [ ] **Step 3: Update `src/zabbix_automap/generator/topology/router.py`**

Add `host_networks` field and set macros:

```python
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from zabbix_automap.generator.topology.base import GenerateContext


@dataclass
class RouterNode:
    peer_names: list[str] = field(default_factory=list)
    index: int = 0
    os_type: Literal["linux", "snmp"] = "linux"
    host_networks: list[str] = field(default_factory=list)

    def generate(self, ctx: GenerateContext) -> list[str]:
        router_group_id = ctx.factory.ensure_group("Routers")
        city_prefix = ctx.city.lower()[:3]
        hostname = f"router-{city_prefix}-{self.index:02d}"
        os = self.os_type
        tmpl_id = ctx.template_ids.get(os)
        macros: dict[str, str] = {}
        for i, name in enumerate(self.peer_names):
            key = "{$AUTOMAP_PEER}" if i == 0 else f"{{$AUTOMAP_PEER_{i + 1}}}"
            macros[key] = name
        macros["{$LINK_IF}"] = "ether1" if os == "snmp" else "eth0"
        macros["{$LINK_LAN_IF}"] = "ether2" if os == "snmp" else "eth1"
        visible = hostname
        inventory_os = "Network Device" if os == "snmp" else "Linux"
        hostid = ctx.factory.create_host(
            hostname=hostname,
            visible_name=visible,
            group_ids=[router_group_id],
            inventory={
                "location": ctx.location,
                "site_city": ctx.city,
                "tag": "",
                "type": "router",
                "host_networks": ",".join(self.host_networks),
                "os": inventory_os,
            },
            macros=macros,
            tag_prefix=ctx.tag,
            ip=ctx.ip_pool.next_public_ip(),
            template_ids=[tmpl_id] if tmpl_id else [],
        )
        return [hostid]
```

- [ ] **Step 4: Update `src/zabbix_automap/generator/topology/hypervisor_cluster.py`**

Add `macros={"{$LINK_IF}": "eth0"}` in `_create_hypervisor` and `_create_vm`:

In `_create_hypervisor`, change `macros={}` to:
```python
macros={"{$LINK_IF}": "eth0"},
```

In `_create_vm`, change `macros={}` to:
```python
macros={"{$LINK_IF}": "eth0"},
```

- [ ] **Step 5: Update `src/zabbix_automap/generator/presets/topology.py`**

Pass `host_networks` when constructing `RouterNode`:

```python
if isinstance(cfg, RouterBlockConfig):
    peer_names = [city_lookup[c] for c in cfg.peer_cities]
    return RouterNode(
        peer_names=peer_names,
        index=cfg.index,
        os_type=cfg.os_type,
        host_networks=cfg.host_networks,
    )
```

- [ ] **Step 6: Run tests**

```bash
.venv/bin/pytest tests/unit/generator/ -v
```

Expected: all tests pass.

- [ ] **Step 7: Commit**

```bash
git add src/zabbix_automap/generator/topology/router.py \
        src/zabbix_automap/generator/topology/hypervisor_cluster.py \
        src/zabbix_automap/generator/presets/topology.py
git commit -m "feat(generator): set LINK_IF/LINK_LAN_IF macros on routers and hypervisors; propagate host_networks"
```

---

## Task 8: Renderer — Localnet Element

**Files:**
- Modify: `src/zabbix_automap/renderer/zabbix_sysmap.py`
- Modify: `tests/unit/renderer/test_zabbix_sysmap.py`

- [ ] **Step 1: Write failing test**

Add to `tests/unit/renderer/test_zabbix_sysmap.py`:

```python
def test_localnet_element_included_in_global_map() -> None:
    """A localnet node is rendered as SELEM_IMAGE in the global map payload."""
    from zabbix_automap.models import HierarchyNode, HierarchyTree

    mock_zapi = MagicMock()
    mock_zapi.map.get.return_value = []
    mock_zapi.map.create.return_value = {"sysmapids": ["1"]}

    # Build a tree with a localnet node manually (bypasses full builder)
    root = HierarchyNode(id="root", label="Network", node_type="container", x=0, y=0, width=800, height=600)
    city = HierarchyNode(id="root/Russia", label="Russia", node_type="container", x=0, y=0, width=400, height=300)
    cloud = HierarchyNode(id="localnet:10.0.1.0/24@root/Russia", label="localnet\n10.0.1.0/24", node_type="localnet", x=100, y=100, width=48, height=48)
    city.children.append(cloud)
    root.children.append(city)
    tree = HierarchyTree(root=root, links=[])

    renderer = _make_renderer(mock_zapi, dry_run=True)
    renderer.render_global(tree, _make_result())

    # dry_run=True skips API calls; we test the elements list via render_global
    # Instead, build elements directly
    renderer2 = _make_renderer(mock_zapi, dry_run=False)
    mock_zapi.image.get.return_value = [{"imageid": "99"}]
    elements, _, _ = renderer2._build_global_elements(tree, _make_result())
    localnet_elems = [e for e in elements if e.get("elementtype") == 4]
    assert len(localnet_elems) == 1
    assert localnet_elems[0]["label"] == "localnet\n10.0.1.0/24"
```

- [ ] **Step 2: Run test to verify failure**

```bash
.venv/bin/pytest tests/unit/renderer/test_zabbix_sysmap.py::test_localnet_element_included_in_global_map -v
```

Expected: FAIL — localnet node not rendered (no branch for it).

- [ ] **Step 3: Update `src/zabbix_automap/renderer/zabbix_sysmap.py`**

Add `_localnet_elem` method after `_internet_elem`:

```python
def _localnet_elem(
    self,
    elem_id: str,
    node: HierarchyNode,
    ox: int,
    oy: int,
    scale: float,
    icon_size: int,
) -> dict[str, Any]:
    return {
        "selementid": elem_id,
        "elementtype": SELEM_IMAGE,
        "iconid_off": self._icon_id("internet", icon_size),
        "x": self._sx(node.x, ox, scale),
        "y": self._sx(node.y, oy, scale),
        "label": node.label,
    }
```

In `_build_global_elements`, add `localnet` branch after the `internet` branch:

```python
elif node.node_type == "internet":
    elem_id = self._next_elem_id()
    node_to_elem_id[node.id] = elem_id
    elements.append(self._internet_elem(elem_id, node, ox, oy, scale, result.host_size))
elif node.node_type == "localnet":
    elem_id = self._next_elem_id()
    node_to_elem_id[node.id] = elem_id
    elements.append(self._localnet_elem(elem_id, node, ox, oy, scale, result.host_size))
```

In `_render_level_map`, add `localnet` branch after the `internet` branch in the children loop:

```python
elif child.node_type == "internet":
    elements.append(self._internet_elem(elem_id, child, ox, oy, local_scale, icon_size))
elif child.node_type == "localnet":
    elements.append(self._localnet_elem(elem_id, child, ox, oy, local_scale, icon_size))
```

- [ ] **Step 4: Run tests**

```bash
.venv/bin/pytest tests/unit/renderer/ -v
```

Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/renderer/zabbix_sysmap.py \
        tests/unit/renderer/test_zabbix_sysmap.py
git commit -m "feat(renderer): render localnet cloud nodes as SELEM_IMAGE with subnet label"
```

---

## Task 9: Part C — Visual Tests With Metric Seeds

**Files:**
- Modify: `tests/integration/test_visual.py`

- [ ] **Step 1: Add `_push_metrics` helper and parametrize both test functions**

Replace the content of `tests/integration/test_visual.py`'s two test functions and add the helper. The final versions of the affected sections:

```python
# Add this helper function after the _screenshot() function:

def _push_metrics(zapi: ZabbixAPI, app_config: AppConfig, seed: int) -> None:
    from zabbix_automap.generator.metrics.pusher import MetricsPusher

    pusher = MetricsPusher(
        zapi=zapi,
        seed=seed,
        tag_prefix=app_config.generator.tag_prefix,
    )
    pusher.push_snapshot()


# Replace test_global_map:

@pytest.mark.parametrize("metrics_seed", [42, 90])
def test_global_map(
    logged_in_page: Page,
    generated_maps: dict[str, str],
    app_config: AppConfig,
    zapi: ZabbixAPI,
    metrics_seed: int,
) -> None:
    _push_metrics(zapi, app_config, metrics_seed)
    sysmapid = generated_maps[app_config.map.global_map_name]
    logged_in_page.goto(f"{_ZABBIX_URL}/zabbix.php?action=map.view&sysmapid={sysmapid}&scale=50")
    logged_in_page.wait_for_selector("svg", timeout=10_000)

    svg = logged_in_page.locator("svg").first
    assert svg.locator("image").count() >= 1, "Expected at least one host element"
    assert svg.locator("polyline, line, path").count() >= 1, "Expected topology links"
    assert logged_in_page.locator(".msg-bad").count() == 0, "Error element found"

    _screenshot(logged_in_page, f"{app_config.map.global_map_name}_seed{metrics_seed}")
    _check_layout_integrity(logged_in_page, app_config.map.global_map_name)


# Replace test_hierarchical_maps:

@pytest.mark.parametrize("metrics_seed", [42, 90])
def test_hierarchical_maps(
    logged_in_page: Page,
    generated_maps: dict[str, str],
    app_config: AppConfig,
    zapi: ZabbixAPI,
    metrics_seed: int,
) -> None:
    _push_metrics(zapi, app_config, metrics_seed)
    for name, sysmapid in generated_maps.items():
        logged_in_page.goto(
            f"{_ZABBIX_URL}/zabbix.php?action=map.view&sysmapid={sysmapid}&scale=50"
        )
        logged_in_page.wait_for_selector("svg", timeout=10_000)

        svg = logged_in_page.locator("svg").first
        assert svg.locator("> *").count() > 0, f"Map '{name}' SVG is empty"
        assert logged_in_page.locator(".msg-bad").count() == 0, f"Error on map '{name}'"

        _screenshot(logged_in_page, f"{name}_seed{metrics_seed}")
        _check_layout_integrity(logged_in_page, name)
```

- [ ] **Step 2: Run unit tests (visual tests require Zabbix)**

```bash
.venv/bin/pytest tests/unit/ -v
```

Expected: all pass (no unit tests cover test_visual.py).

- [ ] **Step 3: Verify import syntax with ruff**

```bash
.venv/bin/ruff check tests/integration/test_visual.py
.venv/bin/mypy tests/integration/test_visual.py
```

Expected: no errors (ZabbixAPI type is already imported in the file).

- [ ] **Step 4: Commit**

```bash
git add tests/integration/test_visual.py
git commit -m "feat(tests): parametrize visual tests by metrics_seed (42=healthy, 90=chaos)"
```

---

## Verification

After all 9 tasks:

- [ ] **Full unit suite green**

```bash
.venv/bin/pytest tests/unit/ -v
```

Expected: 0 failures.

- [ ] **Static analysis**

```bash
.venv/bin/ruff check .
.venv/bin/mypy .
```

Expected: 0 errors.

- [ ] **Integration test (requires Docker)**

```bash
scripts/test-visual.sh
```

Expected: screenshots saved in `tests/integration/screenshots/` with `_seed42` and `_seed90` suffixes. Cloud nodes (Internet, localnet) visible in maps. Paris router hub visible in global map.
