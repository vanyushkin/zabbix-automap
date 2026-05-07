from __future__ import annotations

from zabbix_automap.contracts import HostInterface
from zabbix_automap.enrichment.sources.subnet_rule import SubnetRuleConfig, SubnetRuleSource

from tests.fixtures.monitoring import build_facts


def test_matches_first_cidr() -> None:
    src = SubnetRuleSource(
        SubnetRuleConfig(
            rules={
                "10.10.0.0/16": "Russia",
                "10.20.0.0/16": "Germany",
            }
        )
    )
    host = build_facts(
        interfaces=[HostInterface(name="agent", ip="10.10.5.7", is_main=True)]
    )
    rf = src.resolve(host)
    assert rf is not None
    assert rf.value == "Russia"


def test_returns_none_when_no_main_interface() -> None:
    src = SubnetRuleSource(SubnetRuleConfig(rules={"10.10.0.0/16": "Russia"}))
    host = build_facts(
        interfaces=[HostInterface(name="agent", ip="10.10.5.7", is_main=False)]
    )
    assert src.resolve(host) is None


def test_returns_none_when_no_match() -> None:
    src = SubnetRuleSource(SubnetRuleConfig(rules={"10.10.0.0/16": "Russia"}))
    host = build_facts(
        interfaces=[HostInterface(name="agent", ip="192.168.0.1", is_main=True)]
    )
    assert src.resolve(host) is None


def test_returns_none_for_invalid_ip() -> None:
    src = SubnetRuleSource(SubnetRuleConfig(rules={"10.10.0.0/16": "Russia"}))
    host = build_facts(
        interfaces=[HostInterface(name="agent", ip="not-an-ip", is_main=True)]
    )
    assert src.resolve(host) is None
