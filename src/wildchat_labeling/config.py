"""Load YAML configs into validated models."""

from __future__ import annotations

import os
from pathlib import Path

import yaml

from .models import BackendConfig, RunManifest, SamplingConfig


def load_registry(path: Path) -> dict[str, BackendConfig]:
    raw = yaml.safe_load(path.read_text())
    return {k: BackendConfig(**v) for k, v in (raw.get("backends") or {}).items()}


SALT_PLACEHOLDER = "REPLACE-BEFORE-REAL-RUN"
SALT_ENV = "WC_FAMILY_SALT"


def load_sampling(path: Path) -> SamplingConfig:
    """Load the sampling design. The family salt is overridden by $WC_FAMILY_SALT when set, so the
    real salt lives on the Pod, never in the committed YAML."""
    raw = yaml.safe_load(path.read_text())
    salt = os.environ.get(SALT_ENV)
    if salt:
        raw["family_salt"] = salt
    return SamplingConfig(**raw)


def salt_is_placeholder(cfg: SamplingConfig) -> bool:
    return cfg.family_salt == SALT_PLACEHOLDER


def load_run_manifest(path: Path) -> RunManifest:
    return RunManifest(**yaml.safe_load(path.read_text()))
