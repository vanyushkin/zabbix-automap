"""Safe label-template rendering using string.Template.

Templates use ${var} placeholders. Unknown placeholders pass through
literally via Template.safe_substitute. NO eval, NO exec, NO Jinja —
this is the entire rendering surface for labels in RenderPolicy.
"""

from __future__ import annotations

from string import Template
from typing import Any


def render_label(template: str, context: dict[str, Any]) -> str:
    """Render a label template with ``${var}`` substitution.

    None and empty-string values are coerced to ``""`` so missing fields
    do not leak literal ``"None"`` into rendered labels. Unknown
    placeholders pass through unchanged.
    """
    str_context: dict[str, str] = {}
    for key, value in context.items():
        if value is None or value == "":
            str_context[key] = ""
            continue
        str_context[key] = str(value)
    return Template(template).safe_substitute(str_context)
