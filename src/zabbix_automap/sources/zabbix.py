"""Zabbix MonitoringSource adapter."""

from __future__ import annotations

import time
from typing import Any

from zabbix_utils import ZabbixAPI
from zabbix_utils.exceptions import APIRequestError, ProcessingError

from zabbix_automap.contracts import HostInterface, HostItem, RawHostFacts
from zabbix_automap.sources.base import HostQuery, SourceHealth


def _filter_hosts_by_tag_prefix(
    hosts: list[RawHostFacts], prefix: str | None
) -> list[RawHostFacts]:
    """Return only hosts that carry at least one tag whose name starts with *prefix*.

    When *prefix* is ``None`` the list is returned unchanged (opt-in, no
    default filtering).  Tag names are compared against the prefix using
    ``str.startswith`` — the tag value is not considered.
    """
    if prefix is None:
        return hosts
    return [h for h in hosts if any(tag.startswith(prefix) for tag in h.tags)]


class ZabbixMonitoringSource:
    """``MonitoringSource`` adapter for Zabbix.

    Talks to ``host.get`` / ``hostgroup.get`` / ``usermacro.get`` / ``item.get`` /
    ``apiinfo.version`` to materialise ``RawHostFacts``.
    """

    name: str = "zabbix"

    def __init__(self, zapi: ZabbixAPI, *, host_filter_tag: str | None = None) -> None:
        self._zapi = zapi
        self._host_filter_tag = host_filter_tag

    def fetch_hosts(self, query: HostQuery) -> list[RawHostFacts]:
        """Fetch hosts matching ``query`` via ``host.get``; merges template-inherited macros."""
        filter_arg: dict[str, Any] = {}
        if query.status == "enabled":
            filter_arg["status"] = 0

        get_kwargs: dict[str, Any] = {
            "filter": filter_arg,
            "selectInventory": "extend",
            "selectTags": ["tag", "value"],
            "selectMacros": ["macro", "value"],
            # Linked-template ids per host so we can pull template-inherited
            # macros separately and merge them into RawHostFacts.macros.
            "selectParentTemplates": ["templateid"],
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
        # Template-inherited macros (e.g. {$AUTOMAP_HOST_IF}=ens5 set on a
        # Linux template and inherited by every linked host) are NOT returned
        # by host.get's selectMacros — Zabbix only includes host-level entries
        # there. Walk parentTemplates and pull each template's macros via
        # usermacro.get so resolvers like resolve_host_traffic_item_keys see
        # them through RawHostFacts.macros.
        host_template_ids: dict[str, list[str]] = {}
        all_template_ids: set[str] = set()
        for h in raw_hosts:
            tids = [str(t["templateid"]) for t in h.get("parentTemplates", [])]
            host_template_ids[str(h["hostid"])] = tids
            all_template_ids.update(tids)
        template_macros = self._fetch_template_macros(sorted(all_template_ids))

        facts = [
            self._to_facts(
                h,
                self._merge_template_macros(host_template_ids, template_macros, str(h["hostid"])),
            )
            for h in raw_hosts
        ]
        return _filter_hosts_by_tag_prefix(facts, self._host_filter_tag)

    def _fetch_template_macros(self, template_ids: list[str]) -> dict[str, dict[str, str]]:
        """Return ``{template_id: {macro: value}}`` for every requested template.

        In Zabbix's data model templateid IS a hostid for ``usermacro.get`` —
        passing the linked-template ids returns those templates' user macros
        directly, which is what gets inherited by linked hosts.
        """
        if not template_ids:
            return {}
        raw: list[dict[str, Any]] = self._zapi.usermacro.get(
            hostids=template_ids,
            output=["hostid", "macro", "value"],
        )
        result: dict[str, dict[str, str]] = {}
        for entry in raw:
            tid = str(entry["hostid"])
            result.setdefault(tid, {})[str(entry["macro"])] = str(entry["value"])
        return result

    @staticmethod
    def _merge_template_macros(
        host_templates: dict[str, list[str]],
        template_macros: dict[str, dict[str, str]],
        host_id: str,
    ) -> dict[str, str]:
        """Aggregate macros across every template linked to ``host_id``.

        Templates are merged in their parentTemplates order; when two
        templates define the same macro the last one wins. Recursive
        template-of-template inheritance is not chased — direct parents
        cover the common deployment shape.
        """
        result: dict[str, str] = {}
        for tid in host_templates.get(host_id, []):
            result.update(template_macros.get(tid, {}))
        return result

    def _to_facts(self, h: dict[str, Any], inherited_macros: dict[str, str]) -> RawHostFacts:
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

        # Template-inherited macros provide the defaults; host-level entries
        # override them per Zabbix semantics (host > template).
        host_level = {m["macro"]: m["value"] for m in h.get("macros", [])}
        macros = {**inherited_macros, **host_level}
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
        """Batched ``item.get`` lookup — one call per prefix, results grouped by ``host_id``."""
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
        """Resolve via ``usermacro.get``; host-level wins, falls back to template/global."""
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
        """Probe ``apiinfo.version``; reports availability + latency, errors yield unavailable."""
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
