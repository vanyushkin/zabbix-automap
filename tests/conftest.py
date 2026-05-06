# tests/conftest.py
from zabbix_automap.models import RawHost


def make_host(
    host_id: str = "1",
    hostname: str = "host-01",
    inventory: dict[str, str] | None = None,
    groups: list[str] | None = None,
    macros: dict[str, str] | None = None,
    is_gateway: bool = False,
    link_in_item_id: str = "",
    link_out_item_id: str = "",
) -> RawHost:
    return RawHost(
        host_id=host_id,
        hostname=hostname,
        display_name=hostname,
        inventory=inventory or {},
        groups=groups or [],
        macros=macros or {},
        is_gateway=is_gateway,
        ip="",
        link_in_item_id=link_in_item_id,
        link_out_item_id=link_out_item_id,
    )
