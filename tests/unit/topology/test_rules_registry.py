"""RuleSpec registry — every entry produces a rule class and a params class."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from zabbix_automap.topology.rules import RULES, RuleSpec
from zabbix_automap.topology.rules.base import TopologyRule


class TestRuleSpec:
    def test_rulespec_is_frozen_dataclass(self) -> None:
        from dataclasses import FrozenInstanceError, fields, is_dataclass

        spec = RULES["initial_placement"]
        assert is_dataclass(spec)
        with pytest.raises(FrozenInstanceError):
            type(spec).__setattr__(spec, "rule_cls", object)
        names = {f.name for f in fields(spec)}
        assert names == {"rule_cls", "params_cls"}

    def test_every_rule_resolves_to_rule_and_params(self) -> None:
        assert set(RULES.keys()) == {
            "initial_placement",
            "dedicated_servers",
            "hypervisor.subnet_subblocks",
            "router.inner_placement",
            "internet.clouds",
            "internet.peer_links",
            "router.outer_connectivity",
            "localnet.placement",
            "router.subnet_references",
            "vpn_localnet_links",
            "metric_stamping",
            "host_metric_stamping",
        }
        for name, spec in RULES.items():
            assert isinstance(spec, RuleSpec), name
            assert isinstance(spec.rule_cls, type), name
            instance = spec.rule_cls()
            assert isinstance(instance, TopologyRule), name
            assert issubclass(spec.params_cls, BaseModel), name
            spec.params_cls.model_validate({})  # default-constructible

    def test_unknown_key_returns_none(self) -> None:
        assert RULES.get("not.a.rule") is None
