"""Configuration loader for the FHIR Clinical Data Warehouse."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


def get_repo_root() -> Path:
    """Return the repository root directory."""
    return Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class PipelineConfig:
    """Typed pipeline configuration resolved relative to the repository root."""

    repo_root: Path
    raw: dict[str, Any]

    @property
    def synthea_seed(self) -> int:
        return int(self.raw["synthea"]["seed"])

    @property
    def synthea_population(self) -> int:
        return int(self.raw["synthea"]["population"])

    @property
    def synthea_test_population(self) -> int:
        return int(self.raw["synthea"]["test_population"])

    @property
    def synthea_ci_population(self) -> int:
        return int(self.raw["synthea"]["ci_population"])

    @property
    def synthea_jar_url(self) -> str:
        return str(self.raw["synthea"]["jar_url"])

    def path(self, key: str) -> Path:
        """Resolve a configured relative path against the repository root."""
        return self.repo_root / self.raw["paths"][key]


def load_config(config_path: Path | None = None) -> PipelineConfig:
    """Load pipeline configuration from YAML."""
    repo_root = get_repo_root()
    target = config_path or (repo_root / "config" / "pipeline.yaml")
    with target.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    return PipelineConfig(repo_root=repo_root, raw=raw)
