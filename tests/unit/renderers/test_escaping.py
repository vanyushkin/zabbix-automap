from __future__ import annotations

import pytest

from zabbix_automap.renderers.escaping import escape_for_macro, format_last_macro


class TestEscapeForMacro:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("simple-host", "simple-host"),
            ("host.with.dots", "host.with.dots"),
            ("host-with-dashes", "host-with-dashes"),
            ('host"with"quotes', r"host\"with\"quotes"),
            ("host/with/slashes", r"host\/with\/slashes"),
            ("host with spaces", r'"host with spaces"'),
            ("host\twith\ttabs", '"host\twith\ttabs"'),
            ('"with quotes and spaces"', r'"\"with quotes and spaces\""'),
        ],
    )
    def test_escapes_correctly(self, raw: str, expected: str) -> None:
        assert escape_for_macro(raw) == expected


class TestFormatLastMacro:
    def test_simple(self) -> None:
        assert format_last_macro("h", "k") == "{?last(/h/k)}"

    def test_escapes_host_with_special_chars(self) -> None:
        assert (
            format_last_macro("h with spaces", "k") == '{?last(/"h with spaces"/k)}'
        )

    def test_realistic_zabbix_key(self) -> None:
        assert (
            format_last_macro("router-mos-00", "net.if.in[eth0]")
            == "{?last(/router-mos-00/net.if.in[eth0])}"
        )
