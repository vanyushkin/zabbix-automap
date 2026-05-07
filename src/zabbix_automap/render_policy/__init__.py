"""RenderPolicy primitives — matchers and label templating.

Phase 7 of the topology refactor: visual rules that map abstract
HierarchyNode/TopologyLink elements to renderer-agnostic visual hints.
"""

from zabbix_automap.render_policy.matchers import ElementMatcher, LinkMatcher
from zabbix_automap.render_policy.templating import render_label

__all__ = [
    "ElementMatcher",
    "LinkMatcher",
    "render_label",
]
