"""Vulture whitelist — names that look unused but are intentional.

Use this file ONLY for Protocol methods that vulture thinks are unused
because Protocols are duck-typed (no concrete callers in the static graph).

DO NOT add real dead code here. If something is genuinely unused, delete it.
"""

# Add Protocol method names here as they are introduced. Format:
#   _.method_name  # noqa: vulture-comment-not-suppression  (this comment is
#                                                            documentation, not
#                                                            a suppression)
#
# Example after Phase 2 introduces MonitoringSource:
#   _.fetch_hosts
#   _.fetch_items
#   _.resolve_macro
#   _.health_check


# pydantic field validators are classmethods registered via decorator; vulture
# sees `cls` only as a never-read parameter name.
class _PydanticValidatorShim:
    @classmethod
    def _validate_field_names(cls, v: object) -> object:
        return cls, v
