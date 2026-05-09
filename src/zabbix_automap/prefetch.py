"""Item prefetch — populate ``EnrichedHost.extras`` with metric ``ItemRef`` pairs.

Sits between :class:`EnrichmentPipeline` and :class:`TopologyEngine` in the
pipeline. Each :class:`PrefetchSpec` describes one batched ``fetch_items``
call: a host filter, a per-host ``(in_key, out_key)`` resolver, the
``extras`` slot the resulting refs land in, and a label used in the
log line on transport failure.

Failures (network/auth) are non-fatal: they leave ``extras[<key>]`` unset
so the downstream ``metric_stamping`` rule simply skips that link silently.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from dataclasses import replace as dc_replace

from zabbix_utils.exceptions import APIRequestError, ProcessingError

from zabbix_automap.contracts import EnrichedHost, ItemRef
from zabbix_automap.contracts.enriched import ResolvedField
from zabbix_automap.sources import MonitoringSource
from zabbix_automap.sources.host_traffic_items import resolve_host_traffic_item_keys
from zabbix_automap.sources.router_lan_items import resolve_router_lan_item_keys
from zabbix_automap.sources.vpn_traffic_items import resolve_vpn_traffic_item_keys
from zabbix_automap.sources.wan_items import resolve_wan_item_keys

logger = logging.getLogger(__name__)

# Roles whose hosts receive LAN-interface item prefetch (vm, server, hypervisor).
# Routers are excluded: they are handled by the WAN + router-LAN specs instead.
_HOST_TRAFFIC_ROLES: frozenset[str] = frozenset({"vm", "server", "hypervisor"})


@dataclass(frozen=True)
class PrefetchSpec:
    """Declarative description of one item-prefetch pass.

    Attributes:
        extras_key: Slot in ``EnrichedHost.extras`` where the resulting
            ``(in_ref, out_ref)`` pair lands.
        log_label: Short name used in the ``logger.warning`` line if the
            batched ``fetch_items`` call fails (e.g. ``"WAN"``).
        select: Per-host predicate; only hosts returning ``True`` contribute
            to the batch and have their extras populated.
        key_resolver: Per-host function returning the ``(in_key, out_key)``
            pair this spec needs from each selected host.
    """

    extras_key: str
    log_label: str
    select: Callable[[EnrichedHost], bool]
    key_resolver: Callable[[EnrichedHost], tuple[str, str]]


def _is_router(host: EnrichedHost) -> bool:
    return host.role is not None and host.role.value == "router"


def _is_traffic_role(host: EnrichedHost) -> bool:
    return host.role is not None and host.role.value in _HOST_TRAFFIC_ROLES


def _has_vpn_localnet_tag(host: EnrichedHost) -> bool:
    return "automap.vpn_localnet" in host.raw.tags


DEFAULT_PREFETCH_SPECS: tuple[PrefetchSpec, ...] = (
    PrefetchSpec(
        extras_key="wan_items",
        log_label="WAN",
        select=_is_router,
        key_resolver=resolve_wan_item_keys,
    ),
    PrefetchSpec(
        extras_key="router_lan_items",
        log_label="router LAN",
        select=_is_router,
        key_resolver=resolve_router_lan_item_keys,
    ),
    PrefetchSpec(
        extras_key="host_traffic_items",
        log_label="host traffic",
        select=_is_traffic_role,
        key_resolver=resolve_host_traffic_item_keys,
    ),
    PrefetchSpec(
        extras_key="vpn_traffic_items",
        log_label="VPN traffic",
        select=_has_vpn_localnet_tag,
        key_resolver=resolve_vpn_traffic_item_keys,
    ),
)


def apply_spec(
    enriched: list[EnrichedHost],
    source: MonitoringSource,
    spec: PrefetchSpec,
) -> list[EnrichedHost]:
    """Apply one ``PrefetchSpec``, returning a new list with extras populated.

    Hosts that don't match ``spec.select`` are passed through unchanged.
    Hosts that match but whose items are missing from ``fetch_items``
    response (e.g. host has no matching key configured yet) are also
    passed through with extras unset.
    """
    per_host_keys: dict[str, tuple[str, str]] = {}
    all_keys: set[str] = set()
    for host in enriched:
        if not spec.select(host):
            continue
        in_key, out_key = spec.key_resolver(host)
        per_host_keys[host.raw.host_id] = (in_key, out_key)
        all_keys.update({in_key, out_key})
    if not per_host_keys:
        return enriched

    try:
        items_by_host = source.fetch_items(
            host_ids=list(per_host_keys.keys()),
            key_prefixes=sorted(all_keys),
        )
    except (APIRequestError, ProcessingError, OSError) as exc:
        logger.warning("%s item prefetch failed: %s", spec.log_label, exc)
        return enriched

    new_enriched: list[EnrichedHost] = []
    for host in enriched:
        keys = per_host_keys.get(host.raw.host_id)
        if keys is None:
            new_enriched.append(host)
            continue
        in_key, out_key = keys
        host_items = items_by_host.get(host.raw.host_id, [])
        in_item = next((i for i in host_items if i.key == in_key), None)
        out_item = next((i for i in host_items if i.key == out_key), None)
        if in_item is None or out_item is None:
            new_enriched.append(host)
            continue
        in_ref = ItemRef(
            item_id=in_item.item_id,
            technical_host=host.raw.technical_name,
            key=in_key,
        )
        out_ref = ItemRef(
            item_id=out_item.item_id,
            technical_host=host.raw.technical_name,
            key=out_key,
        )
        resolved: ResolvedField[object] = ResolvedField[object](
            value=(in_ref, out_ref),
            source="zabbix.fetch_items",
            confidence=1.0,
            detail=f"{spec.extras_key} prefetch for {host.raw.host_id}",
        )
        new_extras: dict[str, ResolvedField[object]] = dict(host.extras)
        new_extras[spec.extras_key] = resolved
        new_enriched.append(dc_replace(host, extras=new_extras))
    return new_enriched


def apply_specs(
    enriched: list[EnrichedHost],
    source: MonitoringSource,
    specs: Iterable[PrefetchSpec] = DEFAULT_PREFETCH_SPECS,
) -> list[EnrichedHost]:
    """Apply each spec in order, threading the enriched list through."""
    for spec in specs:
        enriched = apply_spec(enriched, source, spec)
    return enriched
