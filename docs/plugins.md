# Plugin Authoring Guide

This document is a hands-on guide to writing plugins. The pipeline exposes five
extension points; each is a Python `Protocol`, and adding a new plugin is one
new file plus a one-line registration in a registry dict.

All examples below are copy-paste-runnable, mypy-strict-clean, and contain no
suppressions (`# type: ignore` / `# noqa` / `# pylint: disable` / `# nosec` are
forbidden in source code — see `CLAUDE.md`).

## Common rules

- `from __future__ import annotations` at the top of every plugin file.
- Plugins import their typed inputs/outputs from `zabbix_automap.contracts`.
- Every function and method is fully type-annotated.
- pydantic models are used for params/configs that come from YAML; frozen
  `@dataclass` is used for everything else.

## 1. `TopologyRule`

### What it does

A topology rule reads `EnrichedHost`s and mutates the `TopologyTree` via the
high-level `TopologyContext` DSL. The engine runs all enabled rules in priority
order (lowest first), wraps each rule in `with ctx.rule(name): ...` so node
provenance is recorded automatically, and isolates per-rule failures.

### Protocol

```python
from typing import Protocol, runtime_checkable
from pydantic import BaseModel
from zabbix_automap.contracts import EnrichedHost
from zabbix_automap.topology.context import TopologyContext


@runtime_checkable
class TopologyRule(Protocol):
    name: str
    priority: int
    description: str

    def applies_to(self, hosts: list[EnrichedHost]) -> bool: ...
    def execute(self, ctx: TopologyContext, params: BaseModel) -> None: ...
```

### Example: highlight problem hosts

A rule that prefixes the labels of hosts with a `problem` tag so they stand out
on the rendered map.

```python
# src/zabbix_automap/topology/rules/highlight_problem_hosts.py
from __future__ import annotations

from pydantic import BaseModel, Field

from zabbix_automap.contracts import EnrichedHost
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class HighlightProblemHostsParams(BaseModel):
    tag_key: str = "problem"
    tag_value: str = "true"
    label_prefix: str = Field(default="[PROBLEM] ")


class HighlightProblemHostsRule:
    name: str = "highlight.problem_hosts"
    priority: int = 900
    description: str = "Prefix labels of tagged problem hosts"

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        return len(hosts) > 0

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        cfg = coerce_params(params, HighlightProblemHostsParams, self.name)
        problem_ids: set[str] = {
            host.raw.host_id
            for host in ctx.hosts
            if cfg.tag_value in host.raw.tags.get(cfg.tag_key, [])
        }
        for node in ctx.find_nodes():
            host = node.metadata.host
            if host is not None and host.raw.host_id in problem_ids:
                node.label = f"{cfg.label_prefix}{node.label}"
```

### Where to register

`src/zabbix_automap/topology/rules/__init__.py`:

```python
from zabbix_automap.topology.rules.highlight_problem_hosts import (
    HighlightProblemHostsParams,
    HighlightProblemHostsRule,
)

RULES["highlight.problem_hosts"] = HighlightProblemHostsRule
```

Also register the params class in `pipeline.py::_PARAMS_FOR` so YAML config can
reference it:

```python
_PARAMS_FOR["highlight.problem_hosts"] = HighlightProblemHostsParams
```

YAML usage:

```yaml
topology:
  rules:
    - rule: highlight.problem_hosts
      params:
        label_prefix: "!! "
```

### How to test

Mirror existing patterns in `tests/unit/topology/rules/`. Build a
`TopologyContext` with a small `EnrichedHost` list and a hand-built tree, run
`rule.execute(ctx, params)`, and assert on the mutated tree.

## 2. `MetadataSource`

### What it does

A `MetadataSource` resolves one semantic field (e.g. `location`, `role`) from
one mechanism (inventory field, tag, host group, …) for a single host. The
`FieldResolver` chains multiple sources, returning the first non-`None` value
(unless `multi=True`, which collects them all).

### Protocol

```python
from typing import Protocol, runtime_checkable
from zabbix_automap.contracts import RawHostFacts, ResolvedField


@runtime_checkable
class MetadataSource(Protocol):
    type_name: str
    default_confidence: float

    def resolve(self, host: RawHostFacts) -> ResolvedField[object] | None: ...
```

### Example: read from a `.env`-style mapping file

A source that loads a `KEY=value` text file once at startup and looks up each
host's `technical_name` to find its value.

```python
# src/zabbix_automap/enrichment/sources/env_file.py
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from zabbix_automap.contracts import RawHostFacts, ResolvedField


@dataclass(frozen=True)
class EnvFileConfig:
    path: Path
    default_confidence: float = 0.8


class EnvFileSource:
    type_name: str = "env_file"

    def __init__(self, config: EnvFileConfig) -> None:
        self._config = config
        self.default_confidence = config.default_confidence
        self._mapping: dict[str, str] = self._load(config.path)

    @staticmethod
    def _load(path: Path) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, _, value = stripped.partition("=")
            mapping[key.strip()] = value.strip()
        return mapping

    def resolve(self, host: RawHostFacts) -> ResolvedField[object] | None:
        value = self._mapping.get(host.technical_name)
        if value is None:
            return None
        return ResolvedField(
            value=value,
            source=f"env_file:{self._config.path.name}",
            confidence=self.default_confidence,
        )
```

### Where to register

For built-in sources used by config-driven enrichment, also add a pydantic
config class in `config/enrichment.py` and a builder lambda in
`pipeline.py::_METADATA_SOURCE_BUILDERS`. For ad-hoc plugin use (e.g. a private
fork) you can construct the source directly and pass it to `FieldResolver`
without touching the registries.

### How to test

Mirror `tests/unit/enrichment/sources/`. Build `RawHostFacts` fixtures, call
`source.resolve(host)`, assert the returned `ResolvedField` (or `None`).

## 3. `PrimitiveFactory`

### What it does

Generator-side counterpart to `TopologyRule`. A `PrimitiveFactory` consumes a
`TopologyPrimitive` and creates matching hosts in the monitoring system via
`ctx.writer` (a `MonitoringHostWriter`). Factories tag every host with
`automap.primitive=<type>` so round-trip detection works on the builder side.

### Protocol

```python
from typing import Protocol, runtime_checkable
from zabbix_automap.contracts import TopologyPrimitive
from zabbix_automap.generator.factories.base import CreatedHost, GeneratorContext


@runtime_checkable
class PrimitiveFactory(Protocol):
    primitive_type: type[TopologyPrimitive]

    def generate(
        self, ctx: GeneratorContext, primitive: TopologyPrimitive
    ) -> list[CreatedHost]: ...
```

### Example: a single-host primitive (load balancer)

```python
# src/zabbix_automap/contracts/primitives_extra.py  (or extend primitives.py)
from __future__ import annotations
from typing import Literal
from zabbix_automap.contracts.primitives import TopologyPrimitive


class LoadBalancerPrimitive(TopologyPrimitive):
    type: Literal["load_balancer"] = "load_balancer"
    backend_count: int = 0


# src/zabbix_automap/generator/factories/load_balancer.py
from __future__ import annotations

from zabbix_automap.contracts import TopologyPrimitive
from zabbix_automap.contracts.primitives_extra import LoadBalancerPrimitive
from zabbix_automap.generator.factories.base import (
    CreatedHost,
    GeneratorContext,
)


class LoadBalancerFactory:
    primitive_type: type[TopologyPrimitive] = LoadBalancerPrimitive

    def generate(
        self, ctx: GeneratorContext, primitive: TopologyPrimitive
    ) -> list[CreatedHost]:
        if not isinstance(primitive, LoadBalancerPrimitive):
            raise TypeError(
                f"LoadBalancerFactory expected LoadBalancerPrimitive, "
                f"got {type(primitive).__name__}"
            )

        hostname = f"lb-{ctx.city.lower()[:3]}"
        group_id = ctx.writer.ensure_group("LoadBalancers")
        tags: dict[str, list[str]] = {
            "automap.primitive": ["load_balancer"],
            "automap.backend_count": [str(primitive.backend_count)],
        }
        if ctx.client is not None:
            tags["client"] = [ctx.client]

        host_id = ctx.writer.create_host(
            hostname=hostname,
            visible_name=hostname,
            group_ids=[group_id],
            inventory={
                "type": "load_balancer",
                "location": ctx.location,
                "site_city": ctx.city,
            },
            macros={},
            tag_prefix=ctx.tag_prefix,
            ip="10.99.0.10",
            template_ids=[],
            tags=tags,
        )
        return [CreatedHost(host_id=host_id, technical_name=hostname)]
```

### Where to register

`src/zabbix_automap/generator/factories/__init__.py`:

```python
from zabbix_automap.generator.factories.load_balancer import LoadBalancerFactory

FACTORIES["load_balancer"] = LoadBalancerFactory
```

You will normally also want a matching `TopologyRule` so the builder reconstructs
the primitive from the tagged hosts on round-trip.

### How to test

Mirror `tests/unit/generator/factories/`. Use a `FakeMonitoringHostWriter` (or
`MagicMock` typed against the Protocol), call `factory.generate(ctx, primitive)`,
assert the writer received the expected `create_host` calls and the right tags
were stamped.

## 4. `MonitoringSource`

### What it does

Adapter to a monitoring system. Bulk-fetches hosts (one API call), batches item
lookup, resolves macros, reports health. The Zabbix adapter
(`sources/zabbix.py`) is the production implementation; the in-memory
`FakeMonitoringSource` (`sources/_testing.py`) is the unit-test substitute.

### Protocol

```python
from typing import Protocol, runtime_checkable
from zabbix_automap.contracts import HostItem, RawHostFacts
from zabbix_automap.sources.base import HostQuery, SourceHealth


@runtime_checkable
class MonitoringSource(Protocol):
    name: str

    def fetch_hosts(self, query: HostQuery) -> list[RawHostFacts]: ...

    def fetch_items(
        self, host_ids: list[str], key_prefixes: list[str]
    ) -> dict[str, list[HostItem]]: ...

    def resolve_macro(self, host_id: str, macro_name: str) -> str | None: ...

    def health_check(self) -> SourceHealth: ...
```

### Example: stub source returning a hardcoded list

Useful for demos, fixtures, or as the seed for a future Prometheus adapter.

```python
# src/zabbix_automap/sources/stub.py
from __future__ import annotations

from dataclasses import dataclass, field

from zabbix_automap.contracts import HostItem, RawHostFacts
from zabbix_automap.sources.base import HostQuery, SourceHealth


@dataclass
class StubMonitoringSource:
    name: str = "stub"
    hosts: list[RawHostFacts] = field(default_factory=list)
    macros: dict[tuple[str, str], str] = field(default_factory=dict)

    def fetch_hosts(self, query: HostQuery) -> list[RawHostFacts]:
        result = list(self.hosts)
        if query.groups is not None:
            wanted = set(query.groups)
            result = [h for h in result if wanted & set(h.groups)]
        return result

    def fetch_items(
        self, host_ids: list[str], key_prefixes: list[str]
    ) -> dict[str, list[HostItem]]:
        wanted = set(host_ids)
        out: dict[str, list[HostItem]] = {}
        for host in self.hosts:
            if host.host_id not in wanted:
                continue
            matching = [
                item
                for item in host.items
                if any(item.key.startswith(p) for p in key_prefixes)
            ]
            if matching:
                out[host.host_id] = matching
        return out

    def resolve_macro(self, host_id: str, macro_name: str) -> str | None:
        return self.macros.get((host_id, macro_name))

    def health_check(self) -> SourceHealth:
        return SourceHealth(available=True, version="stub-1.0", latency_ms=0.0)
```

### Where to register

`src/zabbix_automap/sources/__init__.py`:

```python
from zabbix_automap.sources.stub import StubMonitoringSource

SOURCES["stub"] = StubMonitoringSource
```

When using a non-Zabbix source via `Pipeline`, construct the source explicitly
and pass it via the `source=` keyword:

```python
pipeline = Pipeline(cfg, source=StubMonitoringSource(hosts=...))
```

### How to test

Mirror `tests/unit/sources/test_testing.py`. The `FakeMonitoringSource` itself
demonstrates the interface; your stub can be tested by feeding it fixtures and
asserting `fetch_hosts(query)` returns the expected `RawHostFacts`.

## 5. `MapRenderer`

### What it does

Translates a `RenderPlan` into target-system API calls. Idempotent: re-running
with the same plan yields the same `RenderedMap`. Implements `cleanup(marker)`
that only removes maps carrying the marker (audit-safety guarantee — never
touch maps the user created).

### Protocol

```python
from typing import Protocol, runtime_checkable
from zabbix_automap.contracts import (
    CleanupReport,
    RenderedMap,
    RendererCapabilities,
    RenderPlan,
)


@runtime_checkable
class MapRenderer(Protocol):
    name: str

    def render(self, plan: RenderPlan) -> RenderedMap: ...
    def cleanup(self, marker: str) -> CleanupReport: ...
    def capabilities(self) -> RendererCapabilities: ...
```

### Example: write the plan as JSON to disk

A renderer that emits one JSON file per map. Useful for CI snapshot diffs and
for migrating plans into other map systems.

```python
# src/zabbix_automap/renderers/json_file.py
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from zabbix_automap.contracts import (
    CleanupReport,
    RenderedMap,
    RendererCapabilities,
    RenderPlan,
)


class JsonFileRenderer:
    name: str = "json_file"

    def __init__(self, output_dir: Path) -> None:
        self._output_dir = output_dir
        self._output_dir.mkdir(parents=True, exist_ok=True)

    def render(self, plan: RenderPlan) -> RenderedMap:
        path = self._output_dir / f"{plan.descriptor.name}.json"
        payload = {
            "name": plan.descriptor.name,
            "marker": plan.descriptor.automap_marker,
            "canvas": asdict(plan.layout.canvas),
            "icon_size": plan.layout.icon_size,
            "scale": plan.layout.scale,
            "elements": {
                node_id: asdict(visual)
                for node_id, visual in plan.element_visuals.items()
            },
            "links": [
                {"endpoints": list(key), **asdict(visual)}
                for key, visual in plan.link_visuals.items()
            ],
        }
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return RenderedMap(target_id=str(path), name=plan.descriptor.name, url=None)

    def cleanup(self, marker: str) -> CleanupReport:
        removed: list[str] = []
        skipped: list[str] = []
        errors: list[str] = []
        for path in self._output_dir.glob("*.json"):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                errors.append(f"{path}: {exc}")
                continue
            if payload.get("marker") == marker:
                path.unlink()
                removed.append(str(path))
            else:
                skipped.append(str(path))
        return CleanupReport(
            removed_maps=removed, skipped_maps=skipped, errors=errors
        )

    def capabilities(self) -> RendererCapabilities:
        return RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=False,
            max_elements_per_map=None,
            supports_dynamic_metrics=False,
            supports_explicit_layout=True,
        )
```

### Where to register

`src/zabbix_automap/renderers/__init__.py`:

```python
from zabbix_automap.renderers.json_file import JsonFileRenderer

RENDERERS["json_file"] = JsonFileRenderer
```

When using a non-Zabbix renderer via `Pipeline`, pass it explicitly:

```python
pipeline = Pipeline(cfg, renderer=JsonFileRenderer(Path("./out")))
```

### How to test

Mirror `tests/unit/renderers/`. Build a small `RenderPlan` fixture, call
`renderer.render(plan)`, and assert on the side-effect (file content, captured
API calls, etc.). Test `cleanup(marker)` with both matching and non-matching
items present to verify the audit-safety guarantee.

## 6. `LayoutSearchStrategy`

### What it does

A `LayoutSearchStrategy` explores the layout-parameter space
(`max_columns`, `lane_strategy`, …) and routing-strategy choices for one
(scope, variant) pair, scoring each candidate via `GeometryScorer` and
returning the lowest-scoring `SearchResult`. The pipeline calls one
strategy per (scope, variant), so different scopes can run different
strategies and the same topology can be rendered to multiple canvases
with `variants:` in `per_scope_layout_search`.

### Built-in strategies

- `off` — `NoSearchStrategy`. Single-shot, picks the legacy default
  layout/routing combo. Fastest. Recommended production default until
  per-scope canvas defaults are revisited (see
  `docs/superpowers/notes/iterative-layout-findings.md`).
- `staged` — `StagedSearchStrategy`. 2-stage deterministic search:
  enumerate layout candidates with a cheap routing strategy, then
  escalate routing on the top-K. Same input always yields the same
  output.
- `smart` — `SmartSearchStrategy`. Warm-starts from `staged`, then runs
  a simulated-annealing-lite perturbation pass. Spends more time, may
  find harder cases. Non-deterministic unless the caller passes a seeded
  `random.Random`.

### Protocol

```python
from typing import Literal, Protocol, runtime_checkable

from zabbix_automap.contracts import (
    RendererCapabilities,
    SearchBudget,
    SearchResult,
    TopologyTree,
)
from zabbix_automap.contracts.scoring import CanvasTarget
from zabbix_automap.layout.scoring import GeometryScorer

Scope = Literal["client", "admin", "unscoped"]


@runtime_checkable
class LayoutSearchStrategy(Protocol):
    name: str

    def search(
        self,
        tree: TopologyTree,
        *,
        scope: Scope,
        capabilities: RendererCapabilities,
        canvas: CanvasTarget,
        scorer: GeometryScorer,
        budget: SearchBudget,
    ) -> SearchResult: ...
```

### Where to register

`src/zabbix_automap/layout/search/__init__.py`:

```python
from zabbix_automap.layout.search.my_strategy import MyStrategy

SEARCHES["my_strategy"] = MyStrategy
```

Then reference by name from YAML:

```yaml
output:
  layout_search:
    strategy: my_strategy
```

### How to test

Mirror `tests/unit/layout/search/`. Build a small `TopologyTree`
fixture, instantiate your strategy, call `strategy.search(tree, ...)`,
and assert on the returned `SearchResult` (`score`, `layout`,
`iterations`, `plateau_reached`).

Two general invariants are already covered by the suite:

- `tests/unit/layout/search/test_search_invariants.py` — Hypothesis
  property test: `smart.score <= staged.score` whenever a strategy
  warm-starts from staged. If your strategy warm-starts from staged it
  will be picked up automatically.
- `tests/unit/layout/search/test_staged_determinism.py` — calling the
  same strategy twice on the same tree must return byte-identical
  `SearchResult`s. Required for any deterministic strategy.

See `staged.py` and `smart.py` for reference implementations.

## Appendix: registry summary

| Plugin | Registry | File |
|---|---|---|
| `MonitoringSource` | `SOURCES` | `src/zabbix_automap/sources/__init__.py` |
| `MetadataSource` | `METADATA_SOURCES` | `src/zabbix_automap/enrichment/sources/__init__.py` |
| `TopologyRule` | `RULES: dict[str, RuleSpec]` (`RuleSpec` carries both `rule_cls` and `params_cls`) | `src/zabbix_automap/topology/rules/__init__.py` |
| `MapRenderer` | `RENDERERS` | `src/zabbix_automap/renderers/__init__.py` |
| `PrimitiveFactory` | `FACTORIES` | `src/zabbix_automap/generator/factories/__init__.py` |
| `LayoutSearchStrategy` | `SEARCHES` | `src/zabbix_automap/layout/search/__init__.py` |

A `LayoutAlgorithm` Protocol exists at `src/zabbix_automap/layout/base.py` but
has no central registry yet — `AdaptiveLayoutAlgorithm` is the only built-in.
Custom layout algorithms can be wired via `Pipeline` extension or by editing
`pipeline.py::run` directly until a registry is added.

## Declarative rules

For simple groupings that do not warrant a new Python rule file, the
`declarative` rule type lets users add custom topology behaviour from YAML.

### Example

```yaml
topology:
  rules:
    - rule: declarative
      params:
        name: "ha_pair"
        priority: 150
        match:
          role: "router"
          tag: {ha_pair: "true"}
        action:
          group_by: "tag.ha_pair_id"
          create_container:
            label_template: "HA Pair: ${group_value}"
```

### Supported fields

#### `match`

| Key | Type | Notes |
|---|---|---|
| `role` | `string | null` | Matches `host.role.value`. |
| `tag` | `dict[str, str] | null` | All entries must hold (logical AND). Multi-tag matching is one pair per rule in v1. |

#### `action`

| Key | Type | Notes |
|---|---|---|
| `group_by` | `string` | One of: `"location"`, `"city"`, `"role"`, `"segment"`, `"tag.<key>"`, `"extras.<key>"`. |
| `create_container.label_template` | `string` | `string.Template` with `${group_value}` plus any defined semantic field on the matched host (`${location}`, `${city}`, `${role}`, `${segment}`). Unknown placeholders pass through unchanged via `safe_substitute`. |

### Limitations (v1)

- No link actions — declarative rules can only create containers and move hosts.
- No multi-tag matching — only one `tag: {key: value}` pair per match clause.
- No predicate functions — only equality matches on role/tag/group_by.

For richer behaviour, write a Python rule and register it in `RULES`.

### NodeMetadata.kind is required

Every rule that creates a node via `ctx.add_node(...)` or
`ctx.ensure_container(...)` MUST set `NodeMetadata.kind` to a stable string
identifying the structural class of the node. Default render policy and
downstream rules rely on `kind` to locate nodes without parsing labels.

Conventions in use:

- `kind="city"` — top-level location container.
- `kind="hypervisor_cluster"` — hypervisor cluster container.
- `kind="dedicated_servers"` — dedicated servers container (count > 1).
- `kind="subnet_localnet"` — localnet cloud node inside a subnet container.
- `kind="internet_cloud"` — `:wan` or `:edge` Internet cloud node.

When extending the vocabulary, keep `kind` snake_case and document the new
value here.
