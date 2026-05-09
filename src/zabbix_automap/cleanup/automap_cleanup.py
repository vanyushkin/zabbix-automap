"""automap_cleanup — safe removal of generated maps and hosts.

Uses MapRenderer.cleanup(marker) for maps (Task 2.7's safety guarantees).
Hosts are removed via the underlying ZabbixAPI client, filtered by
tag-prefix to avoid touching user data.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from zabbix_utils import ZabbixAPI
from zabbix_utils.exceptions import APIRequestError, ProcessingError

from zabbix_automap.contracts import CleanupReport
from zabbix_automap.renderers.base import MapRenderer

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AutomapCleanupReport:
    """Aggregates cleanup outcome across maps and hosts."""

    map_report: CleanupReport
    hosts_removed: int
    hosts_skipped: int
    errors: list[str]


def cleanup_maps(renderer: MapRenderer, marker: str) -> CleanupReport:
    """Delete all maps with the given automap_marker. Delegates to renderer."""
    return renderer.cleanup(marker)


def cleanup_hosts_by_tag(
    zapi: ZabbixAPI,
    tag_key: str,
    tag_value_prefix: str,
) -> tuple[int, int, list[str]]:
    """Delete hosts whose tag[tag_key] startswith tag_value_prefix.

    Returns (removed_count, skipped_count, errors).
    """
    hosts = zapi.host.get(
        selectTags=["tag", "value"],
        output=["hostid", "host"],
    )

    candidate_ids: list[str] = []
    for h in hosts:
        for tag in h.get("tags", []):
            if tag.get("tag") == tag_key and str(tag.get("value", "")).startswith(tag_value_prefix):
                candidate_ids.append(str(h["hostid"]))
                break

    if not candidate_ids:
        return 0, 0, []

    try:
        zapi.host.delete(*candidate_ids)
        return len(candidate_ids), 0, []
    except (APIRequestError, ProcessingError) as exc:
        return 0, len(candidate_ids), [str(exc)]


def remove_orphan_assets(zapi: ZabbixAPI) -> int:
    """Delete Automap_* images not referenced by any current map.

    Returns the count of images deleted. Idempotent on empty / all-used
    state. Use case: ``generate --cleanup --remove-assets`` clears
    uploaded role/waypoint icon variants after the host & map cleanup.
    """
    images = zapi.image.get(output=["imageid", "name"])
    automap_images = [img for img in images if str(img.get("name", "")).startswith("Automap_")]
    if not automap_images:
        return 0

    maps = zapi.map.get(
        selectSelements=["iconid_off", "iconid_on", "iconid_disabled", "iconid_maintenance"]
    )
    used_ids: set[str] = set()
    for m in maps:
        for sel in m.get("selements", []):
            for key in ("iconid_off", "iconid_on", "iconid_disabled", "iconid_maintenance"):
                iid = sel.get(key)
                if iid:
                    used_ids.add(str(iid))

    orphans = [str(img["imageid"]) for img in automap_images if str(img["imageid"]) not in used_ids]
    if not orphans:
        return 0

    try:
        zapi.image.delete(*orphans)
        return len(orphans)
    except (APIRequestError, ProcessingError) as exc:
        # Fail-soft: 0 deletions, no exception propagated.
        # The CLI surface ('generate --remove-assets') logs the error to stderr.
        logger.warning("remove_orphan_assets: delete failed: %s", exc)
        return 0


def run_cleanup(
    zapi: ZabbixAPI,
    renderer: MapRenderer,
    *,
    map_marker: str,
    host_tag_key: str,
    host_tag_value_prefix: str,
) -> AutomapCleanupReport:
    """Run both map and host cleanup with safe markers.

    Map deletion uses the renderer's marker-based cleanup (audit #12 safety).
    Host deletion uses tag-key + tag-value-prefix filter — only hosts whose
    tag matches both criteria are removed.
    """
    map_report = cleanup_maps(renderer, map_marker)
    hosts_removed, hosts_skipped, host_errors = cleanup_hosts_by_tag(
        zapi, host_tag_key, host_tag_value_prefix
    )

    all_errors = [*map_report.errors, *host_errors]
    return AutomapCleanupReport(
        map_report=map_report,
        hosts_removed=hosts_removed,
        hosts_skipped=hosts_skipped,
        errors=all_errors,
    )
