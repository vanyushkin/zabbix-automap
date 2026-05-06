from zabbix_automap.generator.metadata import HostMetadataGenerator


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
