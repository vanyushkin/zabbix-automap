"""PlaywrightValidator + ValidationReport assembly.

Two layers:

1. Pure math (``build_validation_report``): given in-memory and DOM-extracted
   overlap counts + element counts, computes drift_ratio and the ``passed`` flag.
2. Browser-integrated runner (``PlaywrightValidator``): renders a candidate
   via the live test stack on 8081, extracts DOM rects via ``page.evaluate``,
   computes pairwise text-rect overlap, and feeds both numbers into the
   math layer. Lives in this module so callers see one import surface.

T9 implements the math layer only; the browser-integrated harness is exercised
in T13 via tests/integration/calibration/test_validation_harness.py.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from zabbix_automap.calibration.contracts import ValidationReport
from zabbix_automap.contracts.scoring import ScoreWeights

DEFAULT_PASS_THRESHOLD = 0.5

# JavaScript snippet for DOM-rect extraction. Conceptually parallel to the
# `_JS_GEOMETRY` snippet in tests/integration/test_visual.py but tuned for
# the calibration harness (different filtering thresholds; viewport-relative
# rather than SVG-relative coordinates). The two are NOT identical strings;
# refactoring them into one shared helper is deferred future work.
# Returns post-layout DOM bounding rects for icons + first-tspan text rects.
_JS_GEOMETRY = """
(() => {
    const svg = document.querySelector('svg');
    if (!svg) return null;
    const svgRect = svg.getBoundingClientRect();
    const result = {
        svgW: svgRect.width,
        svgH: svgRect.height,
        images: [],
        texts: [],
    };
    document.querySelectorAll('image').forEach((img) => {
        const r = img.getBoundingClientRect();
        if (r.width <= 8 || r.height <= 8) return;
        const parent = img.parentElement;
        if (!parent) return;
        const siblings = parent.querySelectorAll('text');
        if (siblings.length > 3) return;
        result.images.push({x: r.left, y: r.top, w: r.width, h: r.height});
    });
    document.querySelectorAll('text').forEach((txt) => {
        const tspan = txt.querySelector('tspan');
        const elt = tspan ?? txt;
        const r = elt.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) return;
        result.texts.push({
            x: r.left, y: r.top, w: r.width, h: r.height, text: elt.textContent ?? "",
        });
    });
    return result;
})();
"""


@dataclass
class _Rect:
    """Axis-aligned rectangle in DOM pixel coordinates."""

    x: float
    y: float
    w: float
    h: float


def build_validation_report(
    *,
    fixture: str,
    weights: ScoreWeights,
    in_memory_overlap_px: int,
    dom_overlap_px: int,
    in_memory_icon_count: int,
    dom_icon_count: int,
    in_memory_label_count: int,
    dom_label_count: int,
    pass_threshold: float = DEFAULT_PASS_THRESHOLD,
) -> ValidationReport:
    """Assemble a ValidationReport from raw counts."""
    drift = abs(dom_overlap_px - in_memory_overlap_px) / max(in_memory_overlap_px, 1)
    icon_match = in_memory_icon_count == dom_icon_count
    label_match = in_memory_label_count == dom_label_count
    passes = (drift < pass_threshold) and icon_match and label_match
    return ValidationReport(
        fixture=fixture,
        weights=weights,
        in_memory_overlap_px=in_memory_overlap_px,
        dom_overlap_px=dom_overlap_px,
        drift_ratio=drift,
        icon_count_match=icon_match,
        label_count_match=label_match,
        passed=passes,
    )


def pairwise_rect_overlap_px(rects: Sequence[_Rect]) -> int:
    """Sum of pairwise rectangle overlap area (px²)."""
    total = 0
    for i, a in enumerate(rects):
        for b in rects[i + 1 :]:
            ox = max(0.0, min(a.x + a.w, b.x + b.w) - max(a.x, b.x))
            oy = max(0.0, min(a.y + a.h, b.y + b.h) - max(a.y, b.y))
            total += int(ox * oy)
    return total
