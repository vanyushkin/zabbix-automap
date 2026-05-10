"""CLI smoke tests for the remaining `main.py` commands.

Coverage gap closed: ``metrics``, ``doctor``, ``sensitivity``, ``calibrate``
were each entirely uncovered. These tests don't aim for exhaustive branch
coverage — they're smoke tests that:

* exercise the full CLI argument parsing surface (typer dispatch);
* run the command body end-to-end with external boundaries (Zabbix API,
  long-running optimizers) mocked or pinned;
* assert exit code, stdout/stderr framing, and the boundary calls actually
  made (e.g. ``zapi.logout`` invariance).

The complementary unit tests for the underlying modules (`MetricsPusher`,
`explain_fixture`, `run_sensitivity_sweep`, calibration runner) live in
their own packages — this file only pins the CLI plumbing on top.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from zabbix_automap.main import app

runner = CliRunner()

# Real fixture used by the doctor / sensitivity / explain code paths. The
# tests rely on it being a valid YAML the loaders actually consume — pinning
# behaviour against the canonical fixture is exactly the point.
_FIXTURE = Path("tests/integration/fixtures/visual_topology.yaml")


def _zabbix_config(tmp_path: Path) -> Path:
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "source:\n  type: zabbix\n  zabbix:\n    url: http://x\n    api_token: tok\n"
        "renderer:\n  type: zabbix_sysmap\n  automap_name_prefix: x-\n"
        "  automap_description_marker: '[x]'\n"
        "topology: {rules: []}\n"
        "render_policy: {}\n"
        "output:\n  unscoped_map: true\n  admin_overview: false\n"
        "  per_client_maps: false\n",
        encoding="utf-8",
    )
    return cfg


# ---------------------------------------------------------------------------- #
# metrics                                                                      #
# ---------------------------------------------------------------------------- #


class TestMetricsCommand:
    def test_help_lists_command(self) -> None:
        result = runner.invoke(app, ["metrics", "--help"])
        assert result.exit_code == 0
        assert "--snapshot" in result.output
        assert "--loop" in result.output
        assert "--seed" in result.output

    def test_requires_at_least_one_mode_flag(self, tmp_path: Path) -> None:
        """Running ``metrics`` without ``--snapshot`` or ``--loop`` is a
        usage error — the loaders shouldn't even attempt a Zabbix connection."""
        cfg = _zabbix_config(tmp_path)
        with patch("zabbix_automap.main.ZabbixAPI") as zapi_cls:
            result = runner.invoke(app, ["metrics", "--config", str(cfg)])
        assert result.exit_code == 1
        assert "snapshot" in result.output.lower() or "snapshot" in (result.stderr or "")
        zapi_cls.assert_not_called()

    @pytest.mark.parametrize("seed", [-1, 101, 200])
    def test_seed_out_of_range_rejected(self, tmp_path: Path, seed: int) -> None:
        """``--seed`` is a chaos-knob bounded to [0, 100]; out-of-range exits
        with code 1 before opening any zapi session."""
        cfg = _zabbix_config(tmp_path)
        with patch("zabbix_automap.main.ZabbixAPI") as zapi_cls:
            result = runner.invoke(
                app, ["metrics", "--config", str(cfg), "--snapshot", "--seed", str(seed)]
            )
        assert result.exit_code == 1
        assert str(seed) in result.output or "seed" in (result.stderr or "").lower()
        zapi_cls.assert_not_called()

    def test_snapshot_path_invokes_pusher_and_logout(self, tmp_path: Path) -> None:
        """Happy-path snapshot run wires MetricsPusher.push_snapshot() and
        guarantees zapi.logout() executes even on the success branch."""
        cfg = _zabbix_config(tmp_path)
        zapi = MagicMock()
        pusher = MagicMock()
        with (
            patch("zabbix_automap.main.ZabbixAPI", return_value=zapi),
            patch("zabbix_automap.main.MetricsPusher", return_value=pusher) as pusher_cls,
        ):
            result = runner.invoke(app, ["metrics", "--config", str(cfg), "--snapshot"])

        assert result.exit_code == 0, result.output
        pusher_cls.assert_called_once()
        pusher.push_snapshot.assert_called_once()
        pusher.push_loop.assert_not_called()
        zapi.logout.assert_called_once()
        assert "Snapshot complete" in result.output

    def test_loop_path_invokes_push_loop_with_interval(self, tmp_path: Path) -> None:
        """``--loop --interval N`` forwards the interval to ``push_loop``;
        the pusher is the one responsible for the actual sleep cycle, so the
        test only checks the wiring."""
        cfg = _zabbix_config(tmp_path)
        zapi = MagicMock()
        pusher = MagicMock()
        with (
            patch("zabbix_automap.main.ZabbixAPI", return_value=zapi),
            patch("zabbix_automap.main.MetricsPusher", return_value=pusher),
        ):
            result = runner.invoke(
                app,
                ["metrics", "--config", str(cfg), "--loop", "--interval", "5"],
            )

        assert result.exit_code == 0, result.output
        pusher.push_loop.assert_called_once_with(5)
        zapi.logout.assert_called_once()

    def test_logout_called_on_pusher_exception(self, tmp_path: Path) -> None:
        """Pusher raising must not leak the zapi session — the ``finally``
        clause has to fire."""
        cfg = _zabbix_config(tmp_path)
        zapi = MagicMock()
        pusher = MagicMock()
        pusher.push_snapshot.side_effect = RuntimeError("boom")
        with (
            patch("zabbix_automap.main.ZabbixAPI", return_value=zapi),
            patch("zabbix_automap.main.MetricsPusher", return_value=pusher),
        ):
            result = runner.invoke(app, ["metrics", "--config", str(cfg), "--snapshot"])

        assert result.exit_code != 0
        zapi.logout.assert_called_once()


# ---------------------------------------------------------------------------- #
# doctor                                                                       #
# ---------------------------------------------------------------------------- #


class TestDoctorCommand:
    def test_help_lists_command(self) -> None:
        result = runner.invoke(app, ["doctor", "--help"])
        assert result.exit_code == 0
        assert "fixture" in result.output.lower()
        assert "--json" in result.output

    def test_missing_fixture_exits_with_clear_error(self, tmp_path: Path) -> None:
        bad = tmp_path / "nope.yaml"
        result = runner.invoke(app, ["doctor", str(bad)])
        assert result.exit_code == 1
        assert "Fixture not found" in result.output

    def test_smoke_text_output_on_real_fixture(self) -> None:
        """A real canonical fixture must run cleanly through `explain_fixture`
        + `diagnose` + `format_doctor_text`. Pins that the wiring isn't
        broken without asserting the diagnostic content (covered by unit
        tests of `diagnose`)."""
        if not _FIXTURE.exists():
            pytest.skip(f"fixture {_FIXTURE} missing")
        result = runner.invoke(app, ["doctor", str(_FIXTURE)])
        assert result.exit_code == 0, result.output
        assert result.output  # non-empty diagnostic text

    def test_smoke_json_output_is_valid_json(self) -> None:
        if not _FIXTURE.exists():
            pytest.skip(f"fixture {_FIXTURE} missing")
        import json

        result = runner.invoke(app, ["doctor", str(_FIXTURE), "--json"])
        assert result.exit_code == 0, result.output
        json.loads(result.output)

    def test_explain_fixture_value_error_surfaces_as_doctor_error(self) -> None:
        """``explain_fixture`` raising ``ValueError`` (e.g. fixture has no
        ``topology_spec``) is caught and re-emitted as ``doctor error: ...``
        with exit code 1 — not a stack trace."""
        if not _FIXTURE.exists():
            pytest.skip(f"fixture {_FIXTURE} missing")
        with patch(
            "zabbix_automap.main.explain_fixture",
            side_effect=ValueError("missing topology_spec"),
        ):
            result = runner.invoke(app, ["doctor", str(_FIXTURE)])
        assert result.exit_code == 1
        assert "doctor error" in result.output or "doctor error" in (result.stderr or "")


# ---------------------------------------------------------------------------- #
# sensitivity                                                                  #
# ---------------------------------------------------------------------------- #


class TestSensitivityCommand:
    def test_help_lists_command(self) -> None:
        result = runner.invoke(app, ["sensitivity", "--help"])
        assert result.exit_code == 0
        assert "perturbation-pct" in result.output
        assert "--json" in result.output

    def test_missing_fixture_exits_with_clear_error(self, tmp_path: Path) -> None:
        bad = tmp_path / "nope.yaml"
        result = runner.invoke(app, ["sensitivity", str(bad)])
        assert result.exit_code == 1
        assert "Fixture not found" in result.output

    def test_smoke_text_output_on_real_fixture(self) -> None:
        """Full sweep through `run_sensitivity_sweep` with a tiny perturbation
        on the canonical fixture. Smoke-pins the CLI-to-observability glue."""
        if not _FIXTURE.exists():
            pytest.skip(f"fixture {_FIXTURE} missing")
        result = runner.invoke(app, ["sensitivity", str(_FIXTURE), "--perturbation-pct", "0.1"])
        assert result.exit_code == 0, result.output
        assert result.output

    def test_smoke_json_output_is_valid_json(self) -> None:
        if not _FIXTURE.exists():
            pytest.skip(f"fixture {_FIXTURE} missing")
        import json

        result = runner.invoke(
            app, ["sensitivity", str(_FIXTURE), "--perturbation-pct", "0.1", "--json"]
        )
        assert result.exit_code == 0, result.output
        json.loads(result.output)

    def test_run_sensitivity_sweep_value_error_surfaces_as_cli_error(self) -> None:
        """A ``ValueError`` from ``run_sensitivity_sweep`` (e.g. perturbation
        out of range) maps to ``sensitivity error: ...`` with exit 1."""
        if not _FIXTURE.exists():
            pytest.skip(f"fixture {_FIXTURE} missing")
        with patch(
            "zabbix_automap.main.run_sensitivity_sweep",
            side_effect=ValueError("perturbation_pct must be in (0, 1]"),
        ):
            result = runner.invoke(app, ["sensitivity", str(_FIXTURE)])
        assert result.exit_code == 1
        assert "sensitivity error" in result.output or "sensitivity error" in (result.stderr or "")


class TestExplainErrorPaths:
    """The `explain` command had partial coverage via test_main_explain_pareto;
    pin the missing-fixture and ValueError branches here to close the gap."""

    def test_missing_fixture_exits_with_clear_error(self, tmp_path: Path) -> None:
        bad = tmp_path / "nope.yaml"
        result = runner.invoke(app, ["explain", str(bad)])
        assert result.exit_code == 1
        assert "Fixture not found" in result.output

    def test_explain_fixture_value_error_surfaces_as_explain_error(self) -> None:
        if not _FIXTURE.exists():
            pytest.skip(f"fixture {_FIXTURE} missing")
        with patch(
            "zabbix_automap.main.explain_fixture",
            side_effect=ValueError("bad fixture"),
        ):
            result = runner.invoke(app, ["explain", str(_FIXTURE)])
        assert result.exit_code == 1
        assert "explain error" in result.output or "explain error" in (result.stderr or "")

    def test_what_if_unknown_field_rejected(self) -> None:
        """``--what-if`` parse: unknown ScoreWeights field exits with code 1
        and a clear message — caught before any pipeline run."""
        if not _FIXTURE.exists():
            pytest.skip(f"fixture {_FIXTURE} missing")
        result = runner.invoke(app, ["explain", str(_FIXTURE), "--what-if", "no_such_weight=42"])
        assert result.exit_code == 1
        assert "unknown weight field" in result.output or "unknown weight field" in (
            result.stderr or ""
        )

    def test_what_if_missing_equals_rejected(self) -> None:
        if not _FIXTURE.exists():
            pytest.skip(f"fixture {_FIXTURE} missing")
        result = runner.invoke(app, ["explain", str(_FIXTURE), "--what-if", "aspect_penalty"])
        assert result.exit_code == 1
        assert "expected key=value" in result.output or "expected key=value" in (
            result.stderr or ""
        )

    def test_what_if_non_float_value_rejected(self) -> None:
        if not _FIXTURE.exists():
            pytest.skip(f"fixture {_FIXTURE} missing")
        result = runner.invoke(
            app, ["explain", str(_FIXTURE), "--what-if", "aspect_penalty=not_a_number"]
        )
        assert result.exit_code == 1
        assert "cannot parse" in result.output or "cannot parse" in (result.stderr or "")

    def test_what_if_valid_override_runs_successfully(self) -> None:
        """Valid ``--what-if`` override is parsed into a ScoreWeights dataclass
        and runs the explain pipeline. Asserts on exit code only — the actual
        scoring math is covered by observability/explain unit tests."""
        if not _FIXTURE.exists():
            pytest.skip(f"fixture {_FIXTURE} missing")
        result = runner.invoke(
            app, ["explain", str(_FIXTURE), "--what-if", "aspect_penalty=200000"]
        )
        assert result.exit_code == 0, result.output

    def test_map_filter_narrows_output(self) -> None:
        """``--map <substring>`` invokes ``_filter_explain_by_map`` to keep
        only matching maps in the output."""
        if not _FIXTURE.exists():
            pytest.skip(f"fixture {_FIXTURE} missing")
        result = runner.invoke(app, ["explain", str(_FIXTURE), "--map", "global", "--json"])
        assert result.exit_code == 0, result.output
        import json

        parsed = json.loads(result.output)
        # Every entry in ``maps`` should match the substring filter.
        for m in parsed.get("maps", []):
            assert "global" in m["map_name"]


# ---------------------------------------------------------------------------- #
# calibrate                                                                    #
# ---------------------------------------------------------------------------- #


class TestCalibrateCommand:
    def test_help_lists_command(self) -> None:
        result = runner.invoke(app, ["calibrate", "--help"])
        assert result.exit_code == 0
        assert "strategy" in result.output.lower()
        assert "budget" in result.output.lower()

    def test_unknown_strategy_exits_with_code_2(self) -> None:
        """Strategy gate runs *before* any optimization — this is the cheap
        failure path. Uses a tmp fixtures dir to avoid loading the canonical
        set just to be rejected."""
        result = runner.invoke(
            app,
            ["calibrate", "--strategy", "no-such-strategy", "--budget", "1"],
        )
        assert result.exit_code == 2
        assert "no-such-strategy" in result.output or "strategy" in result.output.lower()

    def test_smoke_random_strategy_budget_1(self, tmp_path: Path) -> None:
        """A budget=1 random run finishes in seconds; pin that the wiring
        across `_resolve_strategy → load_search_space → load_fixtures →
        make_evaluator → CalibrationRunner.run` actually completes and
        emits a JSON report. Asserts on the report file rather than stdout
        because the optimizer's own logging isn't part of the CLI contract."""
        # Use the real shipped fixtures dir so the evaluator has actual specs.
        fixtures_dir = Path("tests/integration/fixtures")
        if not fixtures_dir.exists():
            pytest.skip("fixtures dir not present")

        report_path = tmp_path / "report.json"
        result = runner.invoke(
            app,
            [
                "calibrate",
                "--strategy",
                "random",
                "--budget",
                "1",
                "--fixtures",
                str(fixtures_dir),
                "--output",
                str(report_path),
                "--seed",
                "0",
            ],
        )
        assert result.exit_code == 0, result.output
        assert report_path.exists(), "calibrate must write the configured --output"

    def test_invalid_yaml_in_config_exits_with_clear_error(self, tmp_path: Path) -> None:
        """``_load_app_config`` is the gateway for every command that takes a
        ``--config``; broken YAML must surface a friendly error before any
        Pydantic validation or zapi call."""
        cfg = tmp_path / "broken.yaml"
        cfg.write_text("source: [unclosed", encoding="utf-8")
        with patch("zabbix_automap.main.ZabbixAPI") as zapi_cls:
            result = runner.invoke(app, ["metrics", "--config", str(cfg), "--snapshot"])
        assert result.exit_code == 1
        # _load_app_config emits "Invalid YAML in <path>: <exc>"
        assert "Invalid YAML" in result.output or "Invalid YAML" in (result.stderr or "")
        zapi_cls.assert_not_called()

    def test_invalid_config_schema_exits_with_clear_error(self, tmp_path: Path) -> None:
        """Pydantic-side rejection (valid YAML, invalid AppConfig shape) takes
        the second branch in ``_load_app_config``."""
        cfg = tmp_path / "bad.yaml"
        cfg.write_text("source:\n  type: not_a_real_source\n", encoding="utf-8")
        with patch("zabbix_automap.main.ZabbixAPI") as zapi_cls:
            result = runner.invoke(app, ["metrics", "--config", str(cfg), "--snapshot"])
        assert result.exit_code == 1
        assert "Invalid config" in result.output or "Invalid config" in (result.stderr or "")
        zapi_cls.assert_not_called()

    def test_validate_top_n_warning_path(self, tmp_path: Path) -> None:
        """``--validate-top-n > 0`` is reserved-for-future and emits a
        WARNING via stderr without affecting the report."""
        fixtures_dir = Path("tests/integration/fixtures")
        if not fixtures_dir.exists():
            pytest.skip("fixtures dir not present")

        report_path = tmp_path / "r.json"
        result = runner.invoke(
            app,
            [
                "calibrate",
                "--strategy",
                "random",
                "--budget",
                "1",
                "--fixtures",
                str(fixtures_dir),
                "--output",
                str(report_path),
                "--validate-top-n",
                "1",
                "--seed",
                "0",
            ],
        )
        assert result.exit_code == 0, result.output
        assert "validate-top-n" in result.output or "validate-top-n" in (result.stderr or "")
