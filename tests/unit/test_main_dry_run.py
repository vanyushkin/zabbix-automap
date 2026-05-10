"""L3: --dry-run mode tests for the map command."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from zabbix_automap.main import app

runner = CliRunner()


def _write_minimal_config(tmp_path: Path) -> Path:
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "source:\n  type: zabbix\n  zabbix:\n    url: http://x\n    api_token: tok\n"
        "renderer:\n  type: zabbix_sysmap\n  automap_name_prefix: x-\n"
        "  automap_description_marker: '[x]'\n"
        "topology: {rules: []}\n"
        "render_policy: {}\n"
        "output:\n  unscoped_map: true\n  admin_overview: false\n  per_client_maps: false\n",
        encoding="utf-8",
    )
    return cfg


def _make_mock_pipeline(plans: list[object] | None = None) -> MagicMock:
    """Build a mock Pipeline whose run() returns a PipelineRunReport-like object."""
    from zabbix_automap.contracts.layout import Geometry, LayoutResult
    from zabbix_automap.contracts.render import MapDescriptor, RenderPlan
    from zabbix_automap.contracts.topology import HierarchyNode, NodeType, TopologyTree
    from zabbix_automap.pipeline import PipelineRunReport

    if plans is None:
        root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER)
        tree = TopologyTree(root=root, links=[])
        layout = LayoutResult(tree=tree, canvas=Geometry(0, 0, 1200, 800), icon_size=48, scale=1.0)
        descriptor = MapDescriptor(
            name="x-global", dimensions=Geometry(0, 0, 1200, 800), automap_marker="[x]"
        )
        plans = [RenderPlan(descriptor=descriptor, layout=layout)]

    pipeline_inst = MagicMock()

    def fake_run() -> PipelineRunReport:
        # Side-effect: populate the renderer that was injected
        for plan in plans:
            pipeline_inst._injected_renderer.render(plan)
        return PipelineRunReport(rendered=[], errors=[], search_history=[])

    pipeline_inst.run.side_effect = fake_run
    return pipeline_inst


def test_dry_run_flag_exists() -> None:
    """--dry-run flag must be listed in the map command help."""
    result = runner.invoke(app, ["map", "--help"])
    assert result.exit_code == 0
    assert "--dry-run" in result.output


def test_dry_run_json_flag_exists() -> None:
    """--json flag must be listed in the map command help."""
    result = runner.invoke(app, ["map", "--help"])
    assert result.exit_code == 0
    assert "--json" in result.output


def test_dry_run_does_not_call_zabbix_renderer(tmp_path: Path) -> None:
    """--dry-run must NOT instantiate ZabbixSysmapRenderer."""
    cfg_path = _write_minimal_config(tmp_path)
    captured_renderer: list[object] = []

    with (
        patch("zabbix_automap.main.ZabbixAPI") as zapi_cls,
        patch("zabbix_automap.main.Pipeline") as pipeline_cls,
        patch("zabbix_automap.main.ZabbixSysmapRenderer") as renderer_cls,
    ):
        zapi_inst = MagicMock()
        zapi_cls.return_value = zapi_inst

        pipeline_inst = MagicMock()
        pipeline_inst.run.return_value = MagicMock(rendered=[], errors=[])

        def capture_pipeline_ctor(cfg: object, **kwargs: object) -> MagicMock:
            captured_renderer.append(kwargs.get("renderer"))
            return pipeline_inst

        pipeline_cls.side_effect = capture_pipeline_ctor

        result = runner.invoke(app, ["map", "--config", str(cfg_path), "--dry-run"])

    assert result.exit_code == 0, result.output
    renderer_cls.assert_not_called()
    # Pipeline must have been constructed with an explicit renderer (CapturingMapRenderer)
    assert len(captured_renderer) == 1
    assert captured_renderer[0] is not None


def test_dry_run_text_output_contains_summary(tmp_path: Path) -> None:
    """--dry-run text mode must print 'Dry run' and 'no API calls made'."""
    cfg_path = _write_minimal_config(tmp_path)
    with (
        patch("zabbix_automap.main.ZabbixAPI") as zapi_cls,
        patch("zabbix_automap.main.Pipeline") as pipeline_cls,
    ):
        zapi_cls.return_value = MagicMock()
        pipeline_cls.return_value = MagicMock(
            run=MagicMock(return_value=MagicMock(rendered=[], errors=[]))
        )
        result = runner.invoke(app, ["map", "--config", str(cfg_path), "--dry-run"])

    assert result.exit_code == 0, result.output
    assert "Dry run" in result.output
    assert "no API calls made" in result.output


def test_dry_run_json_output_is_valid_json(tmp_path: Path) -> None:
    """--dry-run --json must emit valid JSON with 'render_plans' and 'errors' keys."""
    cfg_path = _write_minimal_config(tmp_path)
    with (
        patch("zabbix_automap.main.ZabbixAPI") as zapi_cls,
        patch("zabbix_automap.main.Pipeline") as pipeline_cls,
    ):
        zapi_cls.return_value = MagicMock()
        pipeline_cls.return_value = MagicMock(
            run=MagicMock(return_value=MagicMock(rendered=[], errors=[]))
        )
        result = runner.invoke(app, ["map", "--config", str(cfg_path), "--dry-run", "--json"])

    assert result.exit_code == 0, result.output
    # Output must be valid JSON
    parsed = json.loads(result.output)
    assert "render_plans" in parsed
    assert "errors" in parsed


def test_dry_run_errors_set_nonzero_exit(tmp_path: Path) -> None:
    """--dry-run with pipeline errors must exit with non-zero code."""
    cfg_path = _write_minimal_config(tmp_path)
    with (
        patch("zabbix_automap.main.ZabbixAPI") as zapi_cls,
        patch("zabbix_automap.main.Pipeline") as pipeline_cls,
    ):
        zapi_cls.return_value = MagicMock()
        pipeline_cls.return_value = MagicMock(
            run=MagicMock(return_value=MagicMock(rendered=[], errors=["unscoped: render failed"]))
        )
        result = runner.invoke(app, ["map", "--config", str(cfg_path), "--dry-run"])

    assert result.exit_code != 0


def test_dry_run_uses_capturing_renderer_end_to_end(tmp_path: Path) -> None:
    """Integration smoke: Pipeline constructed with CapturingMapRenderer and FakeSource."""
    from zabbix_automap.config.app import AppConfig
    from zabbix_automap.pipeline import Pipeline
    from zabbix_automap.renderers._testing import CapturingMapRenderer
    from zabbix_automap.sources._testing import FakeMonitoringSource

    cfg = AppConfig.model_validate(
        {
            "source": {
                "type": "zabbix",
                "zabbix": {"url": "http://x", "api_token": "tok"},
            },
            "renderer": {
                "type": "zabbix_sysmap",
                "automap_name_prefix": "auto-",
                "automap_description_marker": "[x]",
            },
            "topology": {"rules": []},
            "render_policy": {},
            "output": {
                "unscoped_map": True,
                "admin_overview": False,
                "per_client_maps": False,
            },
        }
    )
    renderer = CapturingMapRenderer()
    pipeline = Pipeline(
        cfg,
        source=FakeMonitoringSource(hosts=[]),
        renderer=renderer,
    )
    report = pipeline.run()

    # No Zabbix calls were made — renderer captured plans instead
    assert isinstance(report.rendered, list)
    # With no hosts, one unscoped plan is still produced (empty topology)
    assert len(renderer.captured_plans) == 1
    plan = renderer.captured_plans[0]
    assert "global" in plan.descriptor.name


@pytest.mark.parametrize("flag", ["--dry-run", "--dry-run --json"])
def test_dry_run_zapi_logout_called(tmp_path: Path, flag: str) -> None:
    """ZabbixAPI.logout() must be called even in dry-run mode."""
    cfg_path = _write_minimal_config(tmp_path)
    with (
        patch("zabbix_automap.main.ZabbixAPI") as zapi_cls,
        patch("zabbix_automap.main.Pipeline") as pipeline_cls,
    ):
        zapi_inst = MagicMock()
        zapi_cls.return_value = zapi_inst
        pipeline_cls.return_value = MagicMock(
            run=MagicMock(return_value=MagicMock(rendered=[], errors=[]))
        )
        runner.invoke(app, ["map", "--config", str(cfg_path)] + flag.split())

    zapi_inst.logout.assert_called_once()
