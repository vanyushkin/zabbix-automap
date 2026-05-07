from __future__ import annotations

from zabbix_automap.contracts import (
    HypervisorClusterPrimitive,
    RouterPrimitive,
    TopologyPrimitive,
)
from zabbix_automap.generator.factories.base import (
    CreatedHost,
    GeneratorContext,
    PrimitiveFactory,
)


class TestCreatedHost:
    def test_construction(self) -> None:
        h = CreatedHost(host_id="42", technical_name="vm-mos-00")
        assert h.host_id == "42"
        assert h.technical_name == "vm-mos-00"


class TestGeneratorContext:
    def test_construction_with_client(self) -> None:
        ctx = GeneratorContext(
            writer=object(),
            location="Russia",
            city="Moscow",
            client="acme",
            tag_prefix="test-",
        )
        assert ctx.location == "Russia"
        assert ctx.client == "acme"

    def test_construction_shared_no_client(self) -> None:
        ctx = GeneratorContext(
            writer=object(),
            location="Russia",
            city="Moscow",
            client=None,
            tag_prefix="test-",
        )
        assert ctx.client is None

    def test_next_host_id_increments(self) -> None:
        ctx = GeneratorContext(
            writer=object(),
            location="L",
            city="C",
            client=None,
            tag_prefix="",
        )
        assert ctx.next_host_id() == "1"
        assert ctx.next_host_id() == "2"
        assert ctx.next_host_id() == "3"


def test_protocol_runtime_checkable() -> None:
    """A duck-typed factory class with the required attribute and method
    satisfies the Protocol."""

    class StubFactory:
        primitive_type: type[TopologyPrimitive] = RouterPrimitive

        def generate(
            self, ctx: GeneratorContext, primitive: TopologyPrimitive
        ) -> list[CreatedHost]:
            return []

    assert isinstance(StubFactory(), PrimitiveFactory)


def test_factory_can_dispatch_on_primitive_type() -> None:
    """Verify the registry-style dispatch shape will work cleanly."""

    class RouterStub:
        primitive_type: type[TopologyPrimitive] = RouterPrimitive

        def generate(
            self, ctx: GeneratorContext, primitive: TopologyPrimitive
        ) -> list[CreatedHost]:
            return [CreatedHost(host_id=ctx.next_host_id(), technical_name="router-stub")]

    class HypStub:
        primitive_type: type[TopologyPrimitive] = HypervisorClusterPrimitive

        def generate(
            self, ctx: GeneratorContext, primitive: TopologyPrimitive
        ) -> list[CreatedHost]:
            return [CreatedHost(host_id=ctx.next_host_id(), technical_name="hyp-stub")]

    factories: dict[type[TopologyPrimitive], PrimitiveFactory] = {
        RouterPrimitive: RouterStub(),
        HypervisorClusterPrimitive: HypStub(),
    }
    ctx = GeneratorContext(writer=object(), location="L", city="C", client=None, tag_prefix="")

    rp = RouterPrimitive()
    hp = HypervisorClusterPrimitive()

    rfactory = factories[type(rp)]
    hfactory = factories[type(hp)]

    rresult = rfactory.generate(ctx, rp)
    hresult = hfactory.generate(ctx, hp)

    assert rresult[0].technical_name == "router-stub"
    assert hresult[0].technical_name == "hyp-stub"
