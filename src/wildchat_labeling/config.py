"""Load YAML configs into validated models."""

from __future__ import annotations

from pathlib import Path

import yaml

from .models import BackendConfig, RunManifest, SamplingConfig


def load_registry(path: Path) -> dict[str, BackendConfig]:
    raw = yaml.safe_load(path.read_text())
    return {k: BackendConfig(**v) for k, v in (raw.get("backends") or {}).items()}


def load_sampling(path: Path) -> SamplingConfig:
    return SamplingConfig(**yaml.safe_load(path.read_text()))


def load_run_manifest(path: Path) -> RunManifest:
    return RunManifest(**yaml.safe_load(path.read_text()))
