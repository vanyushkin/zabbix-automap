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

import dataclasses
import json
import logging
import random as random_module
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer
import yaml
from zabbix_utils import ZabbixAPI

from zabbix_automap.calibration import bayesian_search as _bayesian
from zabbix_automap.calibration import grid_search as _grid
from zabbix_automap.calibration import (
    load_default_space,
    load_search_space_from_yaml,
)
from zabbix_automap.calibration import random_search as _random
from zabbix_automap.calibration.base import CALIBRATORS
from zabbix_automap.calibration.cli_glue import make_evaluator
from zabbix_automap.calibration.contracts import (
    CalibrationResult,
    WeightSearchSpace,
)
from zabbix_automap.calibration.fixture import FixtureSpec, load_fixtures
from zabbix_automap.calibration.objective import CalibrationObjective
from zabbix_automap.calibration.runner import CalibrationRunner, PerFixtureEvaluator
from zabbix_automap.cleanup.automap_cleanup import remove_orphan_assets, run_cleanup
from zabbix_automap.cleanup.data import clean_test_data
from zabbix_automap.config.app import AppConfig
from zabbix_automap.config.output import CanvasConfig
from zabbix_automap.contracts import SearchResult
from zabbix_automap.contracts.scoring import ScoreWeights
from zabbix_automap.generator.metrics.pusher import MetricsPusher
from zabbix_automap.generator.metrics.template_manager import TemplateManager
from zabbix_automap.generator.orchestrator import TopologyGenerator
from zabbix_automap.generator.zabbix_host_writer import ZabbixHostWriter
from zabbix_automap.observability.doctor import (
    diagnose,
    format_doctor_json,
    format_doctor_text,
)
from zabbix_automap.observability.explain import (
    explain_fixture,
    format_explain_json,
    format_explain_text,
)
from zabbix_automap.observability.sensitivity import (
    format_sensitivity_json,
    format_sensitivity_text,
    run_sensitivity_sweep,
)
from zabbix_automap.pipeline import Pipeline
from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer

if TYPE_CHECKING:
    from zabbix_automap.observability.explain import FixtureExplain
    from zabbix_automap.pipeline import PipelineRunReport
    from zabbix_automap.renderers._testing import CapturingMapRenderer

# Module-level imports trigger CALIBRATORS registration via side effect;
# touch the names so ruff F401 sees them as used (suppression-free).
_ = (_bayesian, _grid, _random)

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
        typer.echo(f"    {name:<20} {winner_v:>12.1f} {min(values):>12.1f} {max(values):>12.1f}")


def _count_nodes_by_type(node: object) -> dict[str, int]:
    """Walk a ``HierarchyNode`` tree and count nodes by their ``NodeType`` value.

    Accepts ``object`` so callers need not import HierarchyNode; the function
    accesses attributes via ``getattr`` for forward-compatible duck-typing.
    """
    counts: dict[str, int] = {}

    def _walk(n: object) -> None:
        node_type = getattr(n, "node_type", None)
        if node_type is not None:
            key = str(node_type.value) if hasattr(node_type, "value") else str(node_type)
            counts[key] = counts.get(key, 0) + 1
        for child in getattr(n, "children", []):
            _walk(child)

    _walk(node)
    return counts


def _emit_dry_run_text(
    renderer: CapturingMapRenderer,
    report: PipelineRunReport,
) -> None:
    """Human-readable summary of render plans."""
    typer.echo(f"=== Dry run: {len(renderer.captured_plans)} render plan(s) ===\n")
    for plan in renderer.captured_plans:
        canvas = plan.descriptor.dimensions
        layout = plan.layout
        typer.echo(f"Map: {plan.descriptor.name}")
        typer.echo(f"  Canvas: {canvas.width}x{canvas.height}")
        typer.echo(f"  Scale: {layout.scale:.2f}, Icon: {layout.icon_size}px")
        counts = _count_nodes_by_type(layout.tree.root)
        types_str = ", ".join(f"{t}={counts[t]}" for t in sorted(counts)) or "(empty)"
        typer.echo(f"  Node types: {types_str}")
        link_count = len(layout.tree.links)
        typer.echo(f"  Links: {link_count}")
        typer.echo("")
    if report.errors:
        typer.echo(f"Errors during pipeline: {len(report.errors)}", err=True)
        for err in report.errors:
            typer.echo(f"  - {err}", err=True)
    typer.echo("Dry run complete — no API calls made.")


def _emit_dry_run_json(
    renderer: CapturingMapRenderer,
    report: PipelineRunReport,
) -> None:
    """Machine-readable JSON dump of render plans."""
    plans_out = []
    for plan in renderer.captured_plans:
        canvas = plan.descriptor.dimensions
        layout = plan.layout
        node_counts = _count_nodes_by_type(layout.tree.root)
        plans_out.append(
            {
                "name": plan.descriptor.name,
                "canvas_width": canvas.width,
                "canvas_height": canvas.height,
                "scale": layout.scale,
                "icon_size": layout.icon_size,
                "link_count": len(layout.tree.links),
                "node_types": node_counts,
            }
        )
    out = {
        "render_plans": plans_out,
        "errors": report.errors,
    }
    typer.echo(json.dumps(out, indent=2))


def _run_dry_map(
    cfg: AppConfig,
    *,
    json_output: bool,
    use_routing_cache: bool,
) -> None:
    """Run pipeline with CapturingMapRenderer; emit summary without writing to Zabbix.

    Note: dry-run still fetches hosts from the configured source (Zabbix API).
    Hermetic mode (no source either) is out of scope for v1 — use
    ``generate --dry-run`` (not yet implemented) for that use case.
    """
    from zabbix_automap.renderers._testing import CapturingMapRenderer

    if cfg.source.type == "zabbix" and (
        cfg.source.zabbix is None
        or (
            not cfg.source.zabbix.api_token
            and not (cfg.source.zabbix.user and cfg.source.zabbix.password)
        )
    ):
        typer.echo(
            "dry-run still requires a configured source to fetch hosts from. "
            "Provide api_token or user+password in the source.zabbix config block. "
            "To dry-run without any Zabbix connection, use "
            "`generate --dry-run` (NOT YET IMPLEMENTED).",
            err=True,
        )
        raise typer.Exit(code=1)

    renderer = CapturingMapRenderer()
    zapi = _connect_app(cfg)
    try:
        pipeline = Pipeline(cfg, zapi=zapi, renderer=renderer, use_routing_cache=use_routing_cache)
        report = pipeline.run()
    finally:
        zapi.logout()

    if json_output:
        _emit_dry_run_json(renderer, report)
    else:
        _emit_dry_run_text(renderer, report)

    if report.errors:
        raise typer.Exit(code=1)


@app.command("map")
def build_map(
    config: Annotated[Path, typer.Option("--config", "-c", help="Path to config YAML")] = Path(
        "config.yaml"
    ),
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Run pipeline end-to-end without calling Zabbix API; print summary.",
        ),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="(with --dry-run) emit machine-readable JSON instead of text"),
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

    if dry_run:
        _run_dry_map(cfg, json_output=json_output, use_routing_cache=not no_cache)
        return

    zapi = _connect_app(cfg)
    try:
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


def _resolve_strategy(strategy: str) -> None:
    """Validate the strategy name; exit with code 2 if unknown."""
    if strategy not in CALIBRATORS:
        typer.echo(
            f"unknown strategy: {strategy}; available: {sorted(CALIBRATORS)}",
            err=True,
        )
        raise typer.Exit(code=2)


def _build_rng(seed: int | None, fixture_specs: tuple[FixtureSpec, ...]) -> random_module.Random:
    """Build a deterministic ``Random`` from ``seed`` or fixture-set hash."""
    return random_module.Random(
        seed if seed is not None else hash(tuple(f.name for f in fixture_specs))
    )


def _compute_baselines(
    fixture_specs: tuple[FixtureSpec, ...],
    evaluator: PerFixtureEvaluator,
) -> dict[str, float]:
    """Run the evaluator at default ScoreWeights for every fixture; return scores."""
    typer.echo(f"calibrate: computing baselines on {len(fixture_specs)} fixtures...")
    baseline = {f.name: evaluator(ScoreWeights(), f.name).winner_score for f in fixture_specs}
    typer.echo(f"calibrate: baselines={baseline}")
    return baseline


def _run_calibration(
    *,
    strategy: str,
    budget: int,
    top_k: int,
    rng: random_module.Random,
    search_space: WeightSearchSpace,
    fixture_specs: tuple[FixtureSpec, ...],
    evaluator: PerFixtureEvaluator,
    pareto_collapse_penalty: float,
    axis_collapse_penalty: float,
    canvas_aspect_penalty: float,
    canvas_aspect_threshold: float,
) -> CalibrationResult:
    """Wire CalibrationObjective + CalibrationRunner; run the optimizer."""
    baseline = _compute_baselines(fixture_specs, evaluator)
    objective = CalibrationObjective(
        baseline=baseline,
        pareto_collapse_penalty=pareto_collapse_penalty,
        axis_collapse_penalty=axis_collapse_penalty,
        canvas_aspect_penalty=canvas_aspect_penalty,
        canvas_aspect_threshold=canvas_aspect_threshold,
    )
    runner = CalibrationRunner(
        fixtures=fixture_specs,
        objective=objective,
        per_fixture_evaluator=evaluator,
    )
    typer.echo(f"calibrate: running {strategy} for {budget} iterations...")
    return runner.run(
        calibrator=CALIBRATORS[strategy],
        space=search_space,
        budget=budget,
        top_k=top_k,
        rng=rng,
    )


def _emit_report(result: CalibrationResult, output: Path) -> None:
    """Serialise the result to ``output`` (JSON) and echo a one-line summary."""
    payload = CalibrationRunner.to_json_dict(result)
    output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    typer.echo(f"calibrate: report written to {output}")
    if result.top_candidates:
        best = result.top_candidates[0]
        typer.echo(f"calibrate: best objective_value={best.objective_value:.3f}")


def _parse_what_if(overrides: list[str]) -> ScoreWeights:
    """Parse ``["aspect_penalty=8000", "host_label_overlap=2.0"]`` into ScoreWeights.

    All fields keep their defaults except those listed in ``overrides``.
    Raises ``typer.Exit`` with code 1 on parse errors.
    """
    sw = ScoreWeights()
    sw_fields = {f.name for f in dataclasses.fields(sw)}
    updates: dict[str, float] = {}
    for item in overrides:
        if "=" not in item:
            typer.echo(f"--what-if: expected key=value, got {item!r}", err=True)
            raise typer.Exit(code=1)
        key, _, val_str = item.partition("=")
        key = key.strip()
        if key not in sw_fields:
            typer.echo(f"--what-if: unknown weight field {key!r}", err=True)
            raise typer.Exit(code=1)
        try:
            updates[key] = float(val_str)
        except ValueError:
            typer.echo(f"--what-if: cannot parse {val_str!r} as float for {key!r}", err=True)
            raise typer.Exit(code=1) from None
    return dataclasses.replace(sw, **updates)


def _filter_explain_by_map(
    result: FixtureExplain,
    substring: str,
) -> FixtureExplain:
    """Return a FixtureExplain with only the maps matching ``substring``."""
    matched = tuple(m for m in result.maps if substring in m.map_name)
    return dataclasses.replace(result, maps=matched)


@app.command("explain")
def explain_cmd(
    fixture: Annotated[Path, typer.Argument(help="Fixture YAML path")],
    map_name: Annotated[
        str | None,
        typer.Option("--map", help="Filter to one map (substring match)"),
    ] = None,
    json_output: Annotated[
        bool, typer.Option("--json", help="Machine-readable JSON output")
    ] = False,
    what_if: Annotated[
        list[str] | None,
        typer.Option(
            "--what-if",
            help="Override weights, e.g. aspect_penalty=8000 (repeatable)",
        ),
    ] = None,
    top_k: Annotated[
        int,
        typer.Option(help="Number of alt candidates to show"),
    ] = 3,
) -> None:
    """Per-fixture deep-dive: scoring breakdown + provenance trace."""
    weights = _parse_what_if(list(what_if)) if what_if else None  # what_if is None or list

    if not fixture.exists():
        typer.echo(f"Fixture not found: {fixture}", err=True)
        raise typer.Exit(code=1)

    try:
        result = explain_fixture(fixture, weights=weights, top_k_alts=top_k)
    except ValueError as exc:
        typer.echo(f"explain error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    if map_name is not None:
        result = _filter_explain_by_map(result, map_name)

    output = format_explain_json(result) if json_output else format_explain_text(result)
    typer.echo(output)


@app.command("doctor")
def doctor_cmd(
    fixture: Annotated[Path, typer.Argument(help="Fixture YAML path")],
    json_output: Annotated[
        bool, typer.Option("--json", help="Machine-readable JSON output")
    ] = False,
) -> None:
    """Run heuristic health check on a fixture and output suggested knob adjustments."""
    if not fixture.exists():
        typer.echo(f"Fixture not found: {fixture}", err=True)
        raise typer.Exit(code=1)

    try:
        result = explain_fixture(fixture)
    except ValueError as exc:
        typer.echo(f"doctor error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    diagnoses = diagnose(result)
    output = format_doctor_json(diagnoses) if json_output else format_doctor_text(diagnoses)
    typer.echo(output)


@app.command("sensitivity")
def sensitivity_cmd(
    fixture: Annotated[Path, typer.Argument(help="Fixture YAML path")],
    perturbation_pct: Annotated[
        float,
        typer.Option(
            "--perturbation-pct",
            help="Perturb each weight by ±this fraction (0 < value ≤ 1)",
        ),
    ] = 0.5,
    json_output: Annotated[
        bool, typer.Option("--json", help="Machine-readable JSON output")
    ] = False,
) -> None:
    """Auto-perturb each calibrated weight ±perturbation_pct; report Δ winner_score per map."""
    if not fixture.exists():
        typer.echo(f"Fixture not found: {fixture}", err=True)
        raise typer.Exit(code=1)

    try:
        report = run_sensitivity_sweep(fixture, perturbation_pct=perturbation_pct)
    except ValueError as exc:
        typer.echo(f"sensitivity error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    output = format_sensitivity_json(report) if json_output else format_sensitivity_text(report)
    typer.echo(output)


@app.command("calibrate")
def calibrate_cmd(
    strategy: Annotated[
        str,
        typer.Option(
            "--strategy",
            help="Optimizer: bayesian | grid | random",
        ),
    ] = "bayesian",
    budget: Annotated[
        int,
        typer.Option("--budget", help="Number of candidates to evaluate"),
    ] = 50,
    space: Annotated[
        Path | None,
        typer.Option(
            "--space",
            help=(
                "Path to YAML defining WeightSearchSpace bounds "
                "(default: shipped default_space.yaml)"
            ),
        ),
    ] = None,
    fixtures: Annotated[
        Path,
        typer.Option(
            "--fixtures",
            help="Directory of fixture YAMLs",
        ),
    ] = Path("tests/integration/fixtures"),
    top_k: Annotated[
        int,
        typer.Option("--top-k", help="Number of top candidates to keep in the report"),
    ] = 5,
    validate_top_n: Annotated[
        int,
        typer.Option(
            "--validate-top-n",
            help="Run Playwright validation on top-N candidates (0 = skip)",
        ),
    ] = 0,
    output: Annotated[
        Path,
        typer.Option("--output", help="JSON report path"),
    ] = Path("calibration_report.json"),
    seed: Annotated[
        int | None,
        typer.Option("--seed", help="Random seed; default: deterministic from fixture set hash"),
    ] = None,
    pareto_collapse_penalty: Annotated[
        float,
        typer.Option(
            "--pareto-collapse-penalty",
            help="Penalty when every fixture's front collapses",
        ),
    ] = 100.0,
    axis_collapse_penalty: Annotated[
        float,
        typer.Option(
            "--axis-collapse-penalty",
            help="Penalty when any axis has zero variance",
        ),
    ] = 50.0,
    canvas_aspect_penalty: Annotated[
        float,
        typer.Option(
            "--canvas-aspect-penalty",
            help="Penalty per unit of winner aspect deviation beyond threshold",
        ),
    ] = 5.0,
    canvas_aspect_threshold: Annotated[
        float,
        typer.Option(
            "--canvas-aspect-threshold",
            help="Aspect-deviation threshold below which no penalty is applied",
        ),
    ] = 0.3,
) -> None:
    """Run closed-loop calibration of ScoreWeights across the fixture set."""
    _resolve_strategy(strategy)
    search_space = load_search_space_from_yaml(space) if space is not None else load_default_space()
    fixture_specs = load_fixtures(fixtures)
    evaluator = make_evaluator({f.name: f.yaml_path for f in fixture_specs})
    rng = _build_rng(seed, fixture_specs)
    result = _run_calibration(
        strategy=strategy,
        budget=budget,
        top_k=top_k,
        rng=rng,
        search_space=search_space,
        fixture_specs=fixture_specs,
        evaluator=evaluator,
        pareto_collapse_penalty=pareto_collapse_penalty,
        axis_collapse_penalty=axis_collapse_penalty,
        canvas_aspect_penalty=canvas_aspect_penalty,
        canvas_aspect_threshold=canvas_aspect_threshold,
    )
    if validate_top_n > 0:
        typer.echo(
            f"calibrate: WARNING --validate-top-n={validate_top_n} is reserved for a "
            "future iteration and currently has no effect. Run the standalone harness "
            "via `.venv/bin/pytest tests/integration/calibration/test_validation_harness.py` "
            "for now (requires a dumped SVG artefact under tests/integration/screenshots/latest/).",
            err=True,
        )
    _emit_report(result, output)
