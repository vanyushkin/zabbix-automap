"""Tests for _label_overlap_split: host vs link label split."""

from __future__ import annotations

from zabbix_automap.contracts import Geometry
from zabbix_automap.contracts.scoring import LabelBox
from zabbix_automap.layout.scoring import _label_overlap_split


def test_label_overlap_splits_host_vs_link_kinds() -> None:
    """_label_overlap_split returns (host_overlap_px, link_overlap_px) keyed by LabelBox.kind."""
    # Two host labels overlapping
    host_a = LabelBox(rect=Geometry(0, 0, 100, 50), kind="host_label", owner_id="h1")
    host_b = LabelBox(rect=Geometry(50, 0, 100, 50), kind="host_label", owner_id="h2")
    # Two link labels overlapping
    link_a = LabelBox(rect=Geometry(0, 200, 100, 30), kind="link_label", owner_id="w1")
    link_b = LabelBox(rect=Geometry(40, 200, 100, 30), kind="link_label", owner_id="w2")
    polys: tuple[tuple[tuple[int, int], ...], ...] = ()

    host_ov, link_ov = _label_overlap_split((host_a, host_b, link_a, link_b), polys)
    assert host_ov == 50 * 50  # 2500
    assert link_ov == 60 * 30  # 1800


def test_label_overlap_split_excludes_container_labels() -> None:
    """container_label is excluded from both totals."""
    container = LabelBox(rect=Geometry(0, 0, 100, 30), kind="container_label", owner_id="c1")
    host = LabelBox(rect=Geometry(50, 10, 100, 30), kind="host_label", owner_id="h1")
    polys: tuple[tuple[tuple[int, int], ...], ...] = ()
    host_ov, link_ov = _label_overlap_split((container, host), polys)
    # Container is skipped; only host has nothing to collide with → both 0
    assert host_ov == 0
    assert link_ov == 0


def test_label_overlap_split_mixed_pair_charged_to_host() -> None:
    """When a host label and link label overlap, charge to host (more conservative)."""
    host = LabelBox(rect=Geometry(0, 0, 100, 50), kind="host_label", owner_id="h1")
    link = LabelBox(rect=Geometry(50, 0, 100, 50), kind="link_label", owner_id="w1")
    polys: tuple[tuple[tuple[int, int], ...], ...] = ()
    host_ov, link_ov = _label_overlap_split((host, link), polys)
    assert host_ov == 50 * 50  # 2500 charged to host
    assert link_ov == 0


def test_label_overlap_split_polyline_through_host_label() -> None:
    """A polyline crossing a host_label rect adds to host_ov, not link_ov."""
    label = LabelBox(rect=Geometry(50, 50, 20, 20), kind="host_label", owner_id="h1")
    polys: tuple[tuple[tuple[int, int], ...], ...] = (((0, 60), (200, 60)),)
    host_ov, link_ov = _label_overlap_split((label,), polys)
    assert host_ov > 0
    assert link_ov == 0


def test_label_overlap_split_polyline_through_link_label() -> None:
    """A polyline crossing a link_label rect adds to link_ov, not host_ov."""
    label = LabelBox(rect=Geometry(50, 50, 20, 20), kind="link_label", owner_id="w1")
    polys: tuple[tuple[tuple[int, int], ...], ...] = (((0, 60), (200, 60)),)
    host_ov, link_ov = _label_overlap_split((label,), polys)
    assert link_ov > 0
    assert host_ov == 0
