"""F-19 — container border + container label crossing scoring."""

from __future__ import annotations

from zabbix_automap.contracts.layout import Geometry
from zabbix_automap.contracts.scoring import (
    CanvasTarget,
    LabelBox,
    ScoreWeights,
    ScoringGeometry,
)
from zabbix_automap.layout.scoring import GeometryScorer


def _scorer() -> GeometryScorer:
    return GeometryScorer(
        weights=ScoreWeights(),
        canvas=CanvasTarget(width=1000, height=1000, aspect_tolerance=10.0),
    )


def test_segment_passing_through_unrelated_container_counts_as_border_cross() -> None:
    """A line that enters one side and exits the other side of a container
    rect (with neither endpoint inside) is the visual nuisance F-19 names."""
    container = Geometry(x=200, y=100, width=400, height=200)
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(((0, 200), (1000, 200)),),  # enters at x=200, exits at x=600
        canvas_width=1000,
        canvas_height=500,
        container_rects=(container,),
    )
    _, metrics, _ = _scorer().score(sg)
    assert metrics.container_border_crossings >= 1


def test_segment_with_endpoint_inside_container_is_exempt() -> None:
    """A host inside the container links outwards — its outgoing segment
    legitimately touches the border, so it must not be penalised."""
    container = Geometry(x=200, y=100, width=400, height=200)
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        # Source inside container, target outside.
        polylines=(((400, 200), (1000, 200)),),
        canvas_width=1000,
        canvas_height=500,
        container_rects=(container,),
    )
    _, metrics, _ = _scorer().score(sg)
    assert metrics.container_border_crossings == 0


def test_polyline_through_container_label_band_increases_overlap() -> None:
    """A line crossing a container's title-band rectangle now contributes
    to ``container_label_overlap_px`` (was previously excluded from the
    label×polyline test)."""
    container_label = LabelBox(
        rect=Geometry(x=100, y=50, width=200, height=24),
        kind="container_label",
        owner_id="container:x",
    )
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(container_label,),
        polylines=(((0, 60), (400, 60)),),  # passes through y=60, inside the title band
        canvas_width=500,
        canvas_height=200,
        container_rects=(),
    )
    _, metrics, _ = _scorer().score(sg)
    assert metrics.container_label_overlap_px > 0


def test_no_containers_no_penalty() -> None:
    """Existing scoring callers that don't pass container_rects pay nothing
    on the new dimensions (backward-compat)."""
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(((0, 0), (100, 100)),),
        canvas_width=200,
        canvas_height=200,
    )
    _, metrics, _ = _scorer().score(sg)
    assert metrics.container_border_crossings == 0
    assert metrics.container_label_overlap_px == 0
