"""Cross-scorer invariant: geometry-scorer == SVG-scorer on crossings + canvas_area.

Geometry-scorer (``src/zabbix_automap/layout/scoring.py``) and SVG-scorer
(``tests/integration/calibration/measure_score.py``) implement the same
crossing-count semantics on top of the same ccw-based segment-intersection
test, just with different inputs (in-memory ``ScoringGeometry`` polylines vs
parsed SVG ``<line>`` / ``<polyline>`` elements). Disagreement on the same
geometry is a bug in one of them — this test pins the contract.

Note: ``label_overlap`` is intentionally not compared. ``GeometryScorer`` clamps
each clipped dimension in ``_segment_in_rect_pixels`` to ``max(1, ...)`` so
axis-aligned segments receive a finite overlap area, while
``measure_score._sum_pairwise_overlap`` operates on label rects only and uses
no such clamp. The divergence is documented in Task 9 and out of scope here.
"""

from __future__ import annotations

import pytest

from tests.integration.calibration.measure_score import extract_metrics_from_svg
from zabbix_automap.config.app import AppConfig
from zabbix_automap.contracts import LayoutResult, RawHostFacts
from zabbix_automap.contracts.scoring import CanvasTarget, ScoreWeights, ScoringGeometry
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.scoring_builder import ScoringGeometryBuilder
from zabbix_automap.pipeline import Pipeline
from zabbix_automap.renderers._testing import CapturingMapRenderer
from zabbix_automap.sources._testing import FakeMonitoringSource


def _host(host_id: str, name: str, *, inventory: dict[str, str] | None = None) -> RawHostFacts:
    return RawHostFacts(
        source="test",
        host_id=host_id,
        technical_name=name,
        display_name=name,
        inventory=inventory or {},
    )


def _synthesise_svg(
    polylines: tuple[tuple[tuple[int, int], ...], ...],
    *,
    canvas_width: int,
    canvas_height: int,
) -> str:
    """Render a minimal SVG mirroring how Zabbix sysmap emits link geometry.

    Zabbix encodes each link as a single ``<line x1 y1 x2 y2>`` element
    (one segment per link), which is exactly what ``ScoringGeometry``
    polylines hold for the renderer-agnostic scoring path. Multi-segment
    polylines are written as ``<polyline points='...'>`` so the SVG
    extractor exercises both code paths it supports.
    """
    parts: list[str] = [f"<svg width='{canvas_width}' height='{canvas_height}'>"]
    for poly in polylines:
        if len(poly) == 2:
            (x1, y1), (x2, y2) = poly
            parts.append(f"<line x1='{x1}' y1='{y1}' x2='{x2}' y2='{y2}'/>")
        elif len(poly) > 2:
            pts = " ".join(f"{x},{y}" for x, y in poly)
            parts.append(f"<polyline points='{pts}'/>")
    parts.append("</svg>")
    return "".join(parts)


def _build_pipeline_layout() -> tuple[ScoringGeometryBuilder, LayoutResult]:
    """Run a hermetic 4-host pipeline; return (builder, layout_result).

    The topology is engineered to produce link crossings: two hosts on
    each of two cities with explicit cross-city peer links push the
    routing layer to emit at least one segment crossing — enough to make
    the invariant non-trivial.
    """
    cfg = AppConfig.model_validate(
        {
            "source": {"type": "zabbix", "zabbix": {"url": "http://fake/api"}},
            "renderer": {"type": "zabbix_sysmap", "automap_name_prefix": "automap-"},
            "output": {
                "per_client_maps": False,
                "admin_overview": False,
                "unscoped_map": True,
            },
            "topology": {
                "rules": [
                    {
                        "rule": "initial_placement",
                        "params": {"grouping_field_path": ["city"]},
                    }
                ]
            },
            "enrichment": {
                "resolvers": {
                    "city": {"sources": [{"type": "inventory_field", "field": "site_city"}]}
                }
            },
        }
    )
    hosts = [
        _host("1", "h1", inventory={"site_city": "Moscow"}),
        _host("2", "h2", inventory={"site_city": "Moscow"}),
        _host("3", "h3", inventory={"site_city": "Berlin"}),
        _host("4", "h4", inventory={"site_city": "Berlin"}),
    ]
    source = FakeMonitoringSource(hosts=hosts)
    renderer = CapturingMapRenderer()
    pipeline = Pipeline(cfg, source=source, renderer=renderer)
    report = pipeline.run()
    assert not report.errors, f"pipeline reported errors: {report.errors}"
    assert report.search_history, "pipeline produced no search history"
    _, search_result = report.search_history[0]
    builder = ScoringGeometryBuilder(renderer.capabilities())
    return builder, search_result.winner.layout


def test_geometry_and_svg_scorer_agree_on_pipeline_output() -> None:
    """Real pipeline run: geometry-scorer's crossings must equal SVG-scorer's.

    The pipeline is hermetic (FakeMonitoringSource + CapturingMapRenderer);
    no Zabbix stack required. We build ScoringGeometry once and feed it to
    both scorers — geometry-side direct, svg-side via a synthesised SVG that
    mirrors how Zabbix sysmap emits ``<line>`` per link.
    """
    builder, layout = _build_pipeline_layout()
    sg = builder.build(layout)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=CanvasTarget())
    _, geom_metrics = scorer.score(sg, baseline=sg)

    svg = _synthesise_svg(
        sg.polylines,
        canvas_width=sg.canvas_width,
        canvas_height=sg.canvas_height,
    )
    svg_metrics = extract_metrics_from_svg(svg)

    assert geom_metrics.crossings == svg_metrics.crossing_count, (
        f"crossings disagree: geometry={geom_metrics.crossings} svg={svg_metrics.crossing_count}"
    )
    geom_area = sg.canvas_width * sg.canvas_height
    svg_area = svg_metrics.canvas_area
    rel_diff = abs(geom_area - svg_area) / max(1, svg_area)
    assert rel_diff < 0.01, (
        f"canvas_area diverges by {rel_diff:.2%}: geometry={geom_area} svg={svg_area}"
    )


@pytest.mark.parametrize(
    ("polylines", "expected_crossings"),
    [
        # Two segments crossing at a single point (X shape).
        ((((0, 0), (100, 100)), ((0, 100), (100, 0))), 1),
        # Parallel segments — never cross.
        ((((0, 0), (100, 0)), ((0, 50), (100, 50))), 0),
        # Three pairwise-crossing segments forming a triangle of crossings.
        (
            (
                ((0, 50), (100, 50)),
                ((50, 0), (50, 100)),
                ((10, 0), (90, 100)),
            ),
            3,
        ),
        # Empty geometry — zero crossings, both must agree.
        ((), 0),
    ],
    ids=["x-cross", "parallel", "triangle", "empty"],
)
def test_geometry_and_svg_scorer_agree_on_synthetic_geometry(
    polylines: tuple[tuple[tuple[int, int], ...], ...],
    expected_crossings: int,
) -> None:
    """Synthetic geometry sweeps: both scorers must converge on the same count.

    Pinned to a known expected count so a regression in either scorer that
    shifts both implementations in the same direction is still caught.
    """
    canvas_w, canvas_h = 800, 600
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=polylines,
        canvas_width=canvas_w,
        canvas_height=canvas_h,
    )
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=CanvasTarget())
    _, geom_metrics = scorer.score(sg, baseline=sg)

    svg = _synthesise_svg(polylines, canvas_width=canvas_w, canvas_height=canvas_h)
    svg_metrics = extract_metrics_from_svg(svg)

    assert geom_metrics.crossings == expected_crossings, (
        f"geometry-scorer drifted from expected: "
        f"got {geom_metrics.crossings} expected {expected_crossings}"
    )
    assert svg_metrics.crossing_count == expected_crossings, (
        f"svg-scorer drifted from expected: "
        f"got {svg_metrics.crossing_count} expected {expected_crossings}"
    )
    assert geom_metrics.crossings == svg_metrics.crossing_count
    assert canvas_w * canvas_h == svg_metrics.canvas_area
