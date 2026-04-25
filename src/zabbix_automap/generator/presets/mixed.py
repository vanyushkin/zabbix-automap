from zabbix_automap.generator.presets.base import Preset
from zabbix_automap.generator.presets.datacenter import DatacenterPreset
from zabbix_automap.generator.presets.flat import FlatPreset


class MixedPreset(Preset):
    def generate(self, host_count: int, tag_prefix: str) -> list[str]:
        half = host_count // 2
        dc = DatacenterPreset(self._factory, self._gen)
        flat = FlatPreset(self._factory, self._gen)
        return dc.generate(half, tag_prefix) + flat.generate(host_count - half, tag_prefix)
