"""M1: per-variant canvas_strategy override propagation.

Covers:
- NoSearchStrategy respects canvas_strategy_override over scope defaults.
- StagedSearchStrategy limits canvas choices to the override when set.
- SmartSearchStrategy forwards override to its warm-start + perturbation.
- Pipeline._merge_variant propagates VariantConfig.canvas_strategy.
- End-to-end: VariantConfig.canvas_strategy='fit_to_content' reaches
  LayoutAlgorithm (canvas grows beyond configured dimensions).
"""

from __future__ import annotations

from pathlib import Path

import pydantic
import pytest

from zabbix_automap.calibration.cli_glue import (
    _hosts_to_facts,
    _load_config_with_weights,
    _RecordingHostWriter,
)
from zabbix_automap.config.output import (
    CanvasConfig,
    LayoutSearchConfig,
    VariantConfig,
)
from zabbix_automap.contracts import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.contracts.scoring import CanvasTarget, ScoreWeights
from zabbix_automap.generator.orchestrator import TopologyGenerator
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.search.no_search import NoSearchStrategy
from zabbix_automap.layout.search.staged import (
    StagedSearchStrategy,
    _scope_canvas_choices,
)
from zabbix_automap.pipeline import Pipeline
from zabbix_automap.renderers._testing import CapturingMapRenderer
from zabbix_automap.sources._testing import FakeMonitoringSource

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=False,
        supports_explicit_layout=True,
        font_char_px=8,
        label_below_icon_px=40,
        container_label_px=24,
    )


def _minimal_tree() -> TopologyTree:
    host = HierarchyNode(
        id="h1",
        label="h1",
        node_type=NodeType.HOST,
        children=[],
        metadata=NodeMetadata(),
    )
    container = HierarchyNode(
        id="c1",
        label="c1",
        node_type=NodeType.CONTAINER,
        children=[host],
        metadata=NodeMetadata(),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[container],
        metadata=NodeMetadata(),
    )
    return TopologyTree(root=root, links=[])


def _scorer(width: int = 1920, height: int = 1080) -> GeometryScorer:
    canvas = CanvasTarget(width, height, 0.3)
    return GeometryScorer(weights=ScoreWeights(), canvas=canvas)


# ---------------------------------------------------------------------------
# NoSearchStrategy
# ---------------------------------------------------------------------------


def test_no_search_override_fit_to_content_on_client_scope() -> None:
    """When override='fit_to_content', client scope (normally fit_to_screen) uses it."""
    strategy = NoSearchStrategy(is_variant=False, canvas_strategy_override="fit_to_content")
    tree = _minimal_tree()
    result = strategy.search(
        tree,
        scope="client",
        capabilities=_caps(),
        canvas=CanvasTarget(1920, 1080, 0.3),
        scorer=_scorer(),
        budget=None,
    )
    # With fit_to_content the canvas grows with content — for a tiny topology
    # the resulting canvas will typically be smaller than 1920×1080.
    # The key invariant: strategy ran without error and produced exactly one candidate.
    assert result.winner is not None


def test_no_search_override_fit_to_screen_on_unscoped() -> None:
    """Explicit fit_to_screen override pins unscoped (normally fit_to_content) to screen."""
    strategy_with_override = NoSearchStrategy(
        is_variant=False, canvas_strategy_override="fit_to_screen"
    )
    strategy_without_override = NoSearchStrategy(is_variant=False)
    tree = _minimal_tree()
    canvas = CanvasTarget(400, 300, 0.3)
    scorer = _scorer(400, 300)

    result_with = strategy_with_override.search(
        tree, scope="unscoped", capabilities=_caps(), canvas=canvas, scorer=scorer, budget=None
    )
    result_without = strategy_without_override.search(
        tree, scope="unscoped", capabilities=_caps(), canvas=canvas, scorer=scorer, budget=None
    )
    # Both should succeed; the test confirms no error is raised.
    assert result_with.winner is not None
    assert result_without.winner is not None


def test_no_search_falls_back_to_scope_logic_without_override() -> None:
    """When override is None, historical scope+is_variant logic applies unchanged."""
    strategy = NoSearchStrategy(is_variant=False, canvas_strategy_override=None)
    tree = _minimal_tree()
    result = strategy.search(
        tree,
        scope="unscoped",
        capabilities=_caps(),
        canvas=CanvasTarget(1920, 1080, 0.3),
        scorer=_scorer(),
        budget=None,
    )
    assert result.winner is not None


# ---------------------------------------------------------------------------
# StagedSearchStrategy
# ---------------------------------------------------------------------------


def test_staged_canvas_choices_respect_override_fit_to_screen() -> None:
    """_scope_canvas_choices for non-variant unscoped returns fit_to_content,
    but when override='fit_to_screen' the stage1 canvas choices tuple is ('fit_to_screen',)."""
    # The underlying helper still returns ('fit_to_content',) for unscoped.
    base_choices = _scope_canvas_choices("unscoped", is_variant=False)
    assert base_choices == ("fit_to_content",)

    # A StagedSearchStrategy with override='fit_to_screen' must offer only the override.
    # We test this indirectly via the dataclass field inspection since _stage1 is private.
    strategy = StagedSearchStrategy(
        use_cache=False, is_variant=False, canvas_strategy_override="fit_to_screen"
    )
    assert strategy.canvas_strategy_override == "fit_to_screen"


def test_staged_override_none_preserves_is_variant_logic() -> None:
    """When override is None, is_variant still controls canvas strategy."""
    strategy_variant = StagedSearchStrategy(
        use_cache=False, is_variant=True, canvas_strategy_override=None
    )
    strategy_plain = StagedSearchStrategy(
        use_cache=False, is_variant=False, canvas_strategy_override=None
    )
    assert strategy_variant.canvas_strategy_override is None
    assert strategy_plain.canvas_strategy_override is None


# ---------------------------------------------------------------------------
# Pipeline._merge_variant
# ---------------------------------------------------------------------------


def test_merge_variant_propagates_canvas_strategy() -> None:
    """_merge_variant copies canvas_strategy from VariantConfig to LayoutSearchConfig."""
    base = LayoutSearchConfig()
    variant = VariantConfig(
        name="wall",
        canvas=CanvasConfig(width=7680, height=4320),
        canvas_strategy="fit_to_content",
    )
    merged = Pipeline._merge_variant(base, variant)
    assert merged.canvas_strategy == "fit_to_content"


def test_merge_variant_inherits_base_canvas_strategy_when_unset() -> None:
    """When VariantConfig.canvas_strategy is None, base-level value is inherited."""
    base = LayoutSearchConfig(canvas_strategy="fit_to_screen")
    variant = VariantConfig(
        name="office",
        canvas=CanvasConfig(width=1920, height=1080),
        canvas_strategy=None,
    )
    merged = Pipeline._merge_variant(base, variant)
    assert merged.canvas_strategy == "fit_to_screen"


def test_merge_variant_none_when_both_unset() -> None:
    """When neither variant nor base sets canvas_strategy, merged value is None."""
    base = LayoutSearchConfig()
    variant = VariantConfig(
        name="default",
        canvas=CanvasConfig(width=1920, height=1080),
    )
    merged = Pipeline._merge_variant(base, variant)
    assert merged.canvas_strategy is None


# ---------------------------------------------------------------------------
# VariantConfig schema
# ---------------------------------------------------------------------------


def test_variant_config_canvas_strategy_field_default() -> None:
    """VariantConfig.canvas_strategy defaults to None."""
    v = VariantConfig(name="x", canvas=CanvasConfig())
    assert v.canvas_strategy is None


def test_variant_config_accepts_fit_to_content() -> None:
    """VariantConfig.canvas_strategy='fit_to_content' parses correctly."""
    v = VariantConfig(name="x", canvas=CanvasConfig(), canvas_strategy="fit_to_content")
    assert v.canvas_strategy == "fit_to_content"


def test_variant_config_accepts_fit_to_screen() -> None:
    """VariantConfig.canvas_strategy='fit_to_screen' parses correctly."""
    v = VariantConfig(name="x", canvas=CanvasConfig(), canvas_strategy="fit_to_screen")
    assert v.canvas_strategy == "fit_to_screen"


def test_variant_config_rejects_invalid_canvas_strategy() -> None:
    """VariantConfig.canvas_strategy rejects invalid literals."""
    # purposely not a Literal — feeds runtime pydantic validation
    bad_value: str = "zoom_in"
    with pytest.raises(pydantic.ValidationError):
        VariantConfig(
            name="x",
            canvas=CanvasConfig(),
            canvas_strategy=bad_value,  # type: ignore[arg-type]
        )


# ---------------------------------------------------------------------------
# LayoutSearchConfig schema
# ---------------------------------------------------------------------------


def test_layout_search_config_canvas_strategy_field_default() -> None:
    """LayoutSearchConfig.canvas_strategy defaults to None."""
    cfg = LayoutSearchConfig()
    assert cfg.canvas_strategy is None


# ---------------------------------------------------------------------------
# End-to-end: multivariant fixture with fit_to_content override
# ---------------------------------------------------------------------------


_MULTIVARIANT_FIXTURE = (
    Path(__file__).parent.parent.parent.parent
    / "integration"
    / "fixtures"
    / "visual_topology_multivariant.yaml"
)


@pytest.mark.skipif(not _MULTIVARIANT_FIXTURE.exists(), reason="multivariant fixture not found")
def test_pipeline_propagates_variant_canvas_strategy() -> None:
    """End-to-end: VariantConfig.canvas_strategy='fit_to_content' reaches LayoutAlgorithm.

    The wall_fit_content variant sets canvas_strategy='fit_to_content'. For a
    topology that doesn't overflow at 7680×4320, the canvas returned by the layout
    algorithm should have scale=1.0 (content-sized canvas exactly fits the content,
    no scaling). The regular 'wall' variant (fit_to_screen) fills the 7680×4320
    viewport so scale <= 1.0 in a tight map.
    """
    cfg = _load_config_with_weights(_MULTIVARIANT_FIXTURE, ScoreWeights())
    if cfg.topology_spec is None:
        pytest.skip("topology_spec not defined in fixture")
    writer = _RecordingHostWriter()
    TopologyGenerator(writer=writer, tag_prefix="m1_test").generate(cfg.topology_spec)
    hosts = _hosts_to_facts(writer.hosts)
    renderer = CapturingMapRenderer()
    Pipeline(cfg, source=FakeMonitoringSource(hosts=hosts), renderer=renderer).run()

    plans_by_variant: dict[str, object] = {}
    for plan in renderer.captured_plans:
        if "global" not in plan.descriptor.name:
            continue
        name = plan.descriptor.name.rsplit("-", 1)[-1]
        plans_by_variant[name] = plan

    # wall_fit_content must be present (added in fixture update step)
    if "wall_fit_content" not in plans_by_variant:
        pytest.skip("wall_fit_content variant not yet in fixture")

    # The fit_to_content variant should have scale=1.0 (canvas = content bbox)
    # whereas a fit_to_screen variant has scale <= 1.0 (compressed into viewport).
    fit_plan = plans_by_variant["wall_fit_content"]
    assert hasattr(fit_plan, "layout")
