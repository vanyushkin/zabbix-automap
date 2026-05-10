"""Tests for the --canvas-width/-height/--search-strategy/--explain flags."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from zabbix_automap.config.app import AppConfig
from zabbix_automap.contracts.layout import Geometry, LayoutResult
from zabbix_automap.contracts.pareto import ObjectiveVector
from zabbix_automap.contracts.scoring import Metrics
from zabbix_automap.contracts.search import IterationCandidate, SearchResult
from zabbix_automap.contracts.topology import HierarchyNode, NodeType, TopologyTree
from zabbix_automap.main import _apply_cli_overrides, _print_explain, app


def _write_minimal_config(tmp_path: Path) -> Path:
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "source:\n  type: zabbix\n  zabbix:\n    url: http://x\n    user: u\n    password: p\n"
        "renderer:\n  type: zabbix_sysmap\n  automap_name_prefix: x-\n"
        "  automap_description_marker: '[x]'\n"
        "topology: {rules: []}\n"
        "render_policy: {}\n"
        "output: {}\n",
        encoding="utf-8",
    )
    return cfg


def _load_minimal_cfg(tmp_path: Path) -> AppConfig:
    import yaml

    return AppConfig.model_validate(
        yaml.safe_load(_write_minimal_config(tmp_path).read_text(encoding="utf-8"))
    )


# ── _apply_cli_overrides unit tests ──────────────────────────────────────


def test_apply_cli_overrides_no_args_returns_same_cfg(tmp_path: Path) -> None:
    cfg = _load_minimal_cfg(tmp_path)
    result = _apply_cli_overrides(cfg, None, None, None)
    assert result is cfg


def test_apply_cli_overrides_canvas_width(tmp_path: Path) -> None:
    cfg = _load_minimal_cfg(tmp_path)
    out = _apply_cli_overrides(cfg, 3840, None, None)
    assert out.output.layout_search.canvas.width == 3840
    assert out.output.layout_search.canvas.height == cfg.output.layout_search.canvas.height
    # Original is untouched.
    assert cfg.output.layout_search.canvas.width != 3840


def test_apply_cli_overrides_canvas_height(tmp_path: Path) -> None:
    cfg = _load_minimal_cfg(tmp_path)
    out = _apply_cli_overrides(cfg, None, 2160, None)
    assert out.output.layout_search.canvas.height == 2160


def test_apply_cli_overrides_search_strategy(tmp_path: Path) -> None:
    cfg = _load_minimal_cfg(tmp_path)
    out = _apply_cli_overrides(cfg, None, None, "smart")
    assert out.output.layout_search.strategy == "smart"


def test_apply_cli_overrides_all(tmp_path: Path) -> None:
    cfg = _load_minimal_cfg(tmp_path)
    out = _apply_cli_overrides(cfg, 3840, 2160, "off")
    assert out.output.layout_search.canvas.width == 3840
    assert out.output.layout_search.canvas.height == 2160
    assert out.output.layout_search.strategy == "off"


# ── _print_explain unit test ─────────────────────────────────────────────


def _make_layout_result() -> LayoutResult:
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER)
    tree = TopologyTree(root=root, links=[])
    return LayoutResult(
        tree=tree,
        canvas=Geometry(x=0, y=0, width=1920, height=1080),
        icon_size=64,
        scale=1.0,
    )


def _make_search_result(score: float = 1234.0) -> SearchResult:
    metrics = Metrics(
        crossings=2,
        host_label_overlap_px=0,
        link_label_overlap_px=0,
        canvas_aspect=16 / 9,
        aspect_deviation=0.0,
        canvas_growth_ratio=0.0,
    )
    candidate = IterationCandidate(
        layout=_make_layout_result(),
        layout_params=(("cell_size_ratio", 8),),
        routing_strategy="lane_track",
        score=score,
        metrics=metrics,
        objectives=ObjectiveVector(0.0, 0.0, 0.0, 0.0),
    )
    return SearchResult(
        winner=candidate,
        history=(candidate,),
        stopped_reason="early_exit",
        pareto_front=(candidate,),
    )


def test_print_explain_outputs_summary_and_iterations(
    capsys: pytest.CaptureFixture[str],
) -> None:
    history = [("admin-overview", _make_search_result(score=1234.0))]
    _print_explain(history)
    out = capsys.readouterr().out
    assert "admin-overview" in out
    assert "1 iterations" in out
    assert "lane_track" in out
    assert "1234" in out
    assert "early_exit" in out
    assert "cell_size_ratio=8" in out
    assert "cross=2" in out


def test_print_explain_empty_history_prints_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _print_explain([])
    out = capsys.readouterr().out
    assert out == ""


# ── CLI integration tests ────────────────────────────────────────────────


def test_cli_canvas_overrides_applied(tmp_path: Path) -> None:
    """CLI --canvas-width/--canvas-height/--search-strategy override config canvas."""
    cfg_path = _write_minimal_config(tmp_path)
    runner = CliRunner()
    with (
        patch("zabbix_automap.main.ZabbixAPI") as zapi_cls,
        patch("zabbix_automap.main.Pipeline") as pipeline_cls,
    ):
        zapi_cls.return_value = MagicMock()
        pipeline_inst = MagicMock()
        pipeline_inst.run.return_value = MagicMock(rendered=[], errors=[], search_history=[])
        pipeline_cls.return_value = pipeline_inst
        result = runner.invoke(
            app,
            [
                "map",
                "--config",
                str(cfg_path),
                "--canvas-width",
                "3840",
                "--canvas-height",
                "2160",
                "--search-strategy",
                "smart",
            ],
        )
    assert result.exit_code == 0, result.output
    pipeline_cls.assert_called_once()
    args, _ = pipeline_cls.call_args
    cfg_passed: AppConfig = args[0]
    assert cfg_passed.output.layout_search.canvas.width == 3840
    assert cfg_passed.output.layout_search.canvas.height == 2160
    assert cfg_passed.output.layout_search.strategy == "smart"


def test_cli_explain_prints_history(tmp_path: Path) -> None:
    """--explain → after run, history is printed to stdout."""
    cfg_path = _write_minimal_config(tmp_path)
    runner = CliRunner()
    fake_history = [("scope-a", _make_search_result(score=42.0))]
    with (
        patch("zabbix_automap.main.ZabbixAPI") as zapi_cls,
        patch("zabbix_automap.main.Pipeline") as pipeline_cls,
    ):
        zapi_cls.return_value = MagicMock()
        pipeline_inst = MagicMock()
        pipeline_inst.run.return_value = MagicMock(
            rendered=[], errors=[], search_history=fake_history
        )
        pipeline_cls.return_value = pipeline_inst
        result = runner.invoke(app, ["map", "--config", str(cfg_path), "--explain"])
    assert result.exit_code == 0, result.output
    assert "scope-a" in result.output
    assert "42" in result.output


def test_cli_no_overrides_leaves_config_intact(tmp_path: Path) -> None:
    """Without flags, AppConfig passed to Pipeline keeps its original layout_search."""
    cfg_path = _write_minimal_config(tmp_path)
    runner = CliRunner()
    with (
        patch("zabbix_automap.main.ZabbixAPI") as zapi_cls,
        patch("zabbix_automap.main.Pipeline") as pipeline_cls,
    ):
        zapi_cls.return_value = MagicMock()
        pipeline_inst = MagicMock()
        pipeline_inst.run.return_value = MagicMock(rendered=[], errors=[], search_history=[])
        pipeline_cls.return_value = pipeline_inst
        result = runner.invoke(app, ["map", "--config", str(cfg_path)])
    assert result.exit_code == 0, result.output
    args, _ = pipeline_cls.call_args
    cfg_passed: AppConfig = args[0]
    # The original config file did not specify layout_search → defaults.
    assert cfg_passed.output.layout_search.canvas.width == 1920
    assert cfg_passed.output.layout_search.canvas.height == 1080
    assert cfg_passed.output.layout_search.strategy == "staged"
