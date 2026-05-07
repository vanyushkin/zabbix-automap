"""RenderPolicy primitives — matchers, label templating, and policy.

Phase 7 of the topology refactor: visual rules that map abstract
HierarchyNode/TopologyLink elements to renderer-agnostic visual hints.
"""

from zabbix_automap.render_policy.defaults import default_render_policy
from zabbix_automap.render_policy.matchers import ElementMatcher, LinkMatcher
from zabbix_automap.render_policy.policy import RenderPolicy
from zabbix_automap.render_policy.templating import render_label

__all__ = [
    "ElementMatcher",
    "LinkMatcher",
    "RenderPolicy",
    "default_render_policy",
    "render_label",
]
