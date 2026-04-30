from __future__ import annotations

import logging
import random
import time
from typing import Any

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


class MetricsPusher:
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
        return self._zapi.host.get(  # type: ignore[no-any-return]
            tags=[{"tag": self._tag_prefix, "value": "true"}],
            output=["hostid", "host"],
            selectInventory=["os"],
        )

    def _os_type(self, host: dict[str, Any]) -> OsType:
        os_val: str = (host.get("inventory") or {}).get("os", "Linux")
        return "windows" if os_val.lower().startswith("windows") else "linux"

    def _ensure_metric_items(self, hosts: list[dict[str, Any]]) -> None:  # pylint: disable=too-many-branches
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
            h_rng = random.Random(self._engine.seed + sum(ord(c) for c in hostname))
            part_count = h_rng.randint(2, len(PARTITIONS[os]))
            parts = PARTITIONS[os][:part_count]

            for part in parts:
                for metric, vtype, unit in [
                    ("used", _VTYPE_UINT, "B"),
                    ("total", _VTYPE_UINT, "B"),
                ]:
                    key = f"vfs.fs.size[{part},{metric}]"
                    if key not in existing:
                        all_to_create.append(self._item_def(hid, key, vtype, unit))
                inode_key = f"vfs.fs.inode[{part},pfree]"
                if inode_key not in existing:
                    all_to_create.append(self._item_def(hid, inode_key, _VTYPE_FLOAT, "%"))
                dev = part.lstrip("/").replace(":", "") or "sda"
                for metric in ("read", "write"):
                    key = f"vfs.dev.{metric}.rate[{dev}]"
                    if key not in existing:
                        all_to_create.append(self._item_def(hid, key, _VTYPE_FLOAT, "ops"))

            for iface in INTERFACES[os]:
                for direction in ("in", "out"):
                    key = f"net.if.{direction}[{iface}]"
                    if key not in existing:
                        all_to_create.append(self._item_def(hid, key, _VTYPE_UINT, "bps"))

            for svc in SERVICES[os]:
                key = f"proc.num[{svc}]" if os == "linux" else f"service.info[{svc}]"
                if key not in existing:
                    all_to_create.append(self._item_def(hid, key, _VTYPE_UINT, ""))

            for key in ("system.hostname", "system.uname"):
                if key not in existing:
                    all_to_create.append(self._item_def(hid, key, _VTYPE_TEXT, ""))

        if all_to_create:
            self._zapi.item.create(all_to_create)
            logger.info("Created %d metric items across %d hosts", len(all_to_create), len(hosts))

    @staticmethod
    def _is_known_numeric_key(key: str) -> bool:
        return (
            ",total]" in key
            or ",used]" in key
            or "vfs.fs.inode" in key
            or "vfs.dev." in key
            or "net.if." in key
            or "proc.num[" in key
            or "service.info[" in key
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
            scenario = self._engine.scenario_for(hostname)
            h_rng = random.Random(self._engine.seed + sum(ord(c) for c in hostname))
            part_count = h_rng.randint(2, len(PARTITIONS[os]))
            parts = PARTITIONS[os][:part_count]

            for item in host_items:
                key: str = item["key_"]
                iid: str = item.get("itemid", "")
                if not iid:
                    continue
                vtype = int(item["value_type"])

                if vtype == _VTYPE_TEXT:
                    value: str = (
                        hostname
                        if key == "system.hostname"
                        else ("Linux vm 5.15.0" if os == "linux" else "Windows Server 2019")
                    )
                    payloads.append({"itemid": iid, "value": value, "clock": str(now)})
                    continue

                if not self._is_known_numeric_key(key):
                    continue

                fval = self._compute_numeric(key, iid, scenario, os, parts)
                payloads.append({"itemid": iid, "value": str(int(fval)), "clock": str(now)})

        if payloads:
            self._zapi.history.push(payloads)
            logger.debug("history.push: %d values", len(payloads))

    def _compute_numeric(  # pylint: disable=too-many-return-statements
        self,
        key: str,
        iid: str,
        scenario: Scenario,
        os: OsType,
        parts: list[str],
    ) -> float:
        stype = scenario.type
        sidx = scenario.affected_index % max(len(parts), 1)

        if ",total]" in key:
            return float(PARTITION_TOTAL_BYTES)

        if ",used]" in key:
            part = key.split("[")[1].split(",")[0]
            affected = sidx < len(parts) and parts[sidx] == part
            if stype == "disk_critical" and affected:
                return PARTITION_TOTAL_BYTES * self._walk(iid, *RANGE_DISK_CRITICAL)
            if stype == "disk_warning" and affected:
                return PARTITION_TOTAL_BYTES * self._walk(iid, *RANGE_DISK_WARNING)
            return PARTITION_TOTAL_BYTES * self._walk(iid, *RANGE_DISK_HEALTHY)

        if "vfs.fs.inode" in key:
            return self._walk(iid, *RANGE_INODE_FREE)

        if "vfs.dev." in key:
            return self._walk(iid, *RANGE_IOPS)

        if "net.if." in key:
            ifaces = INTERFACES[os]
            try:
                raw_iface = key.split("[")[1].rstrip("]")
                idx = ifaces.index(raw_iface)
            except (IndexError, ValueError):
                idx = 0
            if stype == "net_saturated" and idx == scenario.affected_index % len(ifaces):
                return IFACE_CAPACITY_BPS * self._walk(iid, *RANGE_IFACE_SATURATED)
            return IFACE_CAPACITY_BPS * self._walk(iid, *RANGE_IFACE_HEALTHY)

        if "proc.num[" in key or "service.info[" in key:
            svcs = SERVICES[os]
            svc_name = key.split("[")[1].rstrip("]")
            if stype == "service_down" and svcs[scenario.affected_index % len(svcs)] == svc_name:
                return 0.0 if self._rng.random() > 0.1 else 1.0
            return 1.0

        return 0.0

    def _walk(self, key: str, lo: float, hi: float) -> float:
        current = self._state.get(key, (lo + hi) / 2.0)
        delta = self._rng.uniform(-WALK_DELTA, WALK_DELTA)
        new_val = max(lo, min(hi, current + delta))
        self._state[key] = new_val
        return new_val
