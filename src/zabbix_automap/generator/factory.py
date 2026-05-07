"""ZabbixFactory — DEPRECATED. Use generator.zabbix_host_writer.ZabbixHostWriter
for new code. This file is kept until Phase 9 cleanup removes generator/topology/.
"""

from __future__ import annotations

import logging
from typing import Any

from zabbix_utils import ZabbixAPI

logger = logging.getLogger(__name__)


class ZabbixFactory:
    """Creates Zabbix objects for test data generation."""

    def __init__(self, zapi: ZabbixAPI) -> None:
        self._zapi = zapi

    @property
    def zapi(self) -> ZabbixAPI:
        return self._zapi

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
        ip: str = "127.0.0.1",
        template_ids: list[str] | None = None,
    ) -> str:
        """Create a host and return its hostid."""
        tags = [{"tag": tag_prefix, "value": "true"}]
        macro_list = [{"macro": k, "value": v} for k, v in macros.items()]
        kwargs: dict[str, Any] = {
            "host": hostname,
            "name": visible_name,
            "groups": [{"groupid": gid} for gid in group_ids],
            "interfaces": [
                {
                    "type": 1,
                    "main": 1,
                    "useip": 1,
                    "ip": ip,
                    "dns": "",
                    "port": "10050",
                }
            ],
            "inventory_mode": 1,
            "inventory": inventory,
            "macros": macro_list,
            "tags": tags,
        }
        if template_ids:
            kwargs["templates"] = [{"templateid": tid} for tid in template_ids]
        result: dict[str, Any] = self._zapi.host.create(**kwargs)
        hostid: str = result["hostids"][0]
        logger.info("Created host %r (id=%s)", hostname, hostid)
        return hostid
