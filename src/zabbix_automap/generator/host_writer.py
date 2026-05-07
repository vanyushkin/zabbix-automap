"""MonitoringHostWriter Protocol — writer-side adapter for the generator.

Mirrors MonitoringSource but for writes: factories produce hosts via this
Protocol without depending on a specific monitoring backend.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class MonitoringHostWriter(Protocol):
    """Adapter for creating hosts in the monitoring system."""

    def ensure_group(self, name: str) -> str:
        """Get or create a host group; return its id."""
        ...

    def create_host(
        self,
        *,
        hostname: str,
        visible_name: str,
        group_ids: list[str],
        inventory: dict[str, str],
        macros: dict[str, str],
        tag_prefix: str,
        ip: str,
        template_ids: list[str],
        tags: dict[str, list[str]] | None = None,
    ) -> str:
        """Create a host. Return its monitoring-system id.

        ``tags`` is a mapping of tag-name to list of values; multiple values
        per tag are emitted as separate Zabbix tag rows. ``tag_prefix`` is
        always emitted in addition (kept for cleanup-bookkeeping parity).
        """
        ...
