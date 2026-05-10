"""Tests for ``generator/templates/export_templates.py``.

This is an offline operator tool: pull built-in Zabbix templates, rewrite
agent-style items into trapper items, save the result as YAML next to the
generator. Without it the synthetic-metrics pipeline has no per-OS template
to attach to generated hosts, so the trap-based metric flow can't even
start. Covering it gives us regression protection for the rewrite logic
(easy to break when Zabbix YAML export format shifts) and pins the
``main()`` orchestration so a missing template name or a misconfigured
auth field surfaces as a unit test failure rather than a stack trace at
the operator's terminal.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from zabbix_automap.generator.templates import export_templates as et

# ---------------------------------------------------------------------------- #
# Pure rewrite logic                                                           #
# ---------------------------------------------------------------------------- #


class TestExplicitAgentTypeReplacement:
    """The first pass rewrites explicit ``type: ZABBIX_*`` declarations.

    These are the older Zabbix YAML format where every item carries an explicit
    type field — the regex flips ACTIVE/PASSIVE/AGENT to TRAP in place.
    """

    def test_zabbix_active_replaced(self) -> None:
        text = "        - uuid: x\n          type: ZABBIX_ACTIVE\n"
        out = et._transform(text, "Linux by Zabbix agent")
        assert "type: TRAP" in out
        assert "ZABBIX_ACTIVE" not in out

    def test_zabbix_passive_replaced(self) -> None:
        text = "        - uuid: x\n          type: ZABBIX_PASSIVE\n"
        out = et._transform(text, "Linux by Zabbix agent")
        assert "type: TRAP" in out
        assert "ZABBIX_PASSIVE" not in out

    def test_zabbix_agent_replaced(self) -> None:
        text = "        - uuid: x\n          type: ZABBIX_AGENT\n"
        out = et._transform(text, "Linux by Zabbix agent")
        assert "type: TRAP" in out

    def test_unrelated_types_left_alone(self) -> None:
        """``type: TRAP`` and ``type: SNMP_AGENT`` must not be touched —
        the regex only matches the three ZABBIX_* agent variants."""
        text = (
            "        - uuid: x\n          type: TRAP\n"
            "        - uuid: y\n          type: SNMP_AGENT\n"
        )
        out = et._transform(text, "Linux by Zabbix agent")
        assert out.count("type: TRAP") == 1
        assert "type: SNMP_AGENT" in out


class TestImplicitTrapInjection:
    """Zabbix 7.x exports omit ``type:`` entirely for passive-agent items —
    the second pass injects ``type: TRAP`` after the ``name:`` line so the
    import re-registers them as trappers."""

    def test_injects_after_name_when_type_absent(self) -> None:
        text = (
            "        - uuid: abc\n          name: cpu.idle\n          key: system.cpu.util[,idle]\n"
        )
        out = et._inject_trap_if_missing(text, "        ")
        # Order: uuid → name → injected type → key
        assert "name: cpu.idle\n          type: TRAP\n          key:" in out

    def test_does_not_inject_when_type_already_present(self) -> None:
        """An item with any ``type:`` field is left untouched, even if it's
        already TRAP (no double-inject)."""
        text = (
            "        - uuid: abc\n"
            "          name: cpu.idle\n"
            "          type: TRAP\n"
            "          key: x\n"
        )
        out = et._inject_trap_if_missing(text, "        ")
        assert out.count("type: TRAP") == 1

    def test_injects_for_item_prototype_indent_12(self) -> None:
        """Item prototypes inside discovery rules sit at 12-space indent;
        ``_transform`` calls the helper twice (8 and 12) to cover both
        levels."""
        text = (
            "            - uuid: p\n"
            "              name: vfs.fs.size\n"
            "              key: vfs.fs.size[/]\n"
        )
        out = et._inject_trap_if_missing(text, "            ")
        assert "name: vfs.fs.size\n              type: TRAP" in out

    def test_does_not_touch_outer_indent_when_inner_called(self) -> None:
        """Calling the 12-space pass on text with 8-space items must not
        mangle them."""
        text = "        - uuid: x\n          name: outer\n          key: k\n"
        # Call only the 12-indent pass — the 8-indent item must remain
        # untouched because the leader pattern doesn't match.
        out = et._inject_trap_if_missing(text, "            ")
        assert out == text


class TestTransformOrchestration:
    def test_renames_template_to_synthetic(self) -> None:
        text = "name: Linux by Zabbix agent\n"
        out = et._transform(text, "Linux by Zabbix agent")
        assert "Linux by Zabbix agent - Synthetic" in out

    def test_renames_only_the_passed_source_name(self) -> None:
        """A template named ``Windows by Zabbix agent`` should not get
        rewritten when we pass ``Linux by Zabbix agent``."""
        text = "name: Windows by Zabbix agent\n"
        out = et._transform(text, "Linux by Zabbix agent")
        assert "Synthetic" not in out
        assert out == text

    def test_combines_explicit_and_implicit_passes(self) -> None:
        text = (
            "name: Linux by Zabbix agent\n"
            "        - uuid: a\n"
            "          name: explicit\n"
            "          type: ZABBIX_PASSIVE\n"
            "        - uuid: b\n"
            "          name: implicit\n"
            "          key: x\n"
        )
        out = et._transform(text, "Linux by Zabbix agent")
        assert "Linux by Zabbix agent - Synthetic" in out
        # explicit converted, implicit injected — both should now have TRAP.
        assert out.count("type: TRAP") == 2
        assert "ZABBIX_PASSIVE" not in out


# ---------------------------------------------------------------------------- #
# CLI orchestration (`main`)                                                   #
# ---------------------------------------------------------------------------- #


def _write_config(tmp_path: Path, *, with_token: bool = True) -> Path:
    body = (
        "source:\n  type: zabbix\n  zabbix:\n    url: http://x\n"
        f"    api_token: {'tok' if with_token else ''}\n"
        "renderer:\n  type: zabbix_sysmap\n  automap_name_prefix: x-\n"
        "  automap_description_marker: '[x]'\n"
        "topology: {rules: []}\n"
        "render_policy: {}\n"
        "output:\n  unscoped_map: true\n  admin_overview: false\n"
        "  per_client_maps: false\n"
    )
    cfg = tmp_path / "config.yaml"
    cfg.write_text(body, encoding="utf-8")
    return cfg


def _setup_zapi_with_templates(found_for: dict[str, str], export_yaml: str) -> MagicMock:
    """Build a zapi mock whose ``template.get`` returns hits for ``found_for``
    keys and whose ``configuration.export`` returns ``export_yaml``."""
    zapi = MagicMock()

    def _template_get(**kwargs: object) -> list[dict[str, str]]:
        # zabbix-utils calls ``zapi.template.get(filter={"host": ...}, output=[...])``;
        # we read the host name out of the kwargs without naming a ``filter``
        # parameter so we don't shadow the builtin.
        host_filter = kwargs["filter"]
        assert isinstance(host_filter, dict)
        host = host_filter["host"]
        return [{"templateid": found_for[host]}] if host in found_for else []

    zapi.template.get.side_effect = _template_get
    zapi.configuration.export.return_value = export_yaml
    return zapi


def _redirect_module_paths(monkeypatch: pytest.MonkeyPatch, out_dir: Path) -> None:
    """Point ``__file__`` and ``ROOT`` at the tmp dir so ``main()`` writes there
    and ``Path.relative_to(ROOT)`` resolves cleanly for the print statement."""
    monkeypatch.setattr(et, "__file__", str(out_dir / "export_templates.py"))
    monkeypatch.setattr(et, "ROOT", out_dir)


def test_main_writes_transformed_yaml_per_template(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every template in ``_TEMPLATES`` that exists in Zabbix gets rewritten
    and saved next to the module."""
    cfg_path = _write_config(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    monkeypatch.setattr(et, "_TEMPLATES", {"Linux by Zabbix agent": "linux_synthetic.yaml"})
    _redirect_module_paths(monkeypatch, out_dir)

    yaml_text = (
        "name: Linux by Zabbix agent\n"
        "        - uuid: a\n"
        "          name: cpu\n"
        "          type: ZABBIX_PASSIVE\n"
    )
    zapi = _setup_zapi_with_templates({"Linux by Zabbix agent": "10001"}, yaml_text)
    with (
        patch.object(et, "ZabbixAPI", return_value=zapi),
        patch("sys.argv", ["export_templates.py", "--config", str(cfg_path)]),
    ):
        et.main()

    written = (out_dir / "linux_synthetic.yaml").read_text(encoding="utf-8")
    assert "Linux by Zabbix agent - Synthetic" in written
    assert "type: TRAP" in written
    assert "ZABBIX_PASSIVE" not in written
    zapi.logout.assert_called_once()


def test_main_skips_missing_template_with_warning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Templates not found in Zabbix produce a stderr warning and the rest
    of the loop continues."""
    cfg_path = _write_config(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    monkeypatch.setattr(
        et,
        "_TEMPLATES",
        {
            "Missing": "missing.yaml",
            "Linux by Zabbix agent": "linux_synthetic.yaml",
        },
    )
    _redirect_module_paths(monkeypatch, out_dir)

    zapi = _setup_zapi_with_templates(
        {"Linux by Zabbix agent": "10001"},  # 'Missing' absent
        "name: Linux by Zabbix agent\n",
    )
    with (
        patch.object(et, "ZabbixAPI", return_value=zapi),
        patch("sys.argv", ["export_templates.py", "--config", str(cfg_path)]),
    ):
        et.main()

    captured = capsys.readouterr()
    assert "Missing" in captured.err
    assert "skipping" in captured.err
    assert (out_dir / "linux_synthetic.yaml").exists()
    assert not (out_dir / "missing.yaml").exists()


def test_main_logs_in_with_token_when_present(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Token auth wins over user/password (the project's token-first rule)."""
    cfg_path = _write_config(tmp_path, with_token=True)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    monkeypatch.setattr(et, "_TEMPLATES", {})
    _redirect_module_paths(monkeypatch, out_dir)

    zapi = MagicMock()
    with (
        patch.object(et, "ZabbixAPI", return_value=zapi),
        patch("sys.argv", ["export_templates.py", "--config", str(cfg_path)]),
    ):
        et.main()

    zapi.login.assert_called_once_with(token="tok")


def test_main_raises_when_neither_token_nor_user_password(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No token AND no user/password is a config error."""
    cfg_path = _write_config(tmp_path, with_token=False)
    monkeypatch.setattr(et, "_TEMPLATES", {})

    zapi = MagicMock()
    with (
        patch.object(et, "ZabbixAPI", return_value=zapi),
        patch("sys.argv", ["export_templates.py", "--config", str(cfg_path)]),
        pytest.raises(SystemExit, match="api_token or both user and password"),
    ):
        et.main()


def test_main_logs_in_with_user_password_when_token_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Falling back to user/password is the secondary auth path — covered
    when api_token is empty but user+password are set."""
    body = (
        "source:\n  type: zabbix\n  zabbix:\n    url: http://x\n"
        "    user: admin\n    password: zabbix\n"
        "renderer:\n  type: zabbix_sysmap\n  automap_name_prefix: x-\n"
        "  automap_description_marker: '[x]'\n"
        "topology: {rules: []}\n"
        "render_policy: {}\n"
        "output:\n  unscoped_map: true\n  admin_overview: false\n"
        "  per_client_maps: false\n"
    )
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(body, encoding="utf-8")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    monkeypatch.setattr(et, "_TEMPLATES", {})
    _redirect_module_paths(monkeypatch, out_dir)

    zapi = MagicMock()
    with (
        patch.object(et, "ZabbixAPI", return_value=zapi),
        patch("sys.argv", ["export_templates.py", "--config", str(cfg_path)]),
    ):
        et.main()

    zapi.login.assert_called_once_with(user="admin", password="zabbix")


def test_main_rejects_config_missing_zabbix_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``source.type=zabbix`` without a populated ``source.zabbix`` block is
    rejected by ``AppConfig`` at load time, before any zapi login attempt."""
    from pydantic import ValidationError

    body = (
        "source:\n  type: zabbix\n"
        "renderer:\n  type: zabbix_sysmap\n  automap_name_prefix: x-\n"
        "  automap_description_marker: '[x]'\n"
        "topology: {rules: []}\n"
        "render_policy: {}\n"
        "output:\n  unscoped_map: true\n  admin_overview: false\n"
        "  per_client_maps: false\n"
    )
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(body, encoding="utf-8")
    monkeypatch.setattr(et, "_TEMPLATES", {})

    with (
        patch.object(et, "ZabbixAPI") as zapi_cls,
        patch("sys.argv", ["export_templates.py", "--config", str(cfg_path)]),
        pytest.raises(ValidationError, match="source.zabbix"),
    ):
        et.main()

    zapi_cls.assert_not_called()
