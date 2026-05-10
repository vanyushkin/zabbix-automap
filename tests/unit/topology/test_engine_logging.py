"""TopologyEngine logs each successful rule application at INFO for operator tracing."""

from __future__ import annotations

import logging

import pytest
from pydantic import BaseModel

from zabbix_automap.contracts import EnrichedHost
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.engine import RuleEntry, TopologyEngine


class _NoParams(BaseModel):
    pass


class _AlwaysAppliesRule:
    """Test fixture rule: always applies, always succeeds. Used to drive the engine.

    Implements the TopologyRule Protocol — name/priority/description/applies_to/execute.
    """

    name = "_test_always_applies"
    priority = 1
    description = "always applies and succeeds"

    def applies_to(self, _hosts: list[EnrichedHost]) -> bool:
        return True

    def execute(self, _ctx: TopologyContext, _params: BaseModel) -> None:
        return None


def test_engine_logs_each_applied_rule_at_info(caplog: pytest.LogCaptureFixture) -> None:
    engine = TopologyEngine(rules=[RuleEntry(rule=_AlwaysAppliesRule(), params=_NoParams())])

    with caplog.at_level(logging.INFO, logger="zabbix_automap.topology.engine"):
        engine.build(hosts=[])

    # Expect at least one INFO line referencing the rule name.
    info_records = [r for r in caplog.records if r.levelno == logging.INFO]
    assert any("_test_always_applies" in r.getMessage() for r in info_records), (
        f"Expected an INFO log line mentioning '_test_always_applies'; "
        f"got: {[r.getMessage() for r in info_records]}"
    )
