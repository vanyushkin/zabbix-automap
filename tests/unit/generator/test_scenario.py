from __future__ import annotations

import pytest

from zabbix_automap.generator.metrics.scenario import ScenarioEngine


def test_snmp_interfaces_defined() -> None:
    from zabbix_automap.generator.metrics.schema import INTERFACES
    assert INTERFACES.get("snmp") == ["ether1", "ether2"]


class TestScenarioEngineBoundary:
    def test_seed0_all_hosts_healthy(self) -> None:
        engine = ScenarioEngine(seed=0)
        for hostname in ["router-mos-00", "vm-fra-00-01", "srv-spb-02", "hyp-mos-00"]:
            assert engine.scenario_for(hostname).type == "healthy"

    def test_seed100_no_hosts_healthy(self) -> None:
        engine = ScenarioEngine(seed=100)
        types = {engine.scenario_for(f"host-{i:03d}").type for i in range(20)}
        assert "healthy" not in types

    def test_invalid_seed_raises(self) -> None:
        with pytest.raises(ValueError, match="0–100"):
            ScenarioEngine(seed=101)
        with pytest.raises(ValueError, match="0–100"):
            ScenarioEngine(seed=-1)


class TestScenarioEngineReproducibility:
    def test_same_seed_same_result(self) -> None:
        hostname = "vm-mos-00-01"
        assert ScenarioEngine(seed=42).scenario_for(hostname) == ScenarioEngine(
            seed=42
        ).scenario_for(hostname)

    def test_different_hostnames_vary_at_mid_seed(self) -> None:
        engine = ScenarioEngine(seed=50)
        types = {engine.scenario_for(f"vm-{i:03d}").type for i in range(30)}
        assert len(types) > 1

    def test_affected_index_is_deterministic(self) -> None:
        hostname = "vm-mos-00-01"
        s1 = ScenarioEngine(seed=80).scenario_for(hostname)
        s2 = ScenarioEngine(seed=80).scenario_for(hostname)
        assert s1.affected_index == s2.affected_index
