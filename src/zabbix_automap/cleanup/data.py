"""Pure-API non-destructive cleanup for integration test state.

Mirrors what ``scripts/stack reset --tests`` accomplishes via Docker
volumes but without tearing down the stack. Suitable for auto-mode
agents that lack permission for destructive operations on shared
infrastructure.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from zabbix_utils import ZabbixAPI
from zabbix_utils.exceptions import APIRequestError, ProcessingError


@dataclass(frozen=True)
class CleanReport:
    """Tally of objects removed by ``clean_test_data`` plus any per-call errors."""

    hosts_removed: int
    hosts_skipped: int
    maps_removed: int
    images_removed: int
    errors: list[str]


def clean_test_data(
    zapi: ZabbixAPI,
    *,
    tag_prefix: str = "test-",
    map_marker: str | Iterable[str] = "[automap-managed-test]",
    image_name_prefix: str = "Automap_",
    map_name_prefix: str | None = None,
) -> CleanReport:
    """Delete test-tagged hosts, marked maps, and orphan automap images.

    ``map_marker`` accepts either a single marker string or an iterable of
    marker strings — useful when a calibration sweep cycles through
    fixtures that each set their own ``automap_description_marker``: a
    cleanup scoped to one marker leaves the others' maps in place, which
    in turn blocks ``image.delete`` because their selements still
    reference the shared ``Automap_*`` images.

    ``map_name_prefix`` is an opt-in fallback that ALSO deletes maps
    whose ``name`` starts with the given prefix, regardless of marker.
    Use only to recover from orphaned maps left behind by aborted runs
    where the description marker was never written; pass ``None`` (the
    default) to keep cleanup strictly marker-scoped.

    No Docker actions, no volume teardown — safe to run at any time.
    """
    errors: list[str] = []

    hosts_removed, hosts_skipped, host_errs = _delete_tagged_hosts(zapi, tag_prefix)
    errors.extend(host_errs)

    markers: tuple[str, ...] = (map_marker,) if isinstance(map_marker, str) else tuple(map_marker)
    maps_removed = _delete_marked_maps(zapi, markers, map_name_prefix, errors)
    images_removed = _delete_orphan_images(zapi, image_name_prefix, errors)

    return CleanReport(
        hosts_removed=hosts_removed,
        hosts_skipped=hosts_skipped,
        maps_removed=maps_removed,
        images_removed=images_removed,
        errors=errors,
    )


def _delete_tagged_hosts(zapi: ZabbixAPI, tag_prefix: str) -> tuple[int, int, list[str]]:
    """Delete hosts whose any tag name starts with tag_prefix; report tally."""
    hosts = zapi.host.get(selectTags=["tag", "value"], output=["hostid", "host"])
    ids = [
        str(h["hostid"])
        for h in hosts
        if any(str(t.get("tag", "")).startswith(tag_prefix) for t in h.get("tags", []))
    ]
    if not ids:
        return 0, 0, []
    try:
        zapi.host.delete(*ids)
        return len(ids), 0, []
    except (APIRequestError, ProcessingError) as exc:
        return 0, len(ids), [f"host.delete failed: {exc}"]


def _delete_marked_maps(
    zapi: ZabbixAPI,
    markers: tuple[str, ...],
    name_prefix: str | None,
    errors: list[str],
) -> int:
    """Delete maps matching any marker (in description) or the optional
    name prefix; report tally."""
    maps = zapi.map.get(output=["sysmapid", "name", "description"])

    def _match(m: dict[str, object]) -> bool:
        if any(mk in str(m.get("description", "")) for mk in markers):
            return True
        return name_prefix is not None and str(m.get("name", "")).startswith(name_prefix)

    ids = [str(m["sysmapid"]) for m in maps if _match(m)]
    if not ids:
        return 0
    try:
        zapi.map.delete(*ids)
        return len(ids)
    except (APIRequestError, ProcessingError) as exc:
        errors.append(f"map.delete failed: {exc}")
        return 0


def _delete_orphan_images(zapi: ZabbixAPI, prefix: str, errors: list[str]) -> int:
    """Delete images whose name starts with prefix; report tally."""
    images = zapi.image.get(output=["imageid", "name"])
    ids = [str(im["imageid"]) for im in images if str(im.get("name", "")).startswith(prefix)]
    if not ids:
        return 0
    try:
        zapi.image.delete(*ids)
        return len(ids)
    except (APIRequestError, ProcessingError) as exc:
        errors.append(f"image.delete failed: {exc}")
        return 0
