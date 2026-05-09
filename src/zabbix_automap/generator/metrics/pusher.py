"""Push synthetic metric values into Zabbix trapper items for generated hosts."""

from __future__ import annotations

import logging
import random
import time
from typing import Any, cast

from zabbix_utils import ZabbixAPI

from zabbix_automap.generator.metrics.scenario import Scenario, ScenarioEngine
from zabbix_automap.generator.metrics.schema import (
    IFACE_CAPACITY_BPS,
    INTERFACES,
    PARTITION_TOTAL_BYTES,
    PARTITIONS,
    RANGE_DISK_CRITICAL,
    RANGE_DISK_HEALTHY,
    RANGE_DISK_WARNING,
    RANGE_IFACE_HEALTHY,
    RANGE_IFACE_SATURATED,
    RANGE_INODE_FREE,
    RANGE_IOPS,
    SERVICES,
    WALK_DELTA,
    OsType,
)

logger = logging.getLogger(__name__)

_TYPE_TRAPPER = 2
_VTYPE_FLOAT = 0
_VTYPE_UINT = 3
_VTYPE_TEXT = 4

# Zabbix server picks up newly-created trapper items on its config-cache
# heartbeat (~10 s by default). history.push before that returns
# {'response': 'success'} but values are silently discarded, so we wait once
# after item.create before the first push.
_CONFIG_CACHE_DELAY_S = 12.0


class MetricsPusher:
    """Create per-host trapper items as needed and push synthetic metric values."""

    def __init__(self, zapi: ZabbixAPI, seed: int, tag_prefix: str) -> None:
        self._zapi = zapi
        self._engine = ScenarioEngine(seed)
        self._tag_prefix = tag_prefix
        self._rng = random.Random(seed)
        self._state: dict[str, float] = {}

    def push_snapshot(self) -> None:
        """Create per-host metric items if missing, then push initial values."""
        hosts = self._get_generated_hosts()
        if not hosts:
            logger.warning("No generated hosts found (tag_prefix=%r)", self._tag_prefix)
            return
        self._ensure_metric_items(hosts)
        self._push_values(hosts)

    def push_loop(self, interval: int) -> None:
        """Push values every `interval` seconds until KeyboardInterrupt."""
        hosts = self._get_generated_hosts()
        if not hosts:
            logger.warning("No generated hosts found (tag_prefix=%r)", self._tag_prefix)
            return
        self._ensure_metric_items(hosts)
        try:
            while True:
                self._push_values(hosts)
                logger.info("Metrics pushed for %d hosts, sleeping %ds", len(hosts), interval)
                time.sleep(interval)
        except KeyboardInterrupt:
            pass

    def _get_generated_hosts(self) -> list[dict[str, Any]]:
        return cast(
            list[dict[str, Any]],
            self._zapi.host.get(
                tags=[{"tag": self._tag_prefix, "value": "true"}],
                output=["hostid", "host"],
                selectInventory=["os"],
                selectTags=["tag", "value"],
            ),
        )

    def _os_type(self, host: dict[str, Any]) -> OsType:
        os_val: str = (host.get("inventory") or {}).get("os", "Linux")
        if os_val.lower().startswith("windows"):
            return "windows"
        if "network" in os_val.lower():
            return "snmp"
        return "linux"

    @staticmethod
    def _vpn_iface(host: dict[str, Any], os: OsType) -> str | None:
        """Return tunnel-iface name for VPN-tagged hosts; mirror the resolver
        in :mod:`zabbix_automap.sources.vpn_traffic_items` so the items the
        pusher creates match the keys the prefetch will look for. SNMP hosts
        intentionally don't get a VPN iface — the synthetic topology models
        VPN endpoints as agent-mode servers only."""
        tags = host.get("tags") or []
        if not any(t.get("tag") == "automap.vpn_localnet" for t in tags):
            return None
        if os == "windows":
            return "Tunnel0"
        if os == "snmp":
            return None
        return "tun0"

    def _ensure_metric_items(self, hosts: list[dict[str, Any]]) -> None:
        hostids = [h["hostid"] for h in hosts]
        existing_raw: list[dict[str, Any]] = self._zapi.item.get(
            hostids=hostids,
            output=["key_", "hostid"],
            filter={"type": _TYPE_TRAPPER},
        )
        existing_by_host: dict[str, set[str]] = {}
        for item in existing_raw:
            existing_by_host.setdefault(item["hostid"], set()).add(item["key_"])

        all_to_create: list[dict[str, Any]] = []
        for host in hosts:
            hid = host["hostid"]
            hostname = host["host"]
            os = self._os_type(host)
            existing = existing_by_host.get(hid, set())
            all_to_create.extend(self._availability_items(hid, existing))
            if os == "snmp":
                all_to_create.extend(self._net_items(hid, "snmp", existing))
                all_to_create.extend(self._snmp_status_items(hid, existing))
                all_to_create.extend(self._snmp_system_items(hid, existing))
            else:
                h_rng = random.Random(self._engine.seed + sum(ord(c) for c in hostname))
                part_count = h_rng.randint(2, len(PARTITIONS[os]))
                parts = PARTITIONS[os][:part_count]
                all_to_create.extend(self._disk_items(hid, parts, existing))
                all_to_create.extend(self._net_items(hid, os, existing))
                all_to_create.extend(self._service_items(hid, os, existing))
                all_to_create.extend(self._system_items(hid, existing))
                vpn_iface = self._vpn_iface(host, os)
                if vpn_iface is not None:
                    all_to_create.extend(self._vpn_iface_items(hid, vpn_iface, existing))

        if all_to_create:
            self._zapi.item.create(all_to_create)
            logger.info("Created %d metric items across %d hosts", len(all_to_create), len(hosts))
            logger.info(
                "Sleeping %.0fs for Zabbix to refresh config cache before first push",
                _CONFIG_CACHE_DELAY_S,
            )
            time.sleep(_CONFIG_CACHE_DELAY_S)

    def _availability_items(self, hid: str, existing: set[str]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        if "synthetic.availability" not in existing:
            result.append(self._item_def(hid, "synthetic.availability", _VTYPE_UINT, ""))
        if "agent.ping" not in existing:
            result.append(self._item_def(hid, "agent.ping", _VTYPE_UINT, ""))
        return result

    def _disk_items(self, hid: str, parts: list[str], existing: set[str]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for part in parts:
            for metric, vtype, unit in [
                ("used", _VTYPE_UINT, "B"),
                ("total", _VTYPE_UINT, "B"),
            ]:
                key = f"vfs.fs.size[{part},{metric}]"
                if key not in existing:
                    result.append(self._item_def(hid, key, vtype, unit))
            inode_key = f"vfs.fs.inode[{part},pfree]"
            if inode_key not in existing:
                result.append(self._item_def(hid, inode_key, _VTYPE_FLOAT, "%"))
            dev = part.lstrip("/").replace(":", "") or "sda"
            for metric in ("read", "write"):
                key = f"vfs.dev.{metric}.rate[{dev}]"
                if key not in existing:
                    result.append(self._item_def(hid, key, _VTYPE_FLOAT, "ops"))
        return result

    def _net_items(self, hid: str, os: OsType, existing: set[str]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for iface in INTERFACES[os]:
            for direction in ("in", "out"):
                key = f"net.if.{direction}[{iface}]"
                if key not in existing:
                    result.append(self._item_def(hid, key, _VTYPE_UINT, "bps"))
        return result

    def _vpn_iface_items(self, hid: str, iface: str, existing: set[str]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for direction in ("in", "out"):
            key = f"net.if.{direction}[{iface}]"
            if key not in existing:
                result.append(self._item_def(hid, key, _VTYPE_UINT, "bps"))
        return result

    def _service_items(self, hid: str, os: OsType, existing: set[str]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for svc in SERVICES[os]:
            key = f"proc.num[{svc}]" if os == "linux" else f"service.info[{svc}]"
            if key not in existing:
                result.append(self._item_def(hid, key, _VTYPE_UINT, ""))
        return result

    def _system_items(self, hid: str, existing: set[str]) -> list[dict[str, Any]]:
        return [
            self._item_def(hid, key, _VTYPE_TEXT, "")
            for key in ("system.hostname", "system.uname")
            if key not in existing
        ]

    def _snmp_status_items(self, hid: str, existing: set[str]) -> list[dict[str, Any]]:
        return [
            self._item_def(hid, f"net.if.status[{iface}]", _VTYPE_UINT, "")
            for iface in INTERFACES["snmp"]
            if f"net.if.status[{iface}]" not in existing
        ]

    def _snmp_system_items(self, hid: str, existing: set[str]) -> list[dict[str, Any]]:
        item_specs = [
            ("system.descr[sysDescr.0]", _VTYPE_TEXT, ""),
            ("system.sw.os[mtxrLicVersion.0]", _VTYPE_TEXT, ""),
            ("system.net.uptime[sysUpTime.0]", _VTYPE_UINT, ""),
            ("vm.memory.util[memoryUsedPercentage.Memory]", _VTYPE_FLOAT, "%"),
            ("system.cpu.util[hrProcessorLoad.0]", _VTYPE_FLOAT, "%"),
        ]
        return [
            self._item_def(hid, key, vtype, unit)
            for key, vtype, unit in item_specs
            if key not in existing
        ]

    @staticmethod
    def _is_known_numeric_key(key: str) -> bool:
        return (
            key in ("synthetic.availability", "agent.ping")
            or ",total]" in key
            or ",used]" in key
            or "vfs.fs.inode" in key
            or "vfs.dev." in key
            or "net.if.status[" in key
            or "net.if." in key
            or "proc.num[" in key
            or "service.info[" in key
            or "vm.memory.util[" in key
            or "system.cpu.util[" in key
            or "system.net.uptime[" in key
        )

    @staticmethod
    def _item_def(hostid: str, key: str, value_type: int, units: str) -> dict[str, Any]:
        return {
            "hostid": hostid,
            "name": key,
            "key_": key,
            "type": _TYPE_TRAPPER,
            "value_type": value_type,
            "units": units,
            "delay": 0,
        }

    def _push_values(self, hosts: list[dict[str, Any]]) -> None:
        hostids = [h["hostid"] for h in hosts]
        items: list[dict[str, Any]] = self._zapi.item.get(
            hostids=hostids,
            output=["itemid", "key_", "hostid", "value_type"],
            filter={"type": _TYPE_TRAPPER},
        )
        host_map = {h["hostid"]: h for h in hosts}
        items_by_host: dict[str, list[dict[str, Any]]] = {}
        for item in items:
            items_by_host.setdefault(item["hostid"], []).append(item)

        now = int(time.time())
        payloads: list[dict[str, str]] = []
        for hid, host_items in items_by_host.items():
            host = host_map[hid]
            hostname = host["host"]
            os = self._os_type(host)
            scenario = self._engine.scenario_for(hostname, os)
            parts: list[str] = []
            if os != "snmp":
                h_rng = random.Random(self._engine.seed + sum(ord(c) for c in hostname))
                part_count = h_rng.randint(2, len(PARTITIONS[os]))
                parts = PARTITIONS[os][:part_count]

            for item in host_items:
                key: str = item["key_"]
                iid: str = item.get("itemid", "")
                if not iid:
                    continue
                vtype = int(item["value_type"])

                if key in ("synthetic.availability", "agent.ping"):
                    down = key == "synthetic.availability" and scenario.type == "host_down"
                    val = "0" if down else "1"
                    payloads.append({"itemid": iid, "value": val, "clock": str(now)})
                    continue

                if vtype == _VTYPE_TEXT:
                    if os == "snmp":
                        if key == "system.descr[sysDescr.0]":
                            payloads.append(
                                {
                                    "itemid": iid,
                                    "value": "MikroTik RouterOS 7.15.3 (stable) on CCR2004-16G-2S+",
                                    "clock": str(now),
                                }
                            )
                        elif key == "system.sw.os[mtxrLicVersion.0]":
                            payloads.append({"itemid": iid, "value": "7.15.3", "clock": str(now)})
                    else:
                        value: str = (
                            hostname
                            if key == "system.hostname"
                            else ("Linux vm 5.15.0" if os == "linux" else "Windows Server 2019")
                        )
                        payloads.append({"itemid": iid, "value": value, "clock": str(now)})
                    continue

                if not self._is_known_numeric_key(key):
                    continue

                if os == "snmp":
                    fval = self._compute_snmp(key, iid, scenario)
                else:
                    fval = self._compute_numeric(key, iid, scenario, os, parts)
                payloads.append({"itemid": iid, "value": str(int(fval)), "clock": str(now)})

        if payloads:
            self._zapi.history.push(payloads)
            logger.debug("history.push: %d values", len(payloads))

    def _compute_snmp(self, key: str, iid: str, scenario: Scenario) -> float:
        if "net.if.status[" in key:
            return self._compute_snmp_status(key, scenario)
        if "net.if." in key:
            return self._compute_snmp_traffic(key, iid, scenario)
        if "vm.memory.util[" in key:
            lo, hi = (70.0, 85.0) if scenario.type == "net_saturated" else (20.0, 60.0)
            return self._walk(iid, lo, hi)
        if "system.cpu.util[" in key:
            lo, hi = (60.0, 90.0) if scenario.type == "net_saturated" else (5.0, 40.0)
            return self._walk(iid, lo, hi)
        if "system.net.uptime[" in key:
            current = self._state.get(iid, 100_000.0)
            new_val = current + self._rng.uniform(5_000.0, 7_000.0)
            self._state[iid] = new_val
            return new_val
        return 0.0

    def _compute_snmp_status(self, key: str, scenario: Scenario) -> float:
        ifaces = INTERFACES["snmp"]
        iface = key.split("[")[1].rstrip("]")
        try:
            idx = ifaces.index(iface)
        except ValueError:
            return 1.0
        affected = scenario.type == "link_down" and idx == scenario.affected_index % len(ifaces)
        return 2.0 if affected else 1.0

    def _compute_snmp_traffic(self, key: str, iid: str, scenario: Scenario) -> float:
        ifaces = INTERFACES["snmp"]
        iface = key.split("[")[1].rstrip("]")
        try:
            idx = ifaces.index(iface)
        except ValueError:
            idx = 0
        is_affected = idx == scenario.affected_index % len(ifaces)
        if scenario.type == "link_down" and is_affected:
            return IFACE_CAPACITY_BPS * 0.002
        if scenario.type == "net_saturated" and is_affected:
            return IFACE_CAPACITY_BPS * self._walk(iid, *RANGE_IFACE_SATURATED)
        return IFACE_CAPACITY_BPS * self._walk(iid, *RANGE_IFACE_HEALTHY)

    def _compute_numeric(
        self,
        key: str,
        iid: str,
        scenario: Scenario,
        os: OsType,
        parts: list[str],
    ) -> float:
        if "vfs.fs." in key:
            return self._compute_vfs(key, iid, scenario, parts)
        if "vfs.dev." in key:
            return self._walk(iid, *RANGE_IOPS)
        if "net.if." in key:
            return self._compute_net(key, iid, scenario, os)
        if "proc.num[" in key or "service.info[" in key:
            return self._compute_service(key, scenario, os)
        return 0.0

    def _compute_vfs(self, key: str, iid: str, scenario: Scenario, parts: list[str]) -> float:
        if ",total]" in key:
            return float(PARTITION_TOTAL_BYTES)
        if "vfs.fs.inode" in key:
            return self._walk(iid, *RANGE_INODE_FREE)
        sidx = scenario.affected_index % max(len(parts), 1)
        part = key.split("[")[1].split(",")[0]
        affected = sidx < len(parts) and parts[sidx] == part
        if scenario.type == "disk_critical" and affected:
            return PARTITION_TOTAL_BYTES * self._walk(iid, *RANGE_DISK_CRITICAL)
        if scenario.type == "disk_warning" and affected:
            return PARTITION_TOTAL_BYTES * self._walk(iid, *RANGE_DISK_WARNING)
        return PARTITION_TOTAL_BYTES * self._walk(iid, *RANGE_DISK_HEALTHY)

    def _compute_net(self, key: str, iid: str, scenario: Scenario, os: OsType) -> float:
        ifaces = INTERFACES[os]
        try:
            raw_iface = key.split("[")[1].rstrip("]")
            idx = ifaces.index(raw_iface)
        except (IndexError, ValueError):
            idx = 0
        if scenario.type == "net_saturated" and idx == scenario.affected_index % len(ifaces):
            return IFACE_CAPACITY_BPS * self._walk(iid, *RANGE_IFACE_SATURATED)
        return IFACE_CAPACITY_BPS * self._walk(iid, *RANGE_IFACE_HEALTHY)

    def _compute_service(self, key: str, scenario: Scenario, os: OsType) -> float:
        svcs = SERVICES[os]
        svc_name = key.split("[")[1].rstrip("]")
        affected_svc = svcs[scenario.affected_index % len(svcs)]
        if scenario.type == "service_down" and affected_svc == svc_name:
            return 0.0 if self._rng.random() > 0.1 else 1.0
        return 1.0

    def _walk(self, key: str, lo: float, hi: float) -> float:
        current = self._state.get(key, (lo + hi) / 2.0)
        delta = self._rng.uniform(-WALK_DELTA, WALK_DELTA)
        new_val = max(lo, min(hi, current + delta))
        self._state[key] = new_val
        return new_val
