#!/usr/bin/env python3
"""
One-time developer script: export standard Zabbix templates, transform for
synthetic use (agent items -> trapper), write YAML files to this directory.

Prerequisites: Docker stack must be running (scripts/stack up).

Usage:
    python src/zabbix_automap/generator/templates/export_templates.py \
        --config config.local.yaml

Transformation applied:
  - Items/discovery rules whose type is ZABBIX_ACTIVE, ZABBIX_PASSIVE,
    ZABBIX_AGENT, or absent (implicit passive agent) are converted to TRAP.
  - Template name gets " - Synthetic" appended so it doesn't clash with the
    built-in original.
"""
# pylint: disable=duplicate-code  # standalone script; login pattern mirrors main.py by design

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml
from zabbix_utils import ZabbixAPI

from zabbix_automap.config.app import AppConfig

ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "src"))

_TEMPLATES: dict[str, str] = {
    "Linux by Zabbix agent": "linux_synthetic.yaml",
    "Windows by Zabbix agent": "windows_synthetic.yaml",
}

# Match explicit agent-type lines (older Zabbix YAML format)
_AGENT_TYPE_RE = re.compile(
    r"^(\s+type:\s*)(ZABBIX_ACTIVE|ZABBIX_PASSIVE|ZABBIX_AGENT)\b",
    re.MULTILINE,
)


def _inject_trap_if_missing(yaml_text: str, item_indent: str) -> str:
    """
    For each item/rule block at *item_indent* that lacks a ``type:`` line,
    inject ``<item_indent>  type: TRAP`` right after the name: line.

    In Zabbix 7.x YAML exports, passive-agent items have NO ``type:`` field
    (it is the implicit default).  This function makes the type explicit so
    that importing the template into a Zabbix instance registers items as
    Trapper rather than Zabbix Agent.
    """
    type_indent = item_indent + "  "
    pattern = re.compile(
        r"(?m)^(?P<leader>" + re.escape(item_indent) + r"- )uuid: (?P<uuid>[^\n]+)\n"
        r"(?P<rest>(?:(?!" + re.escape(item_indent) + r"-)(?!$)[^\n]*\n)*)",
    )

    def _sub(m: re.Match[str]) -> str:
        full = m.group(0)
        if f"{type_indent}type:" in full:
            return full
        rest = m.group("rest")
        name_match = re.search(
            r"^" + re.escape(type_indent) + r"name: [^\n]+\n",
            rest,
            re.MULTILINE,
        )
        if name_match:
            pos = m.start("rest") - m.start() + name_match.end()
            return full[:pos] + f"{type_indent}type: TRAP\n" + full[pos:]
        # Fallback: inject at start of rest block
        pos = m.start("rest") - m.start()
        return full[:pos] + f"{type_indent}type: TRAP\n" + full[pos:]

    return pattern.sub(_sub, yaml_text)


def _transform(yaml_text: str, source_name: str) -> str:
    """
    1. Replace explicit ZABBIX_ACTIVE/PASSIVE/AGENT type declarations → TRAP.
    2. For items/discovery rules without any type: field (Zabbix 7 implicit
       passive-agent default), inject ``type: TRAP``.
    3. Rename the template so it doesn't conflict with the built-in original.
    """
    # Step 1: handle explicit agent-type declarations (older Zabbix format)
    result = _AGENT_TYPE_RE.sub(r"\g<1>TRAP", yaml_text)

    # Step 2: inject TRAP for items missing a type (Zabbix 7.x format).
    # Top-level items/discovery rules under a template use 8-space indent.
    result = _inject_trap_if_missing(result, "        ")
    # Item prototypes inside discovery rules are at 12-space indent.
    result = _inject_trap_if_missing(result, "            ")

    # Step 3: rename template to avoid clashing with the built-in original.
    result = result.replace(source_name, f"{source_name} - Synthetic")
    return result


def main() -> None:
    """CLI entry point: export and synthetic-rewrite the configured Zabbix templates."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config.local.yaml")
    args = parser.parse_args()

    config_data = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    cfg = AppConfig.model_validate(config_data)
    if cfg.source.zabbix is None:
        raise SystemExit("source.type='zabbix' requires a source.zabbix block")
    zbx_cfg = cfg.source.zabbix
    zapi = ZabbixAPI(url=zbx_cfg.url)
    if zbx_cfg.api_token:
        zapi.login(token=zbx_cfg.api_token)
    elif zbx_cfg.user and zbx_cfg.password:
        zapi.login(user=zbx_cfg.user, password=zbx_cfg.password)
    else:
        raise SystemExit("source.zabbix requires api_token or both user and password")

    out_dir = Path(__file__).parent
    try:
        for template_name, filename in _TEMPLATES.items():
            found: list[dict[str, str]] = zapi.template.get(
                filter={"host": template_name}, output=["templateid"]
            )
            if not found:
                print(
                    f"WARNING: template {template_name!r} not found — skipping",
                    file=sys.stderr,
                )
                continue
            templateid = found[0]["templateid"]
            yaml_text: str = zapi.configuration.export(
                format="yaml",
                options={"templates": [templateid]},
            )
            transformed = _transform(yaml_text, template_name)
            out_path = out_dir / filename
            out_path.write_text(transformed, encoding="utf-8")
            print(f"Written: {out_path.relative_to(ROOT)}")
    finally:
        zapi.logout()


if __name__ == "__main__":
    main()
