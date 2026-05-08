from __future__ import annotations

import pytest

from zabbix_automap.generator.factories._vpn_ip_alloc import vpn_ip


def test_vpn_ip_first_host_in_segment_starts_at_offset_50() -> None:
    assert vpn_ip("10.0.0.0/24", host_index=0) == "10.0.0.50"


def test_vpn_ip_increments_by_host_index() -> None:
    assert vpn_ip("10.0.0.0/24", host_index=0) == "10.0.0.50"
    assert vpn_ip("10.0.0.0/24", host_index=1) == "10.0.0.51"
    assert vpn_ip("10.0.0.0/24", host_index=4) == "10.0.0.54"


def test_vpn_ip_supports_other_segments() -> None:
    assert vpn_ip("172.16.5.0/24", host_index=0) == "172.16.5.50"


def test_vpn_ip_raises_when_index_overflows_segment() -> None:
    # /28 is 16 addresses (14 usable). Offset 50 + 0 already overflows.
    with pytest.raises(ValueError, match="overflow"):
        vpn_ip("10.0.0.0/28", host_index=0)
