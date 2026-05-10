"""GeometryScorer: per-parent fill deviation metric tests."""

from __future__ import annotations

import pytest

from zabbix_automap.contracts import Geometry


def test_parent_fill_zero_when_children_fill_parent() -> None:
    """When children's tight bbox fills parent fully, deviation = 0."""
    parent = Geometry(x=0, y=0, width=200, height=100)
    children = (Geometry(x=0, y=0, width=200, height=100),)
    parents = ((parent, children),)
    from zabbix_automap.layout.scoring import _parent_fill_deviation_sum

    assert _parent_fill_deviation_sum(parents) == pytest.approx(0.0)


def test_parent_fill_half_when_children_fill_half() -> None:
    """Children covering half the parent → deviation = 0.5."""
    parent = Geometry(x=0, y=0, width=200, height=100)
    children = (Geometry(x=0, y=0, width=100, height=100),)
    parents = ((parent, children),)
    from zabbix_automap.layout.scoring import _parent_fill_deviation_sum

    # tight_bbox = 100*100 = 10000; parent_inner = 200*100 = 20000; deviation = 0.5
    assert _parent_fill_deviation_sum(parents) == pytest.approx(0.5)


def test_parent_fill_sum_across_multiple_parents() -> None:
    """Per-parent deviations sum across all qualifying parents."""
    p1 = Geometry(x=0, y=0, width=200, height=100)
    p2 = Geometry(x=300, y=0, width=200, height=100)
    p1_children = (Geometry(x=0, y=0, width=100, height=100),)  # half-fill
    p2_children = (Geometry(x=300, y=0, width=200, height=100),)  # full-fill
    parents = ((p1, p1_children), (p2, p2_children))
    from zabbix_automap.layout.scoring import _parent_fill_deviation_sum

    # 0.5 + 0.0 = 0.5
    assert _parent_fill_deviation_sum(parents) == pytest.approx(0.5)


def test_parent_fill_skips_empty_children() -> None:
    """A parent with zero children contributes 0 (skip, don't divide-by-zero)."""
    parent = Geometry(x=0, y=0, width=100, height=100)
    parents = ((parent, ()),)
    from zabbix_automap.layout.scoring import _parent_fill_deviation_sum

    assert _parent_fill_deviation_sum(parents) == 0.0


def test_parent_fill_clips_negative_deviation() -> None:
    """If children's bbox somehow exceeds parent (shouldn't happen, but guard),
    deviation is clipped to 0 (not negative)."""
    parent = Geometry(x=0, y=0, width=100, height=100)
    children = (Geometry(x=0, y=0, width=200, height=200),)  # bigger than parent
    parents = ((parent, children),)
    from zabbix_automap.layout.scoring import _parent_fill_deviation_sum

    # bbox_area = 200*200 = 40000; parent = 10000; raw deviation = 1 - 4 = -3 → clip to 0
    assert _parent_fill_deviation_sum(parents) == pytest.approx(0.0)
