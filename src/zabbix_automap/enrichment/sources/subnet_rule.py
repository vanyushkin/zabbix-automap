"""SubnetRule metadata source — maps interface IP to a value via CIDR ranges."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field

from zabbix_automap.contracts import RawHostFacts, ResolvedField


@dataclass(frozen=True)
class SubnetRuleConfig:
    """Schema for the subnet-rule source: a CIDR -> field-value map plus confidence."""

    rules: dict[str, str] = field(default_factory=dict)
    default_confidence: float = 0.5


class SubnetRuleSource:
    """Resolve a field by matching the host's main interface IP against configured CIDRs."""

    type_name: str = "subnet_rule"

    def __init__(self, config: SubnetRuleConfig) -> None:
        self._config = config
        self.default_confidence = config.default_confidence
        self._compiled: list[tuple[ipaddress.IPv4Network, str]] = [
            (ipaddress.IPv4Network(cidr), value) for cidr, value in config.rules.items()
        ]

    def resolve(self, host: RawHostFacts) -> ResolvedField[object] | None:
        """Return the value of the first CIDR that contains the host's main IP, else None."""
        main_iface = next((i for i in host.interfaces if i.is_main), None)
        if main_iface is None or not main_iface.ip:
            return None
        try:
            ip = ipaddress.IPv4Address(main_iface.ip)
        except ValueError:
            return None
        for network, value in self._compiled:
            if ip in network:
                return ResolvedField(
                    value=value,
                    source=f"subnet_rule.{network}",
                    confidence=self.default_confidence,
                )
        return None
