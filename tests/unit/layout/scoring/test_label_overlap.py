"""GeometryScorer: 3 collision types for label overlap."""

from __future__ import annotations

from zabbix_automap.contracts import Geometry
from zabbix_automap.contracts.scoring import (
    CanvasTarget,
    LabelBox,
    ScoreWeights,
    ScoringGeometry,
)
from zabbix_automap.layout.scoring import GeometryScorer


def _scorer() -> GeometryScorer:
    return GeometryScorer(
        weights=ScoreWeights(
            label_overlap=1.0, crossings=0.0, aspect_penalty=0.0, canvas_growth=0.0
        ),
        canvas=CanvasTarget(width=1000, height=1000, aspect_tolerance=1.0),
    )


def _empty_baseline() -> ScoringGeometry:
    return ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=1000,
        canvas_height=1000,
    )


def test_host_label_x_link_polyline() -> None:
    """A link polyline running through a host_label rect counts as overlap."""
    label = LabelBox(
        rect=Geometry(x=50, y=50, width=20, height=20),
        kind="host_label",
        owner_id="h1",
    )
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(label,),
        polylines=(((0, 60), (200, 60)),),  # horizontal line through label
        canvas_width=1000,
        canvas_height=1000,
    )
    _, metrics = _scorer().score(sg, baseline=_empty_baseline())
    assert metrics.label_overlap_px > 0


def test_link_label_x_link_label() -> None:
    """Two link labels sharing pixels count as overlap."""
    a = LabelBox(rect=Geometry(0, 0, 50, 20), kind="link_label", owner_id="l1")
    b = LabelBox(rect=Geometry(20, 0, 50, 20), kind="link_label", owner_id="l2")
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(a, b),
        polylines=(),
        canvas_width=1000,
        canvas_height=1000,
    )
    _, metrics = _scorer().score(sg, baseline=_empty_baseline())
    assert metrics.label_overlap_px == 30 * 20  # 30 px wide overlap, 20 tall


def test_host_label_x_host_label() -> None:
    """Two host_labels sharing pixels count as overlap."""
    a = LabelBox(rect=Geometry(0, 0, 50, 20), kind="host_label", owner_id="h1")
    b = LabelBox(rect=Geometry(40, 5, 50, 20), kind="host_label", owner_id="h2")
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(a, b),
        polylines=(),
        canvas_width=1000,
        canvas_height=1000,
    )
    _, metrics = _scorer().score(sg, baseline=_empty_baseline())
    assert metrics.label_overlap_px == 10 * 15  # 10 wide, 15 tall


def test_icon_x_icon_not_counted() -> None:
    """icon × icon collisions are excluded — AdaptiveLayout prevents them physically."""
    sg = ScoringGeometry(
        icon_rects=(Geometry(0, 0, 48, 48), Geometry(20, 20, 48, 48)),
        label_rects=(),
        polylines=(),
        canvas_width=1000,
        canvas_height=1000,
    )
    _, metrics = _scorer().score(sg, baseline=_empty_baseline())
    assert metrics.label_overlap_px == 0
