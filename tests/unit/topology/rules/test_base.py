from __future__ import annotations

import pytest
from pydantic import BaseModel

from zabbix_automap.contracts import EnrichedHost
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules import RULES
from zabbix_automap.topology.rules.base import TopologyRule, coerce_params


def test_protocol_runtime_checkable_with_stub() -> None:
    """A duck-typed class with the required attributes/methods satisfies the Protocol."""

    class StubRule:
        name: str = "stub"
        priority: int = 100
        description: str = "Test rule"

        def applies_to(self, hosts: list[EnrichedHost]) -> bool:
            return len(hosts) > 0

        def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
            pass

    assert isinstance(StubRule(), TopologyRule)


def test_protocol_rejects_missing_method() -> None:
    """A class missing execute() does NOT satisfy the protocol."""

    class IncompleteRule:
        name: str = "incomplete"
        priority: int = 0
        description: str = ""

        def applies_to(self, _hosts: list[EnrichedHost]) -> bool:
            return True

        # missing execute()

    assert not isinstance(IncompleteRule(), TopologyRule)


def test_registry_is_a_dict() -> None:
    """Built-in rules register in Tasks 4.4-4.11; the registry is a dict
    keyed by rule name. The exact contents grow as rules ship."""
    assert isinstance(RULES, dict)
    for rule_name, spec in RULES.items():
        assert isinstance(rule_name, str)
        assert isinstance(spec.rule_cls(), TopologyRule)


def test_registry_accepts_rule_class_registration() -> None:
    """Verify registry shape: dict[str, RuleSpec]."""
    from zabbix_automap.topology.rules import RuleSpec

    class StubRule:
        name: str = "test.stub"
        priority: int = 50
        description: str = "Test only"

        def applies_to(self, _hosts: list[EnrichedHost]) -> bool:
            return True

        def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
            pass

    class StubParams(BaseModel):
        pass

    # Snapshot original state, register, verify, restore
    original = RULES.copy()
    try:
        RULES["test.stub"] = RuleSpec(rule_cls=StubRule, params_cls=StubParams)
        assert "test.stub" in RULES
        assert isinstance(RULES["test.stub"].rule_cls(), TopologyRule)
    finally:
        RULES.clear()
        RULES.update(original)


def test_coerce_params_returns_typed_instance() -> None:
    """coerce_params passes through a value matching the expected pydantic type."""

    class MyParams(BaseModel):
        x: int = 0

    p = MyParams(x=5)
    result = coerce_params(p, MyParams, "test")
    assert result.x == 5
    # Type narrowing: result is MyParams, not BaseModel
    assert isinstance(result, MyParams)


def test_coerce_params_raises_on_wrong_type() -> None:
    """coerce_params raises TypeError when params is the wrong subclass."""

    class A(BaseModel):
        pass

    class B(BaseModel):
        pass

    with pytest.raises(TypeError, match="my_rule expected A"):
        coerce_params(B(), A, "my_rule")
