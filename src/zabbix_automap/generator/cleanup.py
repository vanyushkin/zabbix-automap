from __future__ import annotations

import logging

from zabbix_utils import ZabbixAPI  # type: ignore[import-untyped]

logger = logging.getLogger(__name__)


def cleanup_generated(zapi: ZabbixAPI, tag_prefix: str, name_prefix: str) -> None:
    """
    Remove all Zabbix objects created by the generator.
    - Hosts: identified by tag {tag_prefix}=true
    - Maps: identified by name starting with {name_prefix}: or matching global/root names
    Always call with user confirmation before invoking.
    """
    hosts: list[dict[str, str]] = zapi.host.get(
        tags=[{"tag": tag_prefix, "value": "true", "operator": 0}],
        output=["hostid", "host"],
    )
    if hosts:
        host_ids = [h["hostid"] for h in hosts]
        zapi.host.delete(*host_ids)
        logger.info("Deleted %d generated hosts", len(host_ids))

    maps: list[dict[str, str]] = zapi.map.get(output=["sysmapid", "name"])
    target_maps = [
        m
        for m in maps
        if m["name"].startswith(f"{name_prefix}:")
        or m["name"] == "Network Global"
        or m["name"] == "Network Overview"
    ]
    if target_maps:
        map_ids = [m["sysmapid"] for m in target_maps]
        zapi.map.delete(*map_ids)
        logger.info("Deleted %d generated maps", len(map_ids))
