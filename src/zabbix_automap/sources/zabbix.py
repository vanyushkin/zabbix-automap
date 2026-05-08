"""Zabbix MonitoringSource adapter."""

from __future__ import annotations

import time
from typing import Any

from zabbix_utils import ZabbixAPI
from zabbix_utils.exceptions import APIRequestError, ProcessingError

from zabbix_automap.contracts import HostInterface, HostItem, RawHostFacts
from zabbix_automap.sources.base import HostQuery, SourceHealth


class ZabbixMonitoringSource:
    name: str = "zabbix"

    def __init__(self, zapi: ZabbixAPI) -> None:
        self._zapi = zapi

    def fetch_hosts(self, query: HostQuery) -> list[RawHostFacts]:
        filter_arg: dict[str, Any] = {}
        if query.status == "enabled":
            filter_arg["status"] = 0

        get_kwargs: dict[str, Any] = {
            "filter": filter_arg,
            "selectInventory": "extend",
            "selectTags": ["tag", "value"],
            "selectMacros": ["macro", "value"],
            # Template-inherited macros (e.g. {$AUTOMAP_HOST_IF}=ens5 set
            # once on a Linux template and inherited by every host) must
            # surface in RawHostFacts.macros so resolvers like
            # resolve_host_traffic_item_keys see them. Host-level macros
            # take precedence in the merge below per Zabbix semantics.
            "selectInheritedMacros": ["macro", "value"],
            "selectInterfaces": ["ip", "main", "type"],
            "selectHostGroups": ["name"],
            "output": ["hostid", "host", "name"],
        }

        if query.groups is not None:
            group_lookup: list[dict[str, Any]] = self._zapi.hostgroup.get(
                filter={"name": query.groups}, output=["groupid"]
            )
            group_ids = [str(g["groupid"]) for g in group_lookup]
            if not group_ids:
                return []
            get_kwargs["groupids"] = group_ids

        if query.tags is not None:
            tag_filters: list[dict[str, str]] = []
            for tag_key, tag_values in query.tags.items():
                for v in tag_values:
                    tag_filters.append({"tag": tag_key, "value": v, "operator": "1"})
            if tag_filters:
                get_kwargs["tags"] = tag_filters

        raw_hosts: list[dict[str, Any]] = self._zapi.host.get(**get_kwargs)
        return [self._to_facts(h) for h in raw_hosts]

    def _to_facts(self, h: dict[str, Any]) -> RawHostFacts:
        interfaces = [
            HostInterface(
                name=str(i.get("type", "")),
                ip=str(i["ip"]),
                is_main=str(i.get("main", "0")) == "1",
            )
            for i in h.get("interfaces", [])
        ]

        inventory: dict[str, str] = {k: v for k, v in (h.get("inventory") or {}).items() if v}

        tags: dict[str, list[str]] = {}
        for tag_obj in h.get("tags", []):
            tags.setdefault(tag_obj["tag"], []).append(tag_obj["value"])

        # Merge template-inherited macros first, then host-level so host
        # values override the inherited defaults (Zabbix host > template).
        inherited = {m["macro"]: m["value"] for m in h.get("inheritedMacros", [])}
        host_level = {m["macro"]: m["value"] for m in h.get("macros", [])}
        macros = {**inherited, **host_level}
        groups = [g["name"] for g in h.get("hostgroups", [])]

        return RawHostFacts(
            source=self.name,
            host_id=str(h["hostid"]),
            technical_name=str(h["host"]),
            display_name=str(h.get("name", h["host"])),
            interfaces=interfaces,
            inventory=inventory,
            tags=tags,
            macros=macros,
            groups=groups,
            items=[],
        )

    def fetch_items(
        self, host_ids: list[str], key_prefixes: list[str]
    ) -> dict[str, list[HostItem]]:
        if not host_ids or not key_prefixes:
            return {}

        all_items: list[dict[str, Any]] = []
        for prefix in key_prefixes:
            items = self._zapi.item.get(
                hostids=host_ids,
                search={"key_": prefix},
                startSearch=True,
                output=["itemid", "hostid", "key_", "units"],
            )
            all_items.extend(items)

        result: dict[str, list[HostItem]] = {}
        for item in all_items:
            host_id = str(item["hostid"])
            host_item = HostItem(
                item_id=str(item["itemid"]),
                key=str(item["key_"]),
                units=str(item.get("units", "")),
            )
            result.setdefault(host_id, []).append(host_item)
        return result

    def resolve_macro(self, host_id: str, macro_name: str) -> str | None:
        # Host-level macros first (Zabbix's `inherited` flag, when True, EXCLUDES
        # host-level definitions and returns only template/global inheritance).
        host_macros: list[dict[str, Any]] = self._zapi.usermacro.get(
            hostids=[host_id],
            filter={"macro": macro_name},
            output=["value"],
        )
        if host_macros:
            return str(host_macros[0]["value"])
        # Fall back to template-inherited macros.
        inherited: list[dict[str, Any]] = self._zapi.usermacro.get(
            hostids=[host_id],
            filter={"macro": macro_name},
            output=["value"],
            inherited=True,
        )
        if inherited:
            return str(inherited[0]["value"])
        return None

    def health_check(self) -> SourceHealth:
        start = time.monotonic()
        try:
            version = self._zapi.apiinfo.version()
        except (APIRequestError, ProcessingError, OSError) as exc:
            return SourceHealth(
                available=False,
                version="",
                latency_ms=(time.monotonic() - start) * 1000,
                error=str(exc),
            )
        return SourceHealth(
            available=True,
            version=str(version),
            latency_ms=(time.monotonic() - start) * 1000,
        )
