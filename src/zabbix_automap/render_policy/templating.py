"""Safe label-template rendering using string.Template.

Templates use ${var} placeholders. Unknown placeholders pass through
literally via Template.safe_substitute. NO eval, NO exec, NO Jinja —
this is the entire rendering surface for labels in RenderPolicy.
"""

from __future__ import annotations

from string import Template
from typing import Any


def render_label(template: str, context: dict[str, Any]) -> str:
    """Render a label template with ${var} substitution.

    Unknown placeholders pass through unchanged (safe_substitute).
    Values are coerced to str.
    """
    str_context = {k: str(v) for k, v in context.items()}
    return Template(template).safe_substitute(str_context)
