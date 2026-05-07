from __future__ import annotations

from typing import Any

from zabbix_utils import ZabbixAPI

from zabbix_automap.config.schema import ConnectivityConfig, ZabbixConfig
from zabbix_automap.models import RawHost


def _resolve_item_id(zapi: ZabbixAPI, host_id: str, item_key_template: str) -> str:
    # Match by key prefix up to first '{' (macro placeholder).
    # startSearch=True does prefix matching; searchWildcardsEnabled doesn't
    # work reliably when the prefix contains '[' or '.'.
    prefix = item_key_template.split("{")[0]
    items: list[dict[str, str]] = zapi.item.get(
        hostids=[host_id],
        search={"key_": prefix},
        startSearch=True,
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
