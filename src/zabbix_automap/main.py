"""CLI entry point for zabbix-automap.

Three commands are exposed:

* ``map`` — runs the new :class:`~zabbix_automap.pipeline.Pipeline` end-to-end
  against the new :class:`~zabbix_automap.config.app.AppConfig` schema (Phase 8).
* ``generate`` — walks the new ``topology_spec`` via
  :class:`~zabbix_automap.generator.orchestrator.TopologyGenerator`. ``--cleanup``
  still delegates to the legacy
  :func:`~zabbix_automap.generator.cleanup.cleanup_generated`; Phase 9 will
  migrate this to the new cleanup module.
* ``metrics`` — synthetic metrics push, still wired against the legacy schema
  until Phase 10 migrates it.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated

import typer
import yaml
from zabbix_utils import ZabbixAPI

from zabbix_automap.config.app import AppConfig
from zabbix_automap.config.loader import load_config as load_legacy_config
from zabbix_automap.config.schema import AppConfig as LegacyAppConfig
from zabbix_automap.generator.cleanup import cleanup_generated
from zabbix_automap.generator.metrics.pusher import MetricsPusher
from zabbix_automap.generator.orchestrator import TopologyGenerator
from zabbix_automap.generator.zabbix_host_writer import ZabbixHostWriter
from zabbix_automap.pipeline import Pipeline

app = typer.Typer(help="Auto-generate Zabbix network maps from host metadata.")


def _setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def _load_app_config(path: Path) -> AppConfig:
    if not path.exists():
        typer.echo(f"Config file not found: {path}", err=True)
        raise typer.Exit(code=1)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        typer.echo(f"Invalid YAML in {path}: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    try:
        return AppConfig.model_validate(data)
    except ValueError as exc:
        typer.echo(f"Invalid config: {exc}", err=True)
        raise typer.Exit(code=1) from exc


def _connect_app(cfg: AppConfig) -> ZabbixAPI:
    """Build a logged-in ``ZabbixAPI`` from a new-style ``AppConfig.source``."""
    zapi = ZabbixAPI(url=cfg.source.url)
    if cfg.source.api_token:
        zapi.login(token=cfg.source.api_token)
    elif cfg.source.user and cfg.source.password:
        zapi.login(user=cfg.source.user, password=cfg.source.password)
    else:
        typer.echo(
            "source config requires api_token or both user and password",
            err=True,
        )
        raise typer.Exit(code=1)
    return zapi


def _connect_legacy(cfg: LegacyAppConfig) -> ZabbixAPI:
    zapi = ZabbixAPI(url=cfg.zabbix.url)
    if cfg.zabbix.api_token:
        zapi.login(token=cfg.zabbix.api_token)
    else:
        zapi.login(user=cfg.zabbix.user, password=cfg.zabbix.password)
    return zapi


@app.command("map")
def build_map(
    config: Annotated[Path, typer.Option("--config", "-c", help="Path to config YAML")] = Path(
        "config.yaml"
    ),
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Print actions without writing")
    ] = False,
) -> None:
    """Build network maps via the new Pipeline (Phase 8)."""
    cfg = _load_app_config(config)
    _setup_logging()

    zapi = _connect_app(cfg)
    try:
        if dry_run:
            typer.echo("Dry-run not yet implemented for new pipeline; skipping.")
            return

        pipeline = Pipeline(cfg, zapi=zapi)
        report = pipeline.run()

        typer.echo(f"Rendered {len(report.rendered)} maps")
        for rendered in report.rendered:
            typer.echo(f"  - {rendered.name} (id={rendered.target_id})")
        if report.errors:
            typer.echo(f"\n{len(report.errors)} errors:", err=True)
            for err in report.errors:
                typer.echo(f"  ! {err}", err=True)
            raise typer.Exit(code=1)
    finally:
        zapi.logout()


@app.command("generate")
def generate(
    config: Annotated[Path, typer.Option("--config", "-c")] = Path("config.yaml"),
    cleanup: Annotated[bool, typer.Option("--cleanup")] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Confirm destructive cleanup")] = False,
    seed: Annotated[int | None, typer.Option("--seed", "-s")] = None,
) -> None:
    """Generate or remove test data per the new ``topology_spec``."""
    del seed  # legacy generator consumed this; new TopologyGenerator does not
    cfg = _load_app_config(config)
    _setup_logging()

    zapi = _connect_app(cfg)
    try:
        if cleanup:
            if not yes:
                typer.echo(
                    "This will delete all generated hosts and maps. Re-run with --yes to confirm.",
                    err=True,
                )
                raise typer.Exit(code=1)
            cleanup_generated(
                zapi,
                tag_prefix="test-",
                name_prefix=cfg.renderer.automap_name_prefix,
            )
            typer.echo("Cleanup complete.")
            return

        if cfg.topology_spec is None:
            typer.echo(
                "config has no topology_spec; cannot generate. "
                "Add a topology_spec block to the config and retry.",
                err=True,
            )
            raise typer.Exit(code=1)

        writer = ZabbixHostWriter(zapi=zapi)
        generator = TopologyGenerator(writer=writer, tag_prefix="test-")
        results = generator.generate(cfg.topology_spec)
        typer.echo(f"Created {len(results)} hosts.")
    finally:
        zapi.logout()


@app.command("metrics")
def push_metrics(
    config: Annotated[Path, typer.Option("--config", "-c")] = Path("config.yaml"),
    snapshot: Annotated[bool, typer.Option("--snapshot", help="Push one snapshot")] = False,
    loop: Annotated[bool, typer.Option("--loop", help="Push continuously")] = False,
    interval: Annotated[int | None, typer.Option("--interval")] = None,
    seed: Annotated[int | None, typer.Option("--seed", help="Chaos seed 0-100")] = None,
) -> None:
    """Push synthetic metrics to generated hosts (legacy schema)."""
    if not config.exists():
        typer.echo(f"Config file not found: {config}", err=True)
        raise typer.Exit(code=1)
    if not snapshot and not loop:
        typer.echo("Specify --snapshot and/or --loop", err=True)
        raise typer.Exit(code=1)

    cfg = load_legacy_config(config)
    _setup_logging(cfg.log_level)

    if seed is not None:
        if not 0 <= seed <= 100:
            typer.echo(f"--seed must be 0–100, got {seed}", err=True)
            raise typer.Exit(code=1)
        raw_seed = seed
    elif cfg.generator.metrics_seed is not None:
        raw_seed = cfg.generator.metrics_seed
    else:
        raw_seed = cfg.generator.seed or 0
    active_seed = max(0, min(100, raw_seed))
    active_interval = interval if interval is not None else cfg.generator.metrics_interval

    zapi = _connect_legacy(cfg)
    try:
        pusher = MetricsPusher(zapi=zapi, seed=active_seed, tag_prefix=cfg.generator.tag_prefix)
        if snapshot:
            typer.echo("Pushing metrics snapshot...")
            pusher.push_snapshot()
            typer.echo("Snapshot complete.")
        if loop:
            typer.echo(
                f"Starting metrics loop (interval={active_interval}s, seed={active_seed})..."
            )
            pusher.push_loop(active_interval)
    finally:
        zapi.logout()
