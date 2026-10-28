from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))


@pytest.fixture(scope="session")
def fixture_source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    spec = importlib.util.spec_from_file_location(
        "generate", REPO / "fixtures" / "synthetic" / "generate.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = tmp_path_factory.mktemp("fx") / "source"
    mod.generate(out, n=200, seed=11)
    return out


@pytest.fixture(scope="session")
def revision() -> str:
    return "synthetic0000000000000000000000000000000"


@pytest.fixture(scope="session")
def registry():
    from wildchat_labeling.config import load_registry

    return load_registry(REPO / "configs" / "model_registry.yaml")


@pytest.fixture(scope="session")
def specs():
    from wildchat_labeling.specs.loader import load_specs

    return load_specs(REPO / "policies")


@pytest.fixture(scope="session")
def sampling_cfg():
    from wildchat_labeling.config import load_sampling
    from wildchat_labeling.models import Split

    cfg = load_sampling(REPO / "configs" / "sampling.yaml")
    return cfg.model_copy(
        update={"counts": {Split.smoke: 8, Split.survey: 40, Split.confirmation: 20}}
    )
