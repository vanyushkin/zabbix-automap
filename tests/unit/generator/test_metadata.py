# tests/unit/generator/test_metadata.py
from zabbix_automap.generator.metadata import HostMetadataGenerator


def test_generates_expected_fields() -> None:
    gen = HostMetadataGenerator(seed=42)
    meta = gen.generate(
        index=0, location="Russia", city="Moscow", segment="VLAN100", is_gateway=False
    )
    assert meta["inventory"]["location"] == "Russia"
    assert meta["inventory"]["site_city"] == "Moscow"
    assert meta["inventory"]["tag"] == "VLAN100"
    assert meta["hostname"].startswith("host-") or "-" in meta["hostname"]


def test_gateway_has_router_in_name() -> None:
    gen = HostMetadataGenerator(seed=1)
    meta = gen.generate(
        index=0, location="Russia", city="Moscow", segment="VLAN100", is_gateway=True
    )
    assert "router" in meta["hostname"].lower() or "gw" in meta["hostname"].lower()


def test_seed_produces_reproducible_output() -> None:
    gen1 = HostMetadataGenerator(seed=99)
    gen2 = HostMetadataGenerator(seed=99)
    m1 = gen1.generate(0, "Russia", "Moscow", "VLAN100", False)
    m2 = gen2.generate(0, "Russia", "Moscow", "VLAN100", False)
    assert m1["hostname"] == m2["hostname"]


def test_different_seeds_produce_different_output() -> None:
    gen1 = HostMetadataGenerator(seed=1)
    gen2 = HostMetadataGenerator(seed=2)
    m1 = gen1.generate(0, "Russia", "Moscow", "VLAN100", False)
    m2 = gen2.generate(0, "Russia", "Moscow", "VLAN100", False)
    assert m1["hostname"] != m2["hostname"]


def test_os_type_returns_linux_or_windows() -> None:
    gen = HostMetadataGenerator(seed=42)
    result = gen.os_type("vm-mos-00-01")
    assert result in ("linux", "windows")


def test_os_type_is_deterministic() -> None:
    gen1 = HostMetadataGenerator(seed=99)
    gen2 = HostMetadataGenerator(seed=99)
    assert gen1.os_type("srv-fra-00") == gen2.os_type("srv-fra-00")


def test_os_type_varies_across_hostnames() -> None:
    gen = HostMetadataGenerator(seed=7)
    types = {gen.os_type(f"host-{i:03d}") for i in range(30)}
    assert "linux" in types
    assert "windows" in types


def test_os_type_seed0_is_stable() -> None:
    gen = HostMetadataGenerator(seed=0)
    r1 = gen.os_type("vm-mos-00-01")
    r2 = gen.os_type("vm-mos-00-01")
    assert r1 == r2
