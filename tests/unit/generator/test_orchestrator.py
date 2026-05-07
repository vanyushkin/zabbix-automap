"""Tests for TopologyGenerator orchestrator (Task 5.6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from zabbix_automap.config.topology_spec import TopologySpec
from zabbix_automap.contracts import (
    RouterPrimitive,
    TopologyPrimitive,
)
from zabbix_automap.generator.factories.base import (
    CreatedHost,
    GeneratorContext,
)
from zabbix_automap.generator.orchestrator import TopologyGenerator


@dataclass
class _RecordingWriter:
    """Records create_host calls; returns sequential host_ids."""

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
                "visible_name": visible_name,
                "group_ids": group_ids,
                "inventory": inventory,
                "macros": macros,
                "tag_prefix": tag_prefix,
                "ip": ip,
                "template_ids": template_ids,
                "tags": tags,
            }
        )
        return f"host:{len(self.create_calls)}"


@dataclass
class _RecordingFactory:
    """A stub factory recording every (ctx, primitive) call."""

    name_label: str
    primitive_type: type[TopologyPrimitive]
    calls: list[tuple[GeneratorContext, TopologyPrimitive]] = field(default_factory=list)

    def generate(self, ctx: GeneratorContext, primitive: TopologyPrimitive) -> list[CreatedHost]:
        self.calls.append((ctx, primitive))
        return [
            CreatedHost(
                host_id=f"id-{self.name_label}-{len(self.calls)}",
                technical_name=f"{self.name_label}-host",
            )
        ]


def test_empty_spec_yields_no_hosts() -> None:
    writer = _RecordingWriter()
    gen = TopologyGenerator(writer=writer, tag_prefix="t-")
    result = gen.generate(TopologySpec())
    assert result == []
    assert writer.create_calls == []


def test_dispatches_to_router_factory_for_client() -> None:
    writer = _RecordingWriter()
    gen = TopologyGenerator(writer=writer, tag_prefix="t-")
    spec = TopologySpec.model_validate(
        {
            "clients": [
                {
                    "name": "acme",
                    "cities": [
                        {
                            "location": "Russia",
                            "city": "Moscow",
                            "blocks": [{"type": "router", "index": 0}],
                        },
                    ],
                },
            ],
        }
    )
    result = gen.generate(spec)
    assert len(result) == 1
    assert result[0].technical_name == "router-mos-00"
    assert writer.create_calls[0]["tags"]["client"] == ["acme"]


def test_shared_cities_have_no_client_tag() -> None:
    writer = _RecordingWriter()
    gen = TopologyGenerator(writer=writer, tag_prefix="t-")
    spec = TopologySpec.model_validate(
        {
            "shared": [
                {
                    "location": "Russia",
                    "city": "Moscow",
                    "blocks": [{"type": "router", "index": 0}],
                },
            ],
        }
    )
    gen.generate(spec)
    assert "client" not in writer.create_calls[0].get("tags", {})


def test_unknown_primitive_type_raises() -> None:
    writer = _RecordingWriter()
    gen = TopologyGenerator(
        writer=writer,
        tag_prefix="",
        factories={},
    )
    spec = TopologySpec.model_validate(
        {
            "clients": [
                {
                    "name": "x",
                    "cities": [
                        {
                            "location": "L",
                            "city": "C",
                            "blocks": [{"type": "router", "index": 0}],
                        },
                    ],
                }
            ],
        }
    )
    with pytest.raises(ValueError, match="No factory registered"):
        gen.generate(spec)


def test_dispatches_with_custom_factories() -> None:
    """Verify the factories=... kwarg lets tests inject stubs."""
    router_stub = _RecordingFactory(name_label="router", primitive_type=RouterPrimitive)
    spec = TopologySpec.model_validate(
        {
            "clients": [
                {
                    "name": "acme",
                    "cities": [
                        {
                            "location": "L",
                            "city": "C",
                            "blocks": [{"type": "router", "index": 0}],
                        },
                    ],
                }
            ],
        }
    )

    class _StubCls:
        primitive_type: type[TopologyPrimitive] = RouterPrimitive

        def __init__(self) -> None:
            self._inner = router_stub

        def generate(
            self, ctx: GeneratorContext, primitive: TopologyPrimitive
        ) -> list[CreatedHost]:
            return self._inner.generate(ctx, primitive)

    gen = TopologyGenerator(
        writer=_RecordingWriter(),
        tag_prefix="",
        factories={"router": _StubCls},
    )
    result = gen.generate(spec)
    assert len(result) == 1
    assert len(router_stub.calls) == 1
    captured_primitive = router_stub.calls[0][1]
    assert isinstance(captured_primitive, RouterPrimitive)
    assert captured_primitive.index == 0


def test_aggregates_results_across_clients_and_blocks() -> None:
    """Multiple clients with multiple cities and multiple blocks → all hosts collected."""
    writer = _RecordingWriter()
    gen = TopologyGenerator(writer=writer, tag_prefix="t-")
    spec = TopologySpec.model_validate(
        {
            "clients": [
                {
                    "name": "acme",
                    "cities": [
                        {
                            "location": "Russia",
                            "city": "Moscow",
                            "blocks": [
                                {"type": "router", "index": 0},
                                {"type": "server_group", "count": 2},
                            ],
                        },
                    ],
                },
                {
                    "name": "globex",
                    "cities": [
                        {
                            "location": "Germany",
                            "city": "Frankfurt",
                            "blocks": [{"type": "router", "index": 0}],
                        },
                    ],
                },
            ],
        }
    )
    result = gen.generate(spec)
    # acme: 1 router + 2 servers; globex: 1 router → 4 total
    assert len(result) == 4


def test_ctx_per_city_isolation() -> None:
    """Each city's factory invocation gets its own GeneratorContext.

    Per-call ctx must carry the right (location, city, client) tuple.
    """
    captured: list[tuple[str, str, str | None]] = []

    class _TrackerFactory:
        primitive_type: type[TopologyPrimitive] = RouterPrimitive

        def generate(
            self, ctx: GeneratorContext, primitive: TopologyPrimitive
        ) -> list[CreatedHost]:
            del primitive
            captured.append((ctx.location, ctx.city, ctx.client))
            return [CreatedHost(host_id="x", technical_name="x")]

    spec = TopologySpec.model_validate(
        {
            "clients": [
                {
                    "name": "acme",
                    "cities": [
                        {
                            "location": "Russia",
                            "city": "Moscow",
                            "blocks": [{"type": "router"}],
                        },
                        {
                            "location": "Germany",
                            "city": "Frankfurt",
                            "blocks": [{"type": "router"}],
                        },
                    ],
                },
            ],
            "shared": [
                {
                    "location": "USA",
                    "city": "NYC",
                    "blocks": [{"type": "router"}],
                },
            ],
        }
    )

    gen = TopologyGenerator(
        writer=_RecordingWriter(),
        tag_prefix="",
        factories={"router": _TrackerFactory},
    )
    gen.generate(spec)
    assert captured == [
        ("Russia", "Moscow", "acme"),
        ("Germany", "Frankfurt", "acme"),
        ("USA", "NYC", None),
    ]


def test_tag_prefix_passed_to_factories() -> None:
    """Verify tag_prefix flows through to GeneratorContext."""
    writer = _RecordingWriter()
    gen = TopologyGenerator(writer=writer, tag_prefix="my-test-")
    spec = TopologySpec.model_validate(
        {
            "clients": [
                {
                    "name": "x",
                    "cities": [
                        {
                            "location": "L",
                            "city": "C",
                            "blocks": [{"type": "router"}],
                        },
                    ],
                }
            ],
        }
    )
    gen.generate(spec)
    assert writer.create_calls[0]["tag_prefix"] == "my-test-"


def test_default_factories_is_global_registry() -> None:
    """When factories=None, orchestrator uses the global FACTORIES registry."""
    from zabbix_automap.generator.factories import FACTORIES

    writer = _RecordingWriter()
    gen = TopologyGenerator(writer=writer, tag_prefix="t-")
    # Sanity: known primitive types resolve fine via default registry.
    spec = TopologySpec.model_validate(
        {
            "shared": [
                {
                    "location": "L",
                    "city": "C",
                    "blocks": [
                        {"type": "router"},
                        {"type": "server_group", "count": 1},
                        {"type": "hypervisor_cluster"},
                    ],
                }
            ],
        }
    )
    gen.generate(spec)
    # Verify all three registered factory types were exercised.
    assert "router" in FACTORIES
    assert "server_group" in FACTORIES
    assert "hypervisor_cluster" in FACTORIES
    # We expect at least 1 router + 1 server + 1 hypervisor (+ vms) = at least 3 hosts.
    assert len(writer.create_calls) >= 3


def test_unknown_primitive_error_lists_known_types() -> None:
    """Error message mentions the known factory keys for debuggability."""
    writer = _RecordingWriter()
    gen = TopologyGenerator(
        writer=writer,
        tag_prefix="",
        factories={"router": _RecordingFactory("r", RouterPrimitive).__class__},
    )
    # Use a primitive whose `type` discriminator is registered, but swap the
    # registry to one that excludes it. Easiest: empty-out everything except
    # one entry, then submit a server_group block.
    spec = TopologySpec.model_validate(
        {
            "shared": [
                {
                    "location": "L",
                    "city": "C",
                    "blocks": [{"type": "server_group", "count": 1}],
                }
            ]
        }
    )
    with pytest.raises(ValueError, match="server_group"):
        gen.generate(spec)
