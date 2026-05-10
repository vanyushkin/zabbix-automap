"""Determinism guarantees for TopologyGenerator.

Two back-to-back ``TopologyGenerator(...).generate(spec)`` calls in the same
process must produce byte-identical hosts: same hostnames, same IPs, same
tags. This pins the regression where ``ServerGroupFactory._group_counter`` was
a class-level ``itertools.count()`` that persisted across runs and made
``addressing="public"`` IPs depend on test execution order.

The fix moves the counter onto each ``TopologyGenerator.generate()`` call
(threaded into per-city ``GeneratorContext`` instances). These tests are the
guard rail for that contract — adding any class-level mutable state to a
factory will trip them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from zabbix_automap.config.topology_spec import CitySpec, ClientSpec, TopologySpec
from zabbix_automap.contracts import (
    HypervisorClusterPrimitive,
    RouterPrimitive,
    ServerGroupPrimitive,
)
from zabbix_automap.generator.orchestrator import TopologyGenerator


@dataclass
class _RecordingWriter:
    """MonitoringHostWriter stub that records every create_host invocation."""

    create_calls: list[dict[str, Any]] = field(default_factory=list)

    def ensure_group(self, name: str) -> str:
        return f"group:{name}"

    def create_host(
        self,
        *,
        hostname: str,
        visible_name: str,
        group_ids: list[str],
        inventory: dict[str, str],
        macros: dict[str, str],
        tag_prefix: str,
        ip: str,
        template_ids: list[str],
        tags: dict[str, list[str]] | None = None,
    ) -> str:
        self.create_calls.append(
            {
                "hostname": hostname,
                "ip": ip,
                "tags": tags,
                "macros": macros,
                "inventory": inventory,
                "group_ids": group_ids,
                "tag_prefix": tag_prefix,
                "template_ids": template_ids,
                "visible_name": visible_name,
            }
        )
        return f"host:{len(self.create_calls)}"


def _public_servers_spec() -> TopologySpec:
    """Spec with public-addressed server groups across multiple cities.

    Each city contains a router and a server group with ``addressing="public"``;
    the latter is the one that consumes ``next_group_index``. Multiple groups
    across cities exercise that the shared counter is wired through every
    per-city context.
    """
    return TopologySpec(
        clients=[
            ClientSpec(
                name="acme",
                cities=[
                    CitySpec(
                        location="Russia",
                        city="Moscow",
                        blocks=[
                            RouterPrimitive(),
                            ServerGroupPrimitive(count=2, role="app", addressing="public"),
                        ],
                    ),
                    CitySpec(
                        location="Russia",
                        city="SPb",
                        blocks=[
                            RouterPrimitive(),
                            ServerGroupPrimitive(count=2, role="db", addressing="public"),
                        ],
                    ),
                ],
            ),
        ],
        shared=[
            CitySpec(
                location="Germany",
                city="Frankfurt",
                blocks=[
                    RouterPrimitive(),
                    ServerGroupPrimitive(count=3, role="cache", addressing="public"),
                    HypervisorClusterPrimitive(mode="small", vms_per_subnet=2, subnet_count=1),
                ],
            ),
        ],
    )


def _ip_sequence(writer: _RecordingWriter) -> list[tuple[str, str]]:
    return [(c["hostname"], c["ip"]) for c in writer.create_calls]


def test_generator_is_deterministic_across_runs_in_same_process() -> None:
    """Two TopologyGenerator instances on the same spec must produce identical IPs.

    This is the core regression guard for the class-level _group_counter bug.
    Before the fix, the second run drifted because the counter accumulated
    across ServerGroupFactory instantiations.
    """
    spec = _public_servers_spec()

    writer_a = _RecordingWriter()
    TopologyGenerator(writer=writer_a, tag_prefix="t-").generate(spec)

    writer_b = _RecordingWriter()
    TopologyGenerator(writer=writer_b, tag_prefix="t-").generate(spec)

    assert _ip_sequence(writer_a) == _ip_sequence(writer_b)


def test_public_server_groups_get_distinct_subnets_within_one_run() -> None:
    """Within a single generate() call, every public server group lands in a
    different /24 — the shared counter is doing its job across cities.

    Without a shared counter (each city resets to 0), two server groups in
    different cities would collide on 100.64.0.x.
    """
    spec = _public_servers_spec()

    writer = _RecordingWriter()
    TopologyGenerator(writer=writer, tag_prefix="t-").generate(spec)

    public_ips = [c["ip"] for c in writer.create_calls if c["ip"].startswith("100.64.")]
    third_octets = {ip.split(".")[2] for ip in public_ips}
    # Three public ServerGroups in the spec → three distinct /24 third octets.
    assert len(third_octets) == 3, public_ips


def test_direct_generator_context_construction_is_isolated() -> None:
    """Constructing GeneratorContext(...) directly (as unit tests do) must
    produce a fresh next_group_index counter that does NOT share state with
    any other context — past, future, or concurrent.

    This is the per-context default-factory contract that keeps the unit
    test suite trivially deterministic without each test reaching for a
    reset hook.
    """
    from zabbix_automap.generator.factories.base import GeneratorContext

    ctx_a = GeneratorContext(
        writer=_RecordingWriter(),
        location="X",
        city="Y",
        client=None,
        tag_prefix="t",
    )
    ctx_b = GeneratorContext(
        writer=_RecordingWriter(),
        location="X",
        city="Y",
        client=None,
        tag_prefix="t",
    )

    assert [ctx_a.next_group_index() for _ in range(3)] == [0, 1, 2]
    assert [ctx_b.next_group_index() for _ in range(3)] == [0, 1, 2]
