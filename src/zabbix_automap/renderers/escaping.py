"""Escaping helpers for Zabbix macros and item keys.

Zabbix expression macros like {?last(/host/key)} have specific quoting rules:
- Hostnames with whitespace must be wrapped in double quotes
- Embedded quotes/slashes/backslashes need escaping

These helpers prevent label-injection bugs when host names or keys contain
special characters.
"""

from __future__ import annotations


def escape_for_macro(text: str) -> str:
    """Escape a hostname or key for use in Zabbix expression macros."""
    if any(c in text for c in (" ", "\t")):
        escaped = text.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return text.replace('"', '\\"').replace("/", "\\/")


def format_last_macro(technical_host: str, key: str) -> str:
    """Build a {?last(/host/key)} expression macro for Zabbix sysmap labels."""
    return f"{{?last(/{escape_for_macro(technical_host)}/{key})}}"
