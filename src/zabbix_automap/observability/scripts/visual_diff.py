"""L2: SSIM-based visual regression diff for zabbix-automap screenshots.

Compares PNGs in tests/integration/screenshots/latest/ against the same
filename in tests/integration/screenshots/golden/. Reports below-threshold
similarity and saves diff overlays.

Usage::

    scripts/visual-diff                         # compare latest vs golden
    scripts/visual-diff --threshold 0.92        # custom SSIM threshold
    scripts/visual-diff --update                # copy latest → golden (rebaseline)
    scripts/visual-diff --filter test-client    # only check matching files
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from skimage import metrics as _skimage_metrics

_LATEST = Path("tests/integration/screenshots/latest")
_GOLDEN = Path("tests/integration/screenshots/golden")
_DEFAULT_THRESHOLD = 0.95


def _load_grayscale(path: Path, target_size: tuple[int, int] | None = None) -> np.ndarray:
    """Load PNG as grayscale uint8 numpy array, optionally resized."""
    img = Image.open(path).convert("L")
    if target_size and img.size != target_size:
        img = img.resize(target_size, Image.Resampling.BILINEAR)
    return np.asarray(img, dtype=np.uint8)


def _compare(latest: Path, golden: Path) -> tuple[float, np.ndarray]:
    """Return (ssim_score, diff_array uint8 0-255)."""
    img_a = _load_grayscale(latest)
    img_b = _load_grayscale(golden, target_size=(img_a.shape[1], img_a.shape[0]))
    score, diff = _skimage_metrics.structural_similarity(img_a, img_b, full=True)
    # Invert so dark = same, bright = different
    diff_u8: np.ndarray = 255 - (diff * 255).astype(np.uint8)
    return float(score), diff_u8


def _save_diff(diff: np.ndarray, out_path: Path) -> None:
    """Save a grayscale diff overlay PNG."""
    Image.fromarray(diff, mode="L").save(out_path)


def _update_golden(filter_substr: str | None) -> int:
    """Copy screenshots from latest/ to golden/ (rebaseline)."""
    if not _LATEST.exists():
        print(f"ERROR: {_LATEST} not found — run visual tests first", file=sys.stderr)
        return 1
    _GOLDEN.mkdir(parents=True, exist_ok=True)
    pngs = sorted(_LATEST.glob("*.png"))
    if filter_substr:
        pngs = [p for p in pngs if filter_substr in p.name]
    for src in pngs:
        dst = _GOLDEN / src.name
        shutil.copy(src, dst)
        print(f"  copied {src.name}")
    print(f"\nUpdated {len(pngs)} golden screenshot(s) in {_GOLDEN}.")
    return 0


def _diff(threshold: float, filter_substr: str | None) -> int:
    """Compare latest screenshots against goldens; return non-zero on regression."""
    if not _LATEST.exists():
        print(f"ERROR: {_LATEST} not found — run visual tests first", file=sys.stderr)
        return 1
    if not _GOLDEN.exists() or not list(_GOLDEN.glob("*.png")):
        print(
            f"ERROR: {_GOLDEN} empty — run with --update to bootstrap goldens",
            file=sys.stderr,
        )
        return 1

    pngs = sorted(_LATEST.glob("*.png"))
    if filter_substr:
        pngs = [p for p in pngs if filter_substr in p.name]

    failures: list[tuple[str, float]] = []
    for latest in pngs:
        golden = _GOLDEN / latest.name
        if not golden.exists():
            print(f"? {latest.name}: no golden (use --update to add)")
            continue
        score, diff = _compare(latest, golden)
        marker = "OK" if score >= threshold else "FAIL"
        print(f"{marker} {latest.name}: SSIM={score:.4f}")
        if score < threshold:
            diff_path = _LATEST / f"diff_{latest.name}"
            _save_diff(diff, diff_path)
            print(f"   -> diff saved: {diff_path}")
            failures.append((latest.name, score))

    if failures:
        print(f"\n{len(failures)} regression(s) below threshold {threshold}:")
        for name, score in failures:
            print(f"  - {name}: SSIM={score:.4f}")
        return 1
    print(f"\nAll {len(pngs)} screenshot(s) within SSIM threshold {threshold}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point for visual-diff CLI."""
    parser = argparse.ArgumentParser(
        description="SSIM-based visual regression diff for zabbix-automap screenshots."
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=_DEFAULT_THRESHOLD,
        help=f"SSIM threshold (default {_DEFAULT_THRESHOLD})",
    )
    parser.add_argument(
        "--update",
        action="store_true",
        help="copy latest screenshots to golden/ (rebaseline)",
    )
    parser.add_argument(
        "--filter",
        type=str,
        default=None,
        dest="filter_substr",
        help="only check files whose name contains this substring",
    )
    args = parser.parse_args(argv)

    if args.update:
        return _update_golden(args.filter_substr)
    return _diff(args.threshold, args.filter_substr)


if __name__ == "__main__":
    sys.exit(main())
