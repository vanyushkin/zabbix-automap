"""TagNamespace metadata source — reads multi-valued tags."""

from __future__ import annotations

from dataclasses import dataclass

from zabbix_automap.contracts import RawHostFacts, ResolvedField


@dataclass(frozen=True)
class TagNamespaceConfig:
    """Schema for the tag-namespace source: the target tag name plus confidence."""

    tag: str
    default_confidence: float = 0.9


class TagNamespaceSource:
    """Resolve a multi-valued field from all values of a given host tag."""

    type_name: str = "tag_namespace"

    def __init__(self, config: TagNamespaceConfig) -> None:
        self._config = config
        self.default_confidence = config.default_confidence

    def resolve(self, host: RawHostFacts) -> ResolvedField[object] | None:
        """Return the host's values for the configured tag as a frozenset, else None."""
        values = host.tags.get(self._config.tag)
        if not values:
            return None
        return ResolvedField(
            value=frozenset(values),
            source=f"tag.{self._config.tag}",
            confidence=self.default_confidence,
        )
