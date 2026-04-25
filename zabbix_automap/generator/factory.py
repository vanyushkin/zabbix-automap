from __future__ import annotations

import logging
from typing import Any

from zabbix_utils import ZabbixAPI  # type: ignore[import-untyped]

logger = logging.getLogger(__name__)


class ZabbixFactory:
    """Creates Zabbix objects for test data generation."""

    def __init__(self, zapi: ZabbixAPI, tag_prefix: str) -> None:
        self._zapi = zapi
        self._tag_prefix = tag_prefix

    def ensure_group(self, name: str) -> str:
        """Get or create host group by name. Returns groupid."""
        existing: list[dict[str, str]] = self._zapi.hostgroup.get(
            filter={"name": name}, output=["groupid"]
        )
        if existing:
            return existing[0]["groupid"]
        result: dict[str, list[str]] = self._zapi.hostgroup.create({"name": name})
        return result["groupids"][0]

    def create_host(
        self,
        hostname: str,
        visible_name: str,
        group_ids: list[str],
        inventory: dict[str, str],
        macros: dict[str, str],
        tag_prefix: str,
    ) -> str:
        """Create a host and return its hostid."""
        tags = [{"tag": tag_prefix, "value": "true"}]
        macro_list = [{"macro": k, "value": v} for k, v in macros.items()]
        result: dict[str, Any] = self._zapi.host.create(
            host=hostname,
            name=visible_name,
            groups=[{"groupid": gid} for gid in group_ids],
            interfaces=[
                {
                    "type": 1,
                    "main": 1,
                    "useip": 1,
                    "ip": "127.0.0.1",
                    "dns": "",
                    "port": "10050",
                }
            ],
            inventory_mode=1,
            inventory=inventory,
            macros=macro_list,
            tags=tags,
        )
        hostid: str = result["hostids"][0]
        logger.info("Created host %r (id=%s)", hostname, hostid)
        return hostid
