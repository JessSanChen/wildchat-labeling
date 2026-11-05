"""Fail-closed preflight. Every check returns (name, ok, detail); any failure blocks a real run."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from .models import BackendConfig, RunManifest, Split
from .sampling.plan import (
    LOCK_FILE,
    MAX_UNCHUNKED_ROWS,
    chunk_count,
    manifest_dir,
    manifest_row_count,
)
from .specs.loader import Spec
from .storage.s3 import S3Sync

REAL_SHARD_COUNT = 127
REAL_REVISION = "462d2dc4d4189436bc0d54313b4fd925f1fe93eb"


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


def run_preflight(
    manifest: RunManifest | None,
    registry: dict[str, BackendConfig],
    specs: dict[str, Spec],
    source_dir: Path | None,
    manifests_root: Path,
    fixtures: bool,
    vllm_models: list[str] | None = None,
) -> list[Check]:
    checks: list[Check] = []

    if manifest is None:
        checks.append(
            Check("run manifest", False, "no run manifest given; real runs need an approved one")
        )
        return checks
    checks.append(Check("run manifest parsed", True, manifest.run_id))
    if not fixtures:
        checks.append(
            Check("manifest approved_by", bool(manifest.approved_by.strip()), "empty approved_by")
        )
        checks.append(
            Check(
                "source revision pinned",
                manifest.source_revision == REAL_REVISION,
                manifest.source_revision,
            )
        )

    # data root
    if source_dir is None or not source_dir.exists():
        checks.append(Check("source dir exists", False, str(source_dir)))
    else:
        shards = list(source_dir.glob("**/*.parquet"))
        want = None if fixtures else REAL_SHARD_COUNT
        ok = len(shards) > 0 and (want is None or len(shards) == want)
        checks.append(Check("shard count", ok, f"{len(shards)} shards (expected {want or '>0'})"))

    # confirmation lock
    conf_dir = manifest_dir(manifests_root, manifest.sample_version, Split.confirmation)
    if conf_dir.exists():
        checks.append(Check("confirmation locked", (conf_dir / LOCK_FILE).exists(), str(conf_dir)))
    if manifest.split == Split.confirmation:
        checks.append(
            Check(
                "split is not confirmation", False, "development commands cannot run confirmation"
            )
        )

    # chunking: a large split must be run one chunk at a time, and a chunk run names its chunk
    if manifest.split != Split.confirmation:
        try:
            n_rows = manifest_row_count(manifests_root, manifest.sample_version, manifest.split)
        except OSError:  # no manifest yet; `run` reports that itself
            n_rows = None
        if manifest.chunk is None:
            if n_rows is not None and n_rows > MAX_UNCHUNKED_ROWS:
                checks.append(
                    Check(
                        "chunk named for large split",
                        False,
                        f"{n_rows} rows (over {MAX_UNCHUNKED_ROWS}); add chunk: {{index, size}}",
                    )
                )
        else:
            c = manifest.chunk
            if n_rows is not None:
                n_chunks = chunk_count(n_rows, c.size)
                checks.append(
                    Check(
                        "chunk index in range",
                        c.index < n_chunks,
                        f"chunk {c.index} of {n_chunks} (size {c.size})",
                    )
                )
            # One run per chunk: a reused run_id would mix two chunks in one ledger.
            suffix = f"-c{c.index:04d}"
            checks.append(
                Check("run_id names its chunk", manifest.run_id.endswith(suffix), f"want {suffix}")
            )

    # backends, specs, pins, credentials
    for b in manifest.backends:
        cfg = registry.get(b)
        if cfg is None:
            checks.append(Check(f"backend {b} in registry", False))
            continue
        for s in cfg.specs:
            if s == "native":
                continue
            spec = specs.get(s)
            if spec is None:
                checks.append(Check(f"spec {s} present", False))
            elif not fixtures:
                checks.append(Check(f"spec {s} pinned", spec.is_pinned(), f"status={spec.status}"))
        if not fixtures:
            pinned = (cfg.revision if cfg.provider == "vllm" else cfg.snapshot) is not None
            checks.append(
                Check(f"backend {b} model pinned", pinned or cfg.provider == "mock", cfg.model)
            )
            if cfg.provider == "anthropic":
                checks.append(
                    Check("ANTHROPIC_API_KEY set", bool(os.environ.get("ANTHROPIC_API_KEY")))
                )
            if cfg.provider == "vllm":
                if vllm_models is None:
                    checks.append(
                        Check(f"vLLM reachable for {b}", False, "no model list from server")
                    )
                else:
                    checks.append(
                        Check(
                            f"vLLM serves {cfg.model}", cfg.model in vllm_models, str(vllm_models)
                        )
                    )

    if not fixtures:
        sync = S3Sync.from_env()
        if sync is None:
            needed = manifest.split == Split.survey
            checks.append(
                Check(
                    "S3 backup configured ($WC_S3_BUCKET)",
                    not needed,
                    "required before the unattended survey; optional for smoke",
                )
            )
        else:
            res = sync.probe()
            checks.append(Check("S3 bucket reachable", res.ok, f"rc={res.returncode}"))
        free_gb = shutil.disk_usage(manifests_root.anchor or "/").free / 1e9
        checks.append(Check("free disk >= 20 GB", free_gb >= 20, f"{free_gb:.1f} GB"))
        for var in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"):
            if os.environ.get(var):
                checks.append(
                    Check(f"{var} not needed by workers", True, "present; ingestion only")
                )
    return checks


def all_ok(checks: list[Check]) -> bool:
    return all(c.ok for c in checks)
