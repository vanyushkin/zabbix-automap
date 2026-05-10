"""FixtureSpec + filesystem loader for calibration fixture YAMLs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class FixtureSpec:
    """A topology fixture used for calibration.

    Wraps a YAML path; the YAML itself is parsed lazily by the runner via
    AppConfig.model_validate. The fixture name is derived from the file
    stem so ``visual_topology.yaml`` becomes ``visual_topology``.
    """

    yaml_path: Path
    name: str

    @classmethod
    def from_path(cls, path: Path) -> FixtureSpec:
        """Construct a FixtureSpec from a YAML path; ``name`` is the file stem."""
        return cls(yaml_path=path, name=path.stem)


def load_fixtures(directory: Path) -> tuple[FixtureSpec, ...]:
    """Scan ``directory`` for ``*.yaml`` files; return sorted FixtureSpec tuple.

    Raises FileNotFoundError if directory is missing; ValueError if no YAMLs found.
    """
    if not directory.is_dir():
        raise FileNotFoundError(f"calibration fixture directory not found: {directory}")
    yaml_paths = sorted(directory.glob("*.yaml"))
    if not yaml_paths:
        raise ValueError(f"no .yaml fixtures in {directory}")
    return tuple(FixtureSpec.from_path(p) for p in yaml_paths)
