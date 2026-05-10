"""FixtureSpec + YAML loader."""

from __future__ import annotations

from pathlib import Path

import pytest

from zabbix_automap.calibration.fixture import FixtureSpec, load_fixtures


def test_fixture_spec_name_derived_from_yaml_stem(tmp_path: Path) -> None:
    yaml = tmp_path / "my_fixture.yaml"
    yaml.write_text("source:\n  type: zabbix\n", encoding="utf-8")
    spec = FixtureSpec.from_path(yaml)
    assert spec.name == "my_fixture"
    assert spec.yaml_path == yaml


def test_load_fixtures_scans_directory(tmp_path: Path) -> None:
    (tmp_path / "a.yaml").write_text("source:\n  type: zabbix\n", encoding="utf-8")
    (tmp_path / "b.yaml").write_text("source:\n  type: zabbix\n", encoding="utf-8")
    (tmp_path / "ignored.txt").write_text("not yaml", encoding="utf-8")
    fixtures = load_fixtures(tmp_path)
    assert {f.name for f in fixtures} == {"a", "b"}


def test_load_fixtures_sorts_alphabetically(tmp_path: Path) -> None:
    (tmp_path / "c.yaml").write_text("source:\n  type: zabbix\n", encoding="utf-8")
    (tmp_path / "a.yaml").write_text("source:\n  type: zabbix\n", encoding="utf-8")
    (tmp_path / "b.yaml").write_text("source:\n  type: zabbix\n", encoding="utf-8")
    fixtures = load_fixtures(tmp_path)
    assert [f.name for f in fixtures] == ["a", "b", "c"]


def test_load_fixtures_missing_dir_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="missing_dir"):
        load_fixtures(tmp_path / "missing_dir")


def test_load_fixtures_empty_dir_raises(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no .yaml fixtures"):
        load_fixtures(tmp_path)
