"""Project-wide pytest configuration.

Currently empty — per-suite fixtures live in:

* ``tests/integration/conftest.py`` — Zabbix Docker stack + ``app_config``.

Unit tests use module-local fixtures or ``pytest.fixture`` definitions
directly inside the test file.
"""
