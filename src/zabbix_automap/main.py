from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated

import typer
from zabbix_utils import ZabbixAPI

from zabbix_automap.builder.graph import build_tree
from zabbix_automap.collector.zabbix import collect_hosts
from zabbix_automap.config.loader import load_config
from zabbix_automap.config.schema import AppConfig
from zabbix_automap.generator.cleanup import cleanup_generated
from zabbix_automap.generator.factory import ZabbixFactory
from zabbix_automap.generator.metadata import HostMetadataGenerator
from zabbix_automap.generator.metrics.pusher import MetricsPusher
from zabbix_automap.generator.presets.base import Preset
from zabbix_automap.generator.presets.custom import CustomPresetBuilder
from zabbix_automap.generator.presets.datacenter import DatacenterPreset
from zabbix_automap.generator.presets.flat import FlatPreset
from zabbix_automap.generator.presets.mixed import MixedPreset
from zabbix_automap.generator.presets.network import NetworkPresetBuilder
from zabbix_automap.layout.engine import compute_layout
from zabbix_automap.renderer.zabbix_sysmap import ZabbixSysmapRenderer

app = typer.Typer(help="Auto-generate Zabbix network maps from host metadata.")


def _setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def _connect(cfg: AppConfig) -> ZabbixAPI:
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
    """Build Zabbix network maps from host inventory."""
    if not config.exists():
        typer.echo(f"Config file not found: {config}", err=True)
        raise typer.Exit(code=1)

    cfg = load_config(config)
    if dry_run:
        cfg.dry_run = True
    _setup_logging(cfg.log_level)

    typer.echo(f"Collecting hosts from {cfg.zabbix.url}...")
    hosts = collect_hosts(cfg.zabbix, cfg.connectivity)
    typer.echo(f"  {len(hosts)} hosts collected.")

    tree = build_tree(hosts, cfg.grouping, cfg.connectivity)
    compute_layout(tree, cfg.layout)

    zapi = _connect(cfg)
    try:
        renderer = ZabbixSysmapRenderer(
            zapi=zapi, map_cfg=cfg.map, layout_cfg=cfg.layout, dry_run=cfg.dry_run
        )
        if cfg.map.generate_global:
            typer.echo("Rendering global map...")
            renderer.render_global(tree)
        typer.echo("Rendering hierarchical maps...")
        renderer.render_hierarchical(tree)
        typer.echo("Done.")
    finally:
        zapi.logout()


@app.command("generate")
def generate(
    config: Annotated[Path, typer.Option("--config", "-c")] = Path("config.yaml"),
    preset: Annotated[str | None, typer.Option("--preset")] = None,
    count: Annotated[int | None, typer.Option("--count")] = None,
    cleanup: Annotated[bool, typer.Option("--cleanup")] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Confirm destructive cleanup")] = False,
    seed: Annotated[int | None, typer.Option("--seed")] = None,
) -> None:
    """Generate or remove test data in Zabbix."""
    if not config.exists():
        typer.echo(f"Config file not found: {config}", err=True)
        raise typer.Exit(code=1)

    cfg = load_config(config)
    _setup_logging(cfg.log_level)

    if cleanup:
        if not yes:
            typer.echo(
                "This will delete all generated hosts and maps. Re-run with --yes to confirm.",
                err=True,
            )
            raise typer.Exit(code=1)
        zapi = _connect(cfg)
        try:
            cleanup_generated(zapi, cfg.generator.tag_prefix, cfg.map.name_prefix)
            typer.echo("Cleanup complete.")
        finally:
            zapi.logout()
        return

    active_preset = preset or cfg.generator.preset
    active_count = count or cfg.generator.host_count
    active_seed = seed if seed is not None else cfg.generator.seed

    zapi = _connect(cfg)
    try:
        factory = ZabbixFactory(zapi)
        gen = HostMetadataGenerator(seed=active_seed)

        runner: Preset
        if active_preset == "custom":
            runner = CustomPresetBuilder(factory, gen, cfg.generator)
        else:
            preset_classes: dict[
                str,
                type[DatacenterPreset]
                | type[FlatPreset]
                | type[MixedPreset]
                | type[NetworkPresetBuilder],
            ] = {
                "datacenter": DatacenterPreset,
                "flat": FlatPreset,
                "mixed": MixedPreset,
                "network": NetworkPresetBuilder,
            }
            if active_preset not in preset_classes:
                typer.echo(
                    f"Unknown preset: {active_preset}. Choose: {list(preset_classes) + ['custom']}",
                    err=True,
                )
                raise typer.Exit(code=1)

            runner = preset_classes[active_preset](factory, gen)
        typer.echo(f"Generating {active_count} hosts with preset '{active_preset}'...")
        hostids = runner.generate(active_count, cfg.generator.tag_prefix)
        typer.echo(f"Created {len(hostids)} hosts.")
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
    """Push synthetic metrics to generated hosts."""
    if not config.exists():
        typer.echo(f"Config file not found: {config}", err=True)
        raise typer.Exit(code=1)
    if not snapshot and not loop:
        typer.echo("Specify --snapshot and/or --loop", err=True)
        raise typer.Exit(code=1)

    cfg = load_config(config)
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

    zapi = _connect(cfg)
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
