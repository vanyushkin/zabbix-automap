from __future__ import annotations

from zabbix_automap.generator.presets.base import Preset

_TOPOLOGY = [
    ("Russia", "Moscow", ["VLAN100", "VLAN200", "VLAN300"]),
    ("Russia", "SPb", ["VLAN100", "VLAN200", "VLAN300"]),
    ("Germany", "Frankfurt", ["VLAN100", "VLAN200", "VLAN300"]),
    ("Germany", "Berlin", ["VLAN100", "VLAN200", "VLAN300"]),
]

_PEERS = {
    "Moscow": "Frankfurt",
    "Frankfurt": "Moscow",
    "SPb": "Berlin",
    "Berlin": "SPb",
}


class DatacenterPreset(Preset):
    def generate(self, host_count: int, tag_prefix: str) -> list[str]:
        hosts_per_vlan = max(1, host_count // (len(_TOPOLOGY) * 3))
        router_group_id = self._factory.ensure_group("Routers")
        server_group_id = self._factory.ensure_group("Servers")
        hostids: list[str] = []
        router_hostnames: dict[str, str] = {}

        # First pass: determine router hostnames so peers can reference each other
        for location, city, _ in _TOPOLOGY:
            meta = self._gen.generate(0, location, city, "MGMT", True)
            router_hostnames[city] = str(meta["hostname"])

        host_idx = 0
        for location, city, vlans in _TOPOLOGY:
            meta = self._gen.generate(0, location, city, "MGMT", True)
            peer_hostname = router_hostnames.get(_PEERS.get(city, ""), "")
            macros = {"{$AUTOMAP_PEER}": peer_hostname} if peer_hostname else {}
            hid = self._factory.create_host(
                hostname=str(meta["hostname"]),
                visible_name=str(meta["visible_name"]),
                group_ids=[router_group_id],
                inventory={k: str(v) for k, v in meta["inventory"].items()},
                macros=macros,
                tag_prefix=tag_prefix,
            )
            hostids.append(hid)

            for vlan in vlans:
                for _ in range(hosts_per_vlan):
                    hmeta = self._gen.generate(host_idx, location, city, vlan, False)
                    hid = self._factory.create_host(
                        hostname=str(hmeta["hostname"]),
                        visible_name=str(hmeta["visible_name"]),
                        group_ids=[server_group_id],
                        inventory={k: str(v) for k, v in hmeta["inventory"].items()},
                        macros={},
                        tag_prefix=tag_prefix,
                    )
                    hostids.append(hid)
                    host_idx += 1

        return hostids
