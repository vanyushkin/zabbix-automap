"""GeometryScorer: icon × label overlap metric tests."""

from __future__ import annotations

from zabbix_automap.contracts import Geometry
from zabbix_automap.contracts.scoring import LabelBox


def test_icon_label_overlap_zero_when_separate() -> None:
    """Icons and labels with no spatial overlap → metric is 0."""
    from zabbix_automap.layout.scoring import _icon_label_overlap

    icons = (Geometry(x=0, y=0, width=64, height=64),)
    labels = (
        LabelBox(
            rect=Geometry(x=200, y=200, width=80, height=20),
            kind="host_label",
            owner_id="h1",
        ),
    )
    assert _icon_label_overlap(icons, labels) == 0


def test_icon_label_overlap_pixels_when_intersecting() -> None:
    """Overlap returns pixel² area shared between icon rect and label rect."""
    from zabbix_automap.layout.scoring import _icon_label_overlap

    icons = (Geometry(x=0, y=0, width=100, height=100),)
    labels = (
        LabelBox(
            rect=Geometry(x=80, y=80, width=40, height=40),
            kind="host_label",
            owner_id="h1",
        ),
    )
    # Overlap rect: x ∈ [80,100], y ∈ [80,100] → 20*20 = 400
    assert _icon_label_overlap(icons, labels) == 400


def test_icon_label_overlap_skips_container_labels() -> None:
    """Container labels are excluded — they are scored via _container_label_polyline_overlap."""
    from zabbix_automap.layout.scoring import _icon_label_overlap

    icons = (Geometry(x=0, y=0, width=100, height=100),)
    labels = (
        LabelBox(
            rect=Geometry(x=50, y=50, width=10, height=10),
            kind="container_label",
            owner_id="c1",
        ),
    )
    assert _icon_label_overlap(icons, labels) == 0


def test_icon_label_overlap_multiple_icons_and_labels() -> None:
    """Overlap accumulates across multiple icon × label pairs."""
    from zabbix_automap.layout.scoring import _icon_label_overlap

    # Two icons each overlapping a distinct label by 100 px²
    icons = (
        Geometry(x=0, y=0, width=50, height=50),
        Geometry(x=200, y=200, width=50, height=50),
    )
    labels = (
        LabelBox(
            rect=Geometry(x=40, y=40, width=20, height=20),  # overlaps icon[0] by 10*10=100
            kind="host_label",
            owner_id="h1",
        ),
        LabelBox(
            rect=Geometry(x=240, y=240, width=20, height=20),  # overlaps icon[1] by 10*10=100
            kind="link_label",
            owner_id="l1",
        ),
    )
    assert _icon_label_overlap(icons, labels) == 200


def test_icon_label_overlap_reflected_in_metrics() -> None:
    """icon_label_overlap_px in Metrics is non-zero when icon overlaps a host label."""
    from zabbix_automap.contracts.scoring import (
        CanvasTarget,
        ScoreWeights,
        ScoringGeometry,
    )
    from zabbix_automap.layout.scoring import GeometryScorer

    label = LabelBox(
        rect=Geometry(x=80, y=80, width=40, height=40),
        kind="host_label",
        owner_id="h1",
    )
    sg = ScoringGeometry(
        icon_rects=(Geometry(x=0, y=0, width=100, height=100),),
        label_rects=(label,),
        polylines=(),
        canvas_width=1000,
        canvas_height=1000,
    )
    scorer = GeometryScorer(
        weights=ScoreWeights(
            icon_label_overlap=5.0,
            crossings=0.0,
            host_label_overlap=0.0,
            link_label_overlap=0.0,
            aspect_penalty=0.0,
            canvas_growth=0.0,
        ),
        canvas=CanvasTarget(width=1000, height=1000, aspect_tolerance=1.0),
    )
    _, metrics, _ = scorer.score(sg)
    assert metrics.icon_label_overlap_px == 400
