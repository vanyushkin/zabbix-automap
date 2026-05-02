from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from zabbix_automap.generator.metrics.template_manager import TemplateManager


def _make_zapi() -> MagicMock:
    zapi = MagicMock()
    return zapi


class TestTemplateManagerEnsureTemplates:
    def test_returns_template_ids_for_all_os_types(self) -> None:
        zapi = _make_zapi()
        zapi.template.get.side_effect = [
            [{"templateid": "101"}],  # linux found
            [{"templateid": "102"}],  # windows found
            [{"templateid": "103"}],  # snmp found
        ]
        tm = TemplateManager(zapi)
        result = tm.ensure_templates()
        assert result == {"linux": "101", "windows": "102", "snmp": "103"}

    def test_imports_template_when_not_found(self) -> None:
        zapi = _make_zapi()
        # First call: not found; second call (after import): found
        zapi.template.get.side_effect = [
            [],  # linux not found
            [{"templateid": "101"}],  # linux found after import
            [{"templateid": "102"}],  # windows found on first check
            [{"templateid": "103"}],  # snmp found on first check
        ]
        dummy_yaml = "zabbix_export:\n  version: '7.0'\n  templates: []\n"
        with patch.object(Path, "read_text", return_value=dummy_yaml):
            tm = TemplateManager(zapi)
            result = tm.ensure_templates()
        assert result["linux"] == "101"
        assert result["windows"] == "102"
        assert result["snmp"] == "103"
        assert getattr(zapi.configuration, "import").called

    def test_does_not_import_when_template_exists(self) -> None:
        zapi = _make_zapi()
        zapi.template.get.side_effect = [
            [{"templateid": "101"}],
            [{"templateid": "102"}],
            [{"templateid": "103"}],
        ]
        tm = TemplateManager(zapi)
        tm.ensure_templates()
        assert not getattr(zapi.configuration, "import").called
