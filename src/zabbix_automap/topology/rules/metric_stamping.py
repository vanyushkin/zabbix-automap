"""metric_stamping — fill in_metric/out_metric on router-to-internet:wan links.

Pure consumer of ``EnrichedHost.extras['wan_items']`` populated by
``Pipeline._prefetch_wan_items``. Stamps the matching link without making
any network calls.
"""

from __future__ import annotations

from pydantic import BaseModel

from zabbix_automap.contracts import EnrichedHost, ItemRef
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class MetricStampingParams(BaseModel):
    """YAML-configurable knobs."""

    extras_key: str = "wan_items"


def _wan_items_pair(host: EnrichedHost, extras_key: str) -> tuple[ItemRef, ItemRef] | None:
    field = host.extras.get(extras_key)
    if field is None:
        return None
    value = field.value
    if not isinstance(value, tuple) or len(value) < 2:
        return None
    in_ref, out_ref = value[0], value[1]
    if not isinstance(in_ref, ItemRef) or not isinstance(out_ref, ItemRef):
        return None
    return in_ref, out_ref


class MetricStampingRule:
    """Stamp ItemRef pairs from extras['wan_items'] onto router→:wan links."""

    name: str = "metric_stamping"
    priority: int = 250
    description: str = (
        "Stamp ItemRef pairs from EnrichedHost.extras['wan_items'] onto each "
        "router→internet:<city>:wan link"
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        cfg = MetricStampingParams()
        return any(cfg.extras_key in h.extras for h in hosts)

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        cfg = coerce_params(params, MetricStampingParams, self.name)

        for h in ctx.hosts:
            if h.role is None or h.role.value != "router":
                continue
            if h.city is None:
                continue
            pair = _wan_items_pair(h, cfg.extras_key)
            if pair is None:
                continue
            in_ref, out_ref = pair
            host_node_id = f"host:{h.raw.host_id}"
            wan_id = f"internet:{h.city.value}:wan"
            link = ctx.find_link(host_node_id, wan_id)
            if link is None:
                continue
            link.in_metric = in_ref
            link.out_metric = out_ref
            if self.name not in link.applied_rules:
                link.applied_rules.append(self.name)
