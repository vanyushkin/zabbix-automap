"""Pure-API non-destructive cleanup for integration test state.

Mirrors what ``scripts/stack reset --tests`` accomplishes via Docker
volumes but without tearing down the stack. Suitable for auto-mode
agents that lack permission for destructive operations on shared
infrastructure.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from zabbix_utils import ZabbixAPI
from zabbix_utils.exceptions import APIRequestError, ProcessingError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CleanReport:
    hosts_removed: int
    hosts_skipped: int
    maps_removed: int
    images_removed: int
    errors: list[str]


def clean_test_data(
    zapi: ZabbixAPI,
    *,
    tag_prefix: str = "test-",
    map_marker: str = "[automap-managed-test]",
    image_name_prefix: str = "Automap_",
) -> CleanReport:
    """Delete test-tagged hosts, marked maps, and orphan automap images.

    No Docker actions, no volume teardown — safe to run at any time.
    """
    errors: list[str] = []

    hosts_removed, hosts_skipped, host_errs = _delete_tagged_hosts(zapi, tag_prefix)
    errors.extend(host_errs)

    maps_removed = _delete_marked_maps(zapi, map_marker, errors)
    images_removed = _delete_orphan_images(zapi, image_name_prefix, errors)

    return CleanReport(
        hosts_removed=hosts_removed,
        hosts_skipped=hosts_skipped,
        maps_removed=maps_removed,
        images_removed=images_removed,
        errors=errors,
    )


def _delete_tagged_hosts(zapi: ZabbixAPI, tag_prefix: str) -> tuple[int, int, list[str]]:
    hosts = zapi.host.get(selectTags=["tag", "value"], output=["hostid", "host"])
    ids = [
        str(h["hostid"])
        for h in hosts
        if any(str(t.get("value", "")).startswith(tag_prefix) for t in h.get("tags", []))
    ]
    if not ids:
        return 0, 0, []
    try:
        for hostid in ids:
            zapi.host.delete(hostid)
        return len(ids), 0, []
    except (APIRequestError, ProcessingError) as exc:
        return 0, len(ids), [f"host.delete failed: {exc}"]


def _delete_marked_maps(zapi: ZabbixAPI, marker: str, errors: list[str]) -> int:
    maps = zapi.map.get(output=["sysmapid", "name", "description"])
    ids = [str(m["sysmapid"]) for m in maps if marker in str(m.get("description", ""))]
    if not ids:
        return 0
    try:
        for mid in ids:
            zapi.map.delete(mid)
        return len(ids)
    except (APIRequestError, ProcessingError) as exc:
        errors.append(f"map.delete failed: {exc}")
        return 0


def _delete_orphan_images(zapi: ZabbixAPI, prefix: str, errors: list[str]) -> int:
    images = zapi.image.get(output=["imageid", "name"])
    ids = [str(im["imageid"]) for im in images if str(im.get("name", "")).startswith(prefix)]
    if not ids:
        return 0
    try:
        for imid in ids:
            zapi.image.delete(imid)
        return len(ids)
    except (APIRequestError, ProcessingError) as exc:
        errors.append(f"image.delete failed: {exc}")
        return 0
