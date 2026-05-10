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


class _StubWriter:
    """Minimal MonitoringHostWriter stub used by GeneratorContext tests."""

    def ensure_group(self, name: str) -> str:
        del name
        return "g"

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
        del hostname, visible_name, group_ids, inventory, macros
        del tag_prefix, ip, template_ids, tags
        return "h"


class TestCreatedHost:
    def test_construction(self) -> None:
        h = CreatedHost(host_id="42", technical_name="vm-mos-00")
        assert h.host_id == "42"
        assert h.technical_name == "vm-mos-00"


class TestGeneratorContext:
    def test_construction_with_client(self) -> None:
        ctx = GeneratorContext(
            writer=_StubWriter(),
            location="Russia",
            city="Moscow",
            client="acme",
            tag_prefix="test-",
        )
        assert ctx.location == "Russia"
        assert ctx.client == "acme"

    def test_construction_shared_no_client(self) -> None:
        ctx = GeneratorContext(
            writer=_StubWriter(),
            location="Russia",
            city="Moscow",
            client=None,
            tag_prefix="test-",
        )
        assert ctx.client is None

    def test_next_host_id_increments(self) -> None:
        ctx = GeneratorContext(
            writer=_StubWriter(),
            location="L",
            city="C",
            client=None,
            tag_prefix="",
        )
        assert ctx.next_host_id() == "1"
        assert ctx.next_host_id() == "2"
        assert ctx.next_host_id() == "3"


class TestTemplateIdsFor:
    def test_returns_template_id_when_os_type_present(self) -> None:
        ctx = GeneratorContext(
            writer=_StubWriter(),
            location="L",
            city="C",
            client=None,
            tag_prefix="",
            template_ids={"linux": "10001", "snmp": "10002"},
        )
        assert ctx.template_ids_for("linux") == ["10001"]
        assert ctx.template_ids_for("snmp") == ["10002"]

    def test_returns_empty_list_for_unknown_os_type(self) -> None:
        ctx = GeneratorContext(
            writer=_StubWriter(),
            location="L",
            city="C",
            client=None,
            tag_prefix="",
            template_ids={"linux": "10001"},
        )
        assert ctx.template_ids_for("windows") == []

    def test_warns_once_when_template_ids_configured_but_os_type_missing(
        self, caplog: object
    ) -> None:
        """Operator configured templates but forgot one OS — warn so they
        notice the silent gap; once per (ctx, os_type) pair to avoid spam."""
        # caplog typing: pytest's LogCaptureFixture; mypy in strict mode dislikes
        # the recursive type, so we annotate as `object` and downcast inline.
        from _pytest.logging import LogCaptureFixture

        log = caplog
        assert isinstance(log, LogCaptureFixture)

        ctx = GeneratorContext(
            writer=_StubWriter(),
            location="L",
            city="C",
            client=None,
            tag_prefix="",
            template_ids={"linux": "10001"},
        )
        with log.at_level("WARNING", logger="zabbix_automap.generator.factories.base"):
            ctx.template_ids_for("windows")
            ctx.template_ids_for("windows")  # second call — must not re-warn
            ctx.template_ids_for("snmp")  # different os_type — must warn separately
        warnings = [r for r in log.records if r.levelname == "WARNING"]
        assert len(warnings) == 2, [r.message for r in warnings]
        assert "windows" in warnings[0].getMessage()
        assert "snmp" in warnings[1].getMessage()

    def test_no_warning_when_template_ids_empty(self, caplog: object) -> None:
        """Round-trip / unit-test contexts intentionally pass an empty dict —
        that's an explicit opt-out, no warning expected."""
        from _pytest.logging import LogCaptureFixture

        log = caplog
        assert isinstance(log, LogCaptureFixture)

        ctx = GeneratorContext(
            writer=_StubWriter(),
            location="L",
            city="C",
            client=None,
            tag_prefix="",
        )
        with log.at_level("WARNING", logger="zabbix_automap.generator.factories.base"):
            ctx.template_ids_for("linux")
            ctx.template_ids_for("snmp")
            ctx.template_ids_for("windows")
        warnings = [r for r in log.records if r.levelname == "WARNING"]
        assert warnings == []


def test_protocol_runtime_checkable() -> None:
    """A duck-typed factory class with the required attribute and method
    satisfies the Protocol."""

    class StubFactory:
        primitive_type: type[TopologyPrimitive] = RouterPrimitive

        def generate(
            self, ctx: GeneratorContext, primitive: TopologyPrimitive
        ) -> list[CreatedHost]:
            del ctx, primitive
            return []

    assert isinstance(StubFactory(), PrimitiveFactory)


def test_factory_can_dispatch_on_primitive_type() -> None:
    """Verify the registry-style dispatch shape will work cleanly."""

    class RouterStub:
        primitive_type: type[TopologyPrimitive] = RouterPrimitive

        def generate(
            self, ctx: GeneratorContext, primitive: TopologyPrimitive
        ) -> list[CreatedHost]:
            del primitive
            return [CreatedHost(host_id=ctx.next_host_id(), technical_name="router-stub")]

    class HypStub:
        primitive_type: type[TopologyPrimitive] = HypervisorClusterPrimitive

        def generate(
            self, ctx: GeneratorContext, primitive: TopologyPrimitive
        ) -> list[CreatedHost]:
            del primitive
            return [CreatedHost(host_id=ctx.next_host_id(), technical_name="hyp-stub")]

    factories: dict[type[TopologyPrimitive], PrimitiveFactory] = {
        RouterPrimitive: RouterStub(),
        HypervisorClusterPrimitive: HypStub(),
    }
    ctx = GeneratorContext(
        writer=_StubWriter(),
        location="L",
        city="C",
        client=None,
        tag_prefix="",
    )

    rp = RouterPrimitive()
    hp = HypervisorClusterPrimitive()

    rfactory = factories[type(rp)]
    hfactory = factories[type(hp)]

    rresult = rfactory.generate(ctx, rp)
    hresult = hfactory.generate(ctx, hp)

    assert rresult[0].technical_name == "router-stub"
    assert hresult[0].technical_name == "hyp-stub"
