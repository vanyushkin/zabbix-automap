"""Phase L2: SSIM visual diff unit tests (synthetic images, no real screenshots)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from zabbix_automap.observability.scripts.visual_diff import _compare, _load_grayscale


def _save_synthetic_png(arr: np.ndarray, path: Path) -> None:
    Image.fromarray(arr.astype("uint8"), mode="L").save(path)


def test_identical_images_have_ssim_one(tmp_path: Path) -> None:
    arr = np.full((100, 100), 128, dtype=np.uint8)
    a = tmp_path / "a.png"
    b = tmp_path / "b.png"
    _save_synthetic_png(arr, a)
    _save_synthetic_png(arr, b)
    score, _ = _compare(a, b)
    assert score == pytest.approx(1.0, abs=0.001)


def test_inverted_images_have_low_ssim(tmp_path: Path) -> None:
    arr = np.zeros((100, 100), dtype=np.uint8)
    arr[40:60, 40:60] = 255  # white square on black
    a_path = tmp_path / "a.png"
    _save_synthetic_png(arr, a_path)
    inv = 255 - arr
    b_path = tmp_path / "b.png"
    _save_synthetic_png(inv, b_path)
    score, _ = _compare(a_path, b_path)
    assert score < 0.5  # inversion -> very different


def test_resize_handles_different_dims(tmp_path: Path) -> None:
    """Compare downscales B to match A; should not crash and score near 1."""
    a = np.full((100, 100), 128, dtype=np.uint8)
    b = np.full((200, 200), 128, dtype=np.uint8)
    a_path = tmp_path / "a.png"
    _save_synthetic_png(a, a_path)
    b_path = tmp_path / "b.png"
    _save_synthetic_png(b, b_path)
    score, _ = _compare(a_path, b_path)
    assert score == pytest.approx(1.0, abs=0.01)


def test_load_grayscale_returns_uint8_array(tmp_path: Path) -> None:
    arr = np.arange(0, 100, dtype=np.uint8).reshape(10, 10)
    path = tmp_path / "img.png"
    _save_synthetic_png(arr, path)
    result = _load_grayscale(path)
    assert result.dtype == np.uint8
    assert result.shape == (10, 10)


def test_load_grayscale_resize(tmp_path: Path) -> None:
    arr = np.full((200, 200), 64, dtype=np.uint8)
    path = tmp_path / "big.png"
    _save_synthetic_png(arr, path)
    result = _load_grayscale(path, target_size=(100, 100))
    assert result.shape == (100, 100)


def test_diff_overlay_range(tmp_path: Path) -> None:
    """Diff overlay values must be in [0, 255]."""
    a = np.full((50, 50), 100, dtype=np.uint8)
    b = np.full((50, 50), 200, dtype=np.uint8)
    a_path = tmp_path / "a.png"
    b_path = tmp_path / "b.png"
    _save_synthetic_png(a, a_path)
    _save_synthetic_png(b, b_path)
    _, diff = _compare(a_path, b_path)
    assert diff.min() >= 0
    assert diff.max() <= 255
