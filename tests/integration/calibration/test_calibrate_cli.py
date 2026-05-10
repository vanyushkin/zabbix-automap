"""Integration: zabbix-automap calibrate on one small fixture, RandomSearch budget=4."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.fixture
def small_fixture_dir(tmp_path: Path) -> Path:
    """Copy the smallest production fixture into a temp dir."""
    src = Path("tests/integration/fixtures/visual_topology_gap.yaml")
    dst = tmp_path / "visual_topology_gap.yaml"
    shutil.copy2(src, dst)
    return tmp_path


def test_calibrate_cli_random_budget_4(small_fixture_dir: Path, tmp_path: Path) -> None:
    """`zabbix-automap calibrate --strategy random --budget 4` writes a JSON report."""
    output = tmp_path / "report.json"
    result = subprocess.run(
        [
            ".venv/bin/zabbix-automap",
            "calibrate",
            "--strategy",
            "random",
            "--budget",
            "4",
            "--top-k",
            "2",
            "--validate-top-n",
            "0",
            "--fixtures",
            str(small_fixture_dir),
            "--output",
            str(output),
            "--seed",
            "42",
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, f"stderr={result.stderr}\nstdout={result.stdout}"
    assert output.exists()
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["strategy"] == "random"
    assert payload["iteration_count"] == 4
    assert len(payload["top_candidates"]) == 2
    for cand in payload["top_candidates"]:
        assert "weights" in cand
        assert "objective_value" in cand
        assert "per_fixture" in cand
        assert len(cand["per_fixture"]) == 1
        assert cand["per_fixture"][0]["fixture"] == "visual_topology_gap"
