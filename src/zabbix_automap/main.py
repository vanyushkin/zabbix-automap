"""CLI entry point for zabbix-automap.

Three commands are exposed:

* ``map`` — runs :class:`~zabbix_automap.pipeline.Pipeline` end-to-end against
  :class:`~zabbix_automap.config.app.AppConfig`.
* ``generate`` — walks the declarative ``topology_spec`` via
  :class:`~zabbix_automap.generator.orchestrator.TopologyGenerator`. ``--cleanup``
  removes generated hosts and maps via :mod:`zabbix_automap.cleanup`.
* ``metrics`` — pushes synthetic metric values to generated hosts. Targets the
  same hosts the ``generate`` command created (matched by ``--tag-prefix``).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated

import typer
import yaml
from zabbix_utils import ZabbixAPI

from zabbix_automap.cleanup.automap_cleanup import remove_orphan_assets, run_cleanup
from zabbix_automap.cleanup.data import clean_test_data
from zabbix_automap.config.app import AppConfig
from zabbix_automap.config.output import CanvasConfig
from zabbix_automap.contracts import SearchResult
from zabbix_automap.generator.metrics.pusher import MetricsPusher
from zabbix_automap.generator.metrics.template_manager import TemplateManager
from zabbix_automap.generator.orchestrator import TopologyGenerator
from zabbix_automap.generator.zabbix_host_writer import ZabbixHostWriter
from zabbix_automap.pipeline import Pipeline
from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer

app = typer.Typer(help="Auto-generate Zabbix network maps from host metadata.")

# Default tag-prefix used by ``generate`` and ``metrics`` to scope all
# generator-created hosts. Callers can override per-invocation via the
# ``--tag-prefix`` flag on either command.
_DEFAULT_TAG_PREFIX = "test-"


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
    """Build a logged-in ``ZabbixAPI`` from ``AppConfig.source.zabbix``."""
    if cfg.source.zabbix is None:
        typer.echo("source.type='zabbix' requires a source.zabbix block", err=True)
        raise typer.Exit(code=1)
    zbx_cfg = cfg.source.zabbix
    zapi = ZabbixAPI(url=zbx_cfg.url)
    if zbx_cfg.api_token:
        zapi.login(token=zbx_cfg.api_token)
    elif zbx_cfg.user and zbx_cfg.password:
        zapi.login(user=zbx_cfg.user, password=zbx_cfg.password)
    else:
        typer.echo(
            "source.zabbix requires api_token or both user and password",
            err=True,
        )
        raise typer.Exit(code=1)
    return zapi


def _apply_cli_overrides(
    cfg: AppConfig,
    canvas_width: int | None,
    canvas_height: int | None,
    search_strategy: str | None,
) -> AppConfig:
    """Apply CLI flag overrides to the loaded ``AppConfig``.

    Mutates only ``output.layout_search``: canvas width/height and the
    search strategy. Returns the original config unchanged when no
    overrides were supplied.
    """
    if canvas_width is None and canvas_height is None and search_strategy is None:
        return cfg
    base = cfg.output.layout_search
    canvas_dump = base.canvas.model_dump()
    if canvas_width is not None:
        canvas_dump["width"] = canvas_width
    if canvas_height is not None:
        canvas_dump["height"] = canvas_height
    new_canvas = CanvasConfig(**canvas_dump)
    new_search = base.model_copy(
        update={
            "canvas": new_canvas,
            "strategy": search_strategy or base.strategy,
        }
    )
    new_output = cfg.output.model_copy(update={"layout_search": new_search})
    return cfg.model_copy(update={"output": new_output})


def _print_explain(history: list[tuple[str, SearchResult]]) -> None:
    """Print the layout-search trace recorded in ``PipelineRunReport``."""
    for map_name, result in history:
        typer.echo(
            f"{map_name}: {len(result.history)} iterations, "
            f"winner={result.winner.routing_strategy} "
            f"score={result.winner.score:.0f} "
            f"({result.stopped_reason})"
        )
        for i, candidate in enumerate(result.history):
            params = ", ".join(f"{k}={v}" for k, v in candidate.layout_params)
            typer.echo(
                f"  [{i}] {params} routing={candidate.routing_strategy} "
                f"score={candidate.score:.0f} cross={candidate.metrics.crossings}"
            )
        _print_pareto_block(result)


_PARETO_AXES: tuple[str, ...] = (
    "link_clarity",
    "label_clarity",
    "container_respect",
    "canvas_fit",
)


def _print_pareto_block(result: SearchResult) -> None:
    """Emit a Pareto-front summary or '<none>' line for a single SearchResult."""
    front = result.pareto_front
    total = len(result.history)
    if len(front) == 0:
        typer.echo("  Pareto front: <none>")
        return
    if len(front) == 1:
        typer.echo(f"  Pareto front: 1/{total} (winner only)")
        return
    typer.echo(f"  Pareto front: {len(front)}/{total} candidates non-dominated")
    typer.echo(f"    {'axis':<20} {'winner':>12} {'front-min':>12} {'front-max':>12}")
    for name in _PARETO_AXES:
        winner_v = getattr(result.winner.objectives, name)
        values = [getattr(c.objectives, name) for c in front]
        typer.echo(
            f"    {name:<20} {winner_v:>12.1f} {min(values):>12.1f} {max(values):>12.1f}"
        )


@app.command("map")
def build_map(
    config: Annotated[Path, typer.Option("--config", "-c", help="Path to config YAML")] = Path(
        "config.yaml"
    ),
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Print actions without writing")
    ] = False,
    no_cache: Annotated[
        bool,
        typer.Option(
            "--no-cache",
            help="Disable A* routing-decision cache (recompute every link)",
        ),
    ] = False,
    canvas_width: Annotated[
        int | None,
        typer.Option(
            "--canvas-width",
            help="Override output.layout_search.canvas.width",
        ),
    ] = None,
    canvas_height: Annotated[
        int | None,
        typer.Option(
            "--canvas-height",
            help="Override output.layout_search.canvas.height",
        ),
    ] = None,
    search_strategy: Annotated[
        str | None,
        typer.Option(
            "--search-strategy",
            help="Override output.layout_search.strategy (staged|smart|off)",
        ),
    ] = None,
    explain: Annotated[
        bool,
        typer.Option(
            "--explain",
            help="Print layout-search history per map after the run",
        ),
    ] = False,
) -> None:
    """Build network maps via the Pipeline."""
    cfg = _load_app_config(config)
    cfg = _apply_cli_overrides(cfg, canvas_width, canvas_height, search_strategy)
    _setup_logging()

    zapi = _connect_app(cfg)
    try:
        if dry_run:
            typer.echo("Dry-run not yet implemented for new pipeline; skipping.")
            return

        pipeline = Pipeline(cfg, zapi=zapi, use_routing_cache=not no_cache)
        report = pipeline.run()

        typer.echo(f"Rendered {len(report.rendered)} maps")
        for rendered in report.rendered:
            typer.echo(f"  - {rendered.name} (id={rendered.target_id})")
        if explain:
            _print_explain(report.search_history)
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
    remove_assets: Annotated[
        bool,
        typer.Option(
            "--remove-assets",
            help="When --cleanup is set, also delete orphan Automap_* images.",
        ),
    ] = False,
    tag_prefix: Annotated[
        str, typer.Option("--tag-prefix", help="Tag key used to mark generated hosts")
    ] = _DEFAULT_TAG_PREFIX,
) -> None:
    """Generate or remove test data per the declarative ``topology_spec``."""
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
            renderer = ZabbixSysmapRenderer(
                zapi=zapi,
                automap_name_prefix=cfg.renderer.automap_name_prefix,
                automap_description_marker=cfg.renderer.automap_description_marker,
            )
            report = run_cleanup(
                zapi,
                renderer,
                map_marker=cfg.renderer.automap_description_marker,
                host_tag_key=tag_prefix,
                host_tag_value_prefix="true",
            )
            typer.echo(
                f"Cleanup complete: removed {len(report.map_report.removed_maps)} maps, "
                f"{report.hosts_removed} hosts."
            )
            if remove_assets:
                n_assets = remove_orphan_assets(zapi)
                typer.echo(f"Orphan Automap_* images removed: {n_assets}")
            if report.errors:
                for err in report.errors:
                    typer.echo(f"  ! {err}", err=True)
                raise typer.Exit(code=1)
            return

        if cfg.topology_spec is None:
            typer.echo(
                "config has no topology_spec; cannot generate. "
                "Add a topology_spec block to the config and retry.",
                err=True,
            )
            raise typer.Exit(code=1)

        writer = ZabbixHostWriter(zapi=zapi)
        # Import the synthetic monitoring templates (linux/windows/snmp) so
        # generated hosts get the bundled triggers — without these, host
        # status on the rendered map stays neutral regardless of metric values.
        template_ids = TemplateManager(zapi=zapi).ensure_templates()
        generator_obj = TopologyGenerator(
            writer=writer, tag_prefix=tag_prefix, template_ids=template_ids
        )
        results = generator_obj.generate(cfg.topology_spec)
        typer.echo(f"Created {len(results)} hosts.")
    finally:
        zapi.logout()


@app.command("metrics")
def push_metrics(
    config: Annotated[Path, typer.Option("--config", "-c")] = Path("config.yaml"),
    snapshot: Annotated[bool, typer.Option("--snapshot", help="Push one snapshot")] = False,
    loop: Annotated[bool, typer.Option("--loop", help="Push continuously")] = False,
    interval: Annotated[int, typer.Option("--interval", help="Loop interval in seconds")] = 60,
    seed: Annotated[int, typer.Option("--seed", help="Chaos seed 0-100")] = 0,
    tag_prefix: Annotated[
        str, typer.Option("--tag-prefix", help="Tag key used to find generated hosts")
    ] = _DEFAULT_TAG_PREFIX,
) -> None:
    """Push synthetic metrics to generated hosts."""
    cfg = _load_app_config(config)
    _setup_logging()

    if not snapshot and not loop:
        typer.echo("Specify --snapshot and/or --loop", err=True)
        raise typer.Exit(code=1)

    if not 0 <= seed <= 100:
        typer.echo(f"--seed must be 0-100, got {seed}", err=True)
        raise typer.Exit(code=1)

    zapi = _connect_app(cfg)
    try:
        pusher = MetricsPusher(zapi=zapi, seed=seed, tag_prefix=tag_prefix)
        if snapshot:
            typer.echo("Pushing metrics snapshot...")
            pusher.push_snapshot()
            typer.echo("Snapshot complete.")
        if loop:
            typer.echo(f"Starting metrics loop (interval={interval}s, seed={seed})...")
            pusher.push_loop(interval)
    finally:
        zapi.logout()


@app.command("clean-test-state")
def clean_test_state(
    config: Annotated[Path, typer.Option("--config", "-c", help="Path to config YAML")] = Path(
        "config.yaml"
    ),
    tag_prefix: Annotated[
        str, typer.Option("--tag-prefix", help="Tag value prefix marking test hosts")
    ] = "test-",
) -> None:
    """Pure-API non-destructive cleanup of test data.

    Deletes test-tagged hosts, marker-described maps, and orphan Automap_*
    images via the Zabbix API. No Docker actions; safe to run at any time.
    """
    cfg = _load_app_config(config)
    api = _connect_app(cfg)
    try:
        report = clean_test_data(
            api,
            tag_prefix=tag_prefix,
            map_marker=cfg.renderer.automap_description_marker,
        )
    finally:
        api.logout()
    typer.echo(
        f"hosts: -{report.hosts_removed} (skip {report.hosts_skipped}), "
        f"maps: -{report.maps_removed}, images: -{report.images_removed}"
    )
    if report.errors:
        for err in report.errors:
            typer.echo(f"  ERROR: {err}", err=True)
        raise typer.Exit(code=1)
