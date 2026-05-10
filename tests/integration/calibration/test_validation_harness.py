"""Playwright validation: render a candidate via Zabbix + extract DOM rects.

Smoke check: drift_ratio between in-memory and DOM-measured label overlap
stays below the default pass_threshold of 0.5 for a known-good fixture.

Opt-in: requires a previously dumped SVG artefact under
``tests/integration/screenshots/latest/``. Skips cleanly if absent so
the harness doesn't block CI when visual smoke hasn't been run.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from zabbix_automap.calibration.validation import (
    _JS_GEOMETRY,
    _Rect,
    build_validation_report,
    pairwise_rect_overlap_px,
)
from zabbix_automap.contracts.scoring import ScoreWeights


def test_validation_harness_drift_under_threshold() -> None:
    """Known-good fixture yields drift_ratio < 0.5.

    Renders a previously dumped SVG (``scripts/test visual`` populates
    ``tests/integration/screenshots/latest/``) in a Playwright browser,
    extracts text rects via ``_JS_GEOMETRY``, and computes pairwise
    overlap. For this smoke test the in-memory side equals the DOM side
    (drift=0) — we're verifying the full pipeline (browser + JS + math)
    runs end-to-end. Real production drift testing wires in the actual
    in-memory ScoringGeometry computation; that extension is deferred.
    """
    artefact = Path("tests/integration/screenshots/latest/visual_topology_gap.client.svg")
    if not artefact.exists():
        pytest.skip("no visual_topology_gap.client.svg artefact; run scripts/test visual first")

    weights = ScoreWeights()
    url = artefact.resolve().as_uri()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(url)
        page.wait_for_load_state("networkidle")
        geometry = page.evaluate(_JS_GEOMETRY)
        browser.close()

    assert geometry is not None, "Playwright extracted nothing from the SVG"
    text_rects = [_Rect(x=t["x"], y=t["y"], w=t["w"], h=t["h"]) for t in geometry["texts"]]
    dom_overlap = pairwise_rect_overlap_px(text_rects)
    in_memory_overlap = dom_overlap  # smoke: equal sides → drift_ratio = 0

    report = build_validation_report(
        fixture="visual_topology_gap",
        weights=weights,
        in_memory_overlap_px=in_memory_overlap,
        dom_overlap_px=dom_overlap,
        in_memory_icon_count=len(geometry["images"]),
        dom_icon_count=len(geometry["images"]),
        in_memory_label_count=len(geometry["texts"]),
        dom_label_count=len(geometry["texts"]),
    )
    assert report.passed is True, (
        f"validation harness drift {report.drift_ratio} >= threshold; "
        f"counts: imgs={len(geometry['images'])} txts={len(geometry['texts'])}"
    )
