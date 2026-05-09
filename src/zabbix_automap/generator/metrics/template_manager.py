"""Import the bundled synthetic Zabbix templates and resolve their template IDs."""

from __future__ import annotations

import logging
from pathlib import Path

from zabbix_utils import ZabbixAPI

logger = logging.getLogger(__name__)

_TEMPLATE_DIR = Path(__file__).parent.parent / "templates"

_TEMPLATES: dict[str, tuple[str, Path]] = {
    "linux": (
        "Linux by Zabbix agent - Synthetic",
        _TEMPLATE_DIR / "linux_synthetic.yaml",
    ),
    "windows": (
        "Windows by Zabbix agent - Synthetic",
        _TEMPLATE_DIR / "windows_synthetic.yaml",
    ),
    "snmp": (
        "MikroTik by SNMP - Synthetic",
        _TEMPLATE_DIR / "snmp_synthetic.yaml",
    ),
}

_IMPORT_RULES = {
    "templates": {"createMissing": True, "updateExisting": True},
    "items": {"createMissing": True, "updateExisting": True},
    "discoveryRules": {"createMissing": True, "updateExisting": True},
    "triggers": {"createMissing": True, "updateExisting": True},
    "graphs": {"createMissing": True, "updateExisting": True},
}


class TemplateManager:
    """Idempotently import the synthetic templates and return their IDs by OS type."""

    def __init__(self, zapi: ZabbixAPI) -> None:
        self._zapi = zapi

    def ensure_templates(self) -> dict[str, str]:
        """Import synthetic templates if missing. Returns {os_type: templateid}."""
        result: dict[str, str] = {}
        for os_type, (template_name, yaml_path) in _TEMPLATES.items():
            existing: list[dict[str, str]] = self._zapi.template.get(
                filter={"host": template_name}, output=["templateid"]
            )
            if not existing:
                self._import(yaml_path)
                existing = self._zapi.template.get(
                    filter={"host": template_name}, output=["templateid"]
                )
            result[os_type] = existing[0]["templateid"]
            logger.info("Template %r -> templateid=%s", template_name, result[os_type])
        return result

    def _import(self, yaml_path: Path) -> None:
        yaml_text = yaml_path.read_text(encoding="utf-8")
        # "import" is a Python keyword; use getattr to call the API method
        getattr(self._zapi.configuration, "import")(
            format="yaml",
            source=yaml_text,
            rules=_IMPORT_RULES,
        )
        logger.info("Imported template from %s", yaml_path.name)
