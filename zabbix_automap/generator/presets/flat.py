from zabbix_automap.generator.presets.base import Preset


class FlatPreset(Preset):
    def generate(self, host_count: int, tag_prefix: str) -> list[str]:
        group_id = self._factory.ensure_group("Servers")
        hostids: list[str] = []
        for i in range(host_count):
            meta = self._gen.generate(i, "Default", "Default", "FLAT", False)
            hid = self._factory.create_host(
                hostname=str(meta["hostname"]),
                visible_name=str(meta["visible_name"]),
                group_ids=[group_id],
                inventory={k: str(v) for k, v in meta["inventory"].items()},
                macros={},
                tag_prefix=tag_prefix,
            )
            hostids.append(hid)
        return hostids
