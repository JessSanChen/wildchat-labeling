"""CLI: preflight, plan, write-chunks, run, resume, status, submit-batch, collect-batches,
export-schemas, pin-spec, gen-fixtures. Defaults to fixtures/dry-run. Real-data execution needs an approved run manifest and a
passing preflight."""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import typer

from .config import load_registry, load_run_manifest, load_sampling, salt_is_placeholder
from .ingest.scan import iter_views, load_views_by_key
from .models import (
    ALL_MODELS,
    BackendConfig,
    ChunkSpec,
    ConversationView,
    FailureType,
    JobStatus,
    ManifestRow,
    RunManifest,
    SamplingConfig,
    Split,
)
from .preflight import all_ok, run_preflight
from .sampling.jobs import enumerate_jobs, summarize
from .sampling.plan import (
    MAX_UNCHUNKED_ROWS,
    chunk_count,
    existing_summary,
    manifest_row_count,
    rows_for_run,
    sample,
    write_manifests,
)
from .specs.loader import load_specs, pin_spec
from .storage.s3 import S3Sync

app = typer.Typer(no_args_is_help=True, add_completion=False)
REPO = Path(__file__).resolve().parents[2]
FIXTURE_DATA = REPO / "fixtures" / "synthetic" / "data"
FIXTURE_REVISION = "synthetic0000000000000000000000000000000"


def _log() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )


def _roots(fixtures: bool, data_root: Path | None) -> tuple[Path, Path, Path, str]:
    """Returns (source_dir, manifests_root, runs_root, revision)."""
    if fixtures:
        base = FIXTURE_DATA
        return base / "source", base / "manifests", base / "runs", FIXTURE_REVISION
    root = data_root or Path(os.environ.get("WC_DATA_ROOT", "/workspace/restricted/wildchat"))
    rev = os.environ.get("WC_SOURCE_REVISION", "")
    return root / rev / "source", root / "manifests", root / "runs", rev


@app.command("gen-fixtures")
def gen_fixtures(out: Path = FIXTURE_DATA, n: int = 300, seed: int = 7) -> None:
    """Generate synthetic Parquet shards shaped like the pinned source. Text is templated nonsense."""
    import importlib.util

    gen_path = REPO / "fixtures" / "synthetic" / "generate.py"
    spec = importlib.util.spec_from_file_location("generate", gen_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    written = mod.generate(out / "source", n=n, seed=seed)
    typer.echo(json.dumps({"shards": written, "rows": n}))


@app.command()
def plan(
    fixtures: bool = typer.Option(False, help="use synthetic fixtures"),
    data_root: Path | None = None,
    sampling_cfg: Path = REPO / "configs" / "sampling.yaml",
    registry_cfg: Path = REPO / "configs" / "model_registry.yaml",
    run_id: str = "plan",
    split: Split = Split.survey,
    chunk_index: int | None = typer.Option(
        None, "--chunk-index", help="plan only this chunk of the split (required for large splits)"
    ),
    chunk_size: int = typer.Option(5000, "--chunk-size"),
) -> None:
    """Build family-disjoint sample manifests and print job/token counts per backend. Counts only.

    A split with more than MAX_UNCHUNKED_ROWS sampled rows is planned one chunk at a time
    (`--chunk-index`); without it only the sample summary and the number of chunks are printed."""
    _log()
    source, manifests_root, _, revision = _roots(fixtures, data_root)
    cfg = load_sampling(sampling_cfg)
    if not fixtures and salt_is_placeholder(cfg):
        typer.echo(
            "refusing to plan on real data with the placeholder family salt; set WC_FAMILY_SALT",
            err=True,
        )
        raise typer.Exit(code=1)
    if fixtures:
        cfg = cfg.model_copy(
            update={"counts": {Split.smoke: 10, Split.survey: 60, Split.confirmation: 30}}
        )
    registry = load_registry(registry_cfg)
    reused = existing_summary(manifests_root, cfg.sample_version)
    if reused is not None:
        logging.getLogger(__name__).info(
            "manifests for %s already exist; reusing (bump sample_version to resample)",
            cfg.sample_version,
        )
        summary = reused
    else:
        reservoirs = sample(iter_views(source, revision, cfg.min_first_turn_chars), cfg)
        summary = write_manifests(manifests_root, cfg, reservoirs)
    chunk = ChunkSpec(index=chunk_index, size=chunk_size) if chunk_index is not None else None
    n_rows = manifest_row_count(manifests_root, cfg.sample_version, split)
    out: dict[str, object] = {
        "sample": summary,
        "manifests_reused": reused is not None,
        "split_planned": split.value,
        "split_rows": n_rows,
        "chunks_available": chunk_count(n_rows, chunk_size),
    }
    if chunk is None and n_rows > MAX_UNCHUNKED_ROWS:
        out["note"] = (
            f"split has more than {MAX_UNCHUNKED_ROWS} rows; pass --chunk-index to plan one chunk"
        )
        typer.echo(json.dumps(out, indent=2, default=str))
        return
    try:
        rows = rows_for_run(manifests_root, cfg.sample_version, split, chunk)
    except IndexError as exc:
        typer.echo(f"[FAIL] {exc}", err=True)
        raise typer.Exit(code=1) from exc
    views = _load_views(
        source, revision, manifests_root, cfg.sample_version, split, chunk, rows, cfg
    )
    jobs = [
        j
        for v in views.values()
        for b, bc in registry.items()
        for j in enumerate_jobs(v, b, bc, run_id)
    ]
    if chunk is not None:
        out["chunk"] = chunk.model_dump()
    out |= {
        "conversations": len(views),
        "jobs_total": len(jobs),
        "per_backend": summarize(jobs, registry),
    }
    typer.echo(json.dumps(out, indent=2, default=str))


def _manifest_rows(manifests_root: Path, manifest: RunManifest) -> list[ManifestRow]:
    """Rows the run covers (its chunk, or a small whole split); exits 1 with a reason otherwise."""
    try:
        return rows_for_run(manifests_root, manifest.sample_version, manifest.split, manifest.chunk)
    except (ValueError, IndexError) as exc:
        typer.echo(f"[FAIL] {exc}", err=True)
        raise typer.Exit(code=1) from exc


def _load_views(
    source: Path,
    revision: str,
    manifests_root: Path,
    sample_version: str,
    split: Split,
    chunk: ChunkSpec | None,
    rows: list[ManifestRow],
    scfg: SamplingConfig,
) -> dict[str, ConversationView]:
    """Conversation views for the rows of a run. A chunk loads from its chunk shard when
    `write-chunks` has written one (seconds); otherwise from the source shards (minutes for a
    random chunk of the real corpus). Exits 1 when a chunk shard does not match the run."""
    keys = {r.locator_key for r in rows}
    if chunk is not None:
        from .ingest.chunks import read_chunk_views

        try:
            cached = read_chunk_views(
                manifests_root.parent / "chunks",
                sample_version,
                split,
                chunk,
                revision,
                scfg.min_first_turn_chars,
                keys,
            )
        except ValueError as exc:
            typer.echo(f"[FAIL] {exc}", err=True)
            raise typer.Exit(code=1) from exc
        if cached is not None:
            return cached
    return load_views_by_key(source, revision, keys, scfg.min_first_turn_chars)


@app.command("write-chunks")
def write_chunks(
    fixtures: bool = typer.Option(False, help="use synthetic fixtures"),
    data_root: Path | None = None,
    sampling_cfg: Path = REPO / "configs" / "sampling.yaml",
    split: Split = Split.survey,
    chunk_size: int = typer.Option(5000, "--chunk-size"),
) -> None:
    """Write one chunk shard per chunk of a split's sample manifest, in a single pass over the
    source, so chunked runs load their conversations from one small file. The shards hold
    conversation text and stay under the data root. Prints counts only."""
    _log()
    from .ingest.chunks import write_chunk_shards

    source, manifests_root, _, revision = _roots(fixtures, data_root)
    cfg = load_sampling(sampling_cfg)
    try:
        res = write_chunk_shards(
            source,
            revision,
            manifests_root,
            manifests_root.parent / "chunks",
            cfg.sample_version,
            split,
            chunk_size,
            cfg.min_first_turn_chars,
        )
    except (FileExistsError, PermissionError) as exc:
        typer.echo(f"[FAIL] {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps({"sample_version": cfg.sample_version, "split": split.value, **res}))


@app.command()
def preflight(
    run_manifest: Path | None = None,
    fixtures: bool = False,
    data_root: Path | None = None,
    registry_cfg: Path = REPO / "configs" / "model_registry.yaml",
    vllm_url: str | None = typer.Option(None, envvar="WC_VLLM_URL"),
) -> None:
    """Fail-closed checks. Exit 1 on any failure."""
    source, manifests_root, _, _ = _roots(fixtures, data_root)
    manifest = load_run_manifest(run_manifest) if run_manifest else None
    registry = load_registry(registry_cfg)
    specs = load_specs(REPO / "policies")
    vllm_models = None
    if vllm_url and not fixtures:
        from .adapters.vllm import VllmClient

        try:
            vllm_models = VllmClient(vllm_url, timeout_s=10).models()
        except Exception:  # noqa: BLE001
            vllm_models = None
    checks = run_preflight(manifest, registry, specs, source, manifests_root, fixtures, vllm_models)
    for c in checks:
        typer.echo(f"[{'ok' if c.ok else 'FAIL'}] {c.name}" + (f": {c.detail}" if c.detail else ""))
    raise typer.Exit(code=0 if all_ok(checks) else 1)


# Batch collection polls the provider at this interval with --wait. Module-level so tests can patch it.
POLL_SECONDS = 60


def _anthropic_client():  # noqa: ANN202
    """The one place an Anthropic client is constructed; tests monkeypatch this to inject a fake."""
    import anthropic

    return anthropic.Anthropic()


def _claude_adapter(cfg: BackendConfig, client):  # noqa: ANN001, ANN202
    from .adapters.claude import (
        ClaudeExtractionAdapter,
        ClaudeJudgeAdapter,
        ClaudeSubtopicAdapter,
    )

    if cfg.unit == "turn":
        return ClaudeJudgeAdapter(client)
    if cfg.depends_on:
        return ClaudeSubtopicAdapter(client)
    return ClaudeExtractionAdapter(client)


def _build_adapters(
    registry,
    backends: list[str],
    mock: bool,
    vllm_url: str | None,
    mock_failures: dict[FailureType, int] | None,
):  # noqa: ANN001
    from .adapters.mock import MockAdapter

    adapters = {}
    for b in backends:
        cfg = registry[b]
        if mock or cfg.provider == "mock":
            adapters[b] = MockAdapter(b, mock_failures)
            continue
        if cfg.provider == "vllm":
            from .adapters.vllm import (
                LlamaGuard3Adapter,
                VllmClient,
                VllmPolicyJudgeAdapter,
                WildGuardAdapter,
            )

            if not vllm_url:
                raise typer.BadParameter("WC_VLLM_URL required for vllm backends")
            client = VllmClient(vllm_url)
            if "llamaguard3" in b:
                adapters[b] = LlamaGuard3Adapter(client)
            elif "wildguard" in b:
                adapters[b] = WildGuardAdapter(client)
            else:
                adapters[b] = VllmPolicyJudgeAdapter(client)
        elif cfg.provider == "anthropic":
            adapters[b] = _claude_adapter(cfg, _anthropic_client())
        else:
            raise typer.BadParameter(f"unknown provider {cfg.provider}")
    return adapters


@app.command()
def run(
    run_manifest: Path = typer.Option(..., "--run-manifest"),
    fixtures: bool = False,
    mock_backends: bool = typer.Option(
        False, help="replace every backend with the deterministic mock"
    ),
    data_root: Path | None = None,
    registry_cfg: Path = REPO / "configs" / "model_registry.yaml",
    sampling_cfg: Path = REPO / "configs" / "sampling.yaml",
    vllm_url: str | None = typer.Option(None, envvar="WC_VLLM_URL"),
    max_jobs: int | None = None,
    skip_preflight: bool = typer.Option(False, help="fixtures only"),
    backend: list[str] | None = typer.Option(
        None,
        "--backend",
        help="run only these backends of the manifest (repeatable); same run_id, same ledger",
    ),
) -> None:
    """Execute (or resume) a run. Same command on the same ledger resumes incomplete jobs only.

    `--backend` restricts one invocation to a subset of the manifest's backends, so vLLM-served
    models can be run one at a time against the same ledger."""
    _log()
    from .ledger.sqlite import Ledger
    from .runner import Runner

    source, manifests_root, runs_root, revision = _roots(fixtures, data_root)
    manifest = load_run_manifest(run_manifest)
    if backend:
        unknown = sorted(set(backend) - set(manifest.backends))
        if unknown:
            typer.echo(f"[FAIL] --backend not in manifest: {unknown}", err=True)
            raise typer.Exit(code=1)
        manifest = manifest.model_copy(update={"backends": list(backend)})
    registry = load_registry(registry_cfg)
    specs = load_specs(REPO / "policies")
    if not (fixtures and skip_preflight):
        vllm_models = None
        if vllm_url and not (fixtures or mock_backends):
            from .adapters.vllm import VllmClient

            try:
                vllm_models = VllmClient(vllm_url, timeout_s=10).models()
            except Exception:  # noqa: BLE001  (preflight reports it as a failed check)
                vllm_models = None
        checks = run_preflight(
            manifest,
            registry,
            specs,
            source,
            manifests_root,
            fixtures or mock_backends,
            vllm_models,
        )
        if not all_ok(checks):
            for c in checks:
                if not c.ok:
                    typer.echo(f"[FAIL] {c.name}: {c.detail}")
            raise typer.Exit(code=1)
    scfg = load_sampling(sampling_cfg)
    rows = _manifest_rows(manifests_root, manifest)
    views = _load_views(
        source,
        revision,
        manifests_root,
        manifest.sample_version,
        manifest.split,
        manifest.chunk,
        rows,
        scfg,
    )
    run_dir = runs_root / manifest.run_id
    ledger = Ledger(run_dir / "ledger.sqlite")
    jobs = [
        j
        for v in views.values()
        for b in manifest.backends
        for j in enumerate_jobs(v, b, registry[b], manifest.run_id)
    ]
    if len(jobs) > manifest.caps.max_jobs:
        typer.echo(f"[FAIL] {len(jobs)} jobs exceed cap {manifest.caps.max_jobs}")
        raise typer.Exit(code=1)
    added = ledger.add_jobs(jobs)
    typer.echo(json.dumps({"jobs_enumerated": len(jobs), "jobs_added": added}))
    mock_failures = (
        {
            FailureType.timeout: 17,
            FailureType.rate_limit: 23,
            FailureType.parse_error: 31,
            FailureType.refusal: 53,
        }
        if mock_backends
        else None
    )
    adapters = _build_adapters(registry, manifest.backends, mock_backends, vllm_url, mock_failures)
    runner = Runner(
        ledger, manifest, registry, adapters, views, specs, run_dir, sync=S3Sync.from_env()
    )
    halted = runner.run(manifest.backends, max_jobs=max_jobs)
    if (run_dir / "outputs").exists():
        from .review.summary import summarize_run as _summ

        typer.echo(_summ(run_dir / "outputs"))
    typer.echo(
        json.dumps(
            {
                "counts": ledger.counts(manifest.run_id),
                "failures": ledger.failure_counts(manifest.run_id),
                "halted": halted,
                "blocked": runner.blocked,
            },
            indent=2,
        )
    )
    ledger.close()


@app.command()
def resume(
    run_manifest: Path = typer.Option(..., "--run-manifest"),
    fixtures: bool = False,
    mock_backends: bool = False,
    data_root: Path | None = None,
    max_jobs: int | None = None,
    backend: list[str] | None = typer.Option(None, "--backend"),
) -> None:
    """Alias for `run` on an existing ledger: resets stale claims and continues incomplete jobs."""
    run(
        run_manifest=run_manifest,
        fixtures=fixtures,
        mock_backends=mock_backends,
        data_root=data_root,
        max_jobs=max_jobs,
        backend=backend,
    )


def _prepare_run(
    run_manifest: Path,
    fixtures: bool,
    data_root: Path | None,
    registry_cfg: Path,
    sampling_cfg: Path,
    skip_preflight: bool,
):  # noqa: ANN202
    """Shared by the batch commands: manifest, registry, specs, conversation views, run dir. Same
    fail-closed preflight as `run` (no vLLM check: the batch path is Anthropic-only)."""
    source, manifests_root, runs_root, revision = _roots(fixtures, data_root)
    manifest = load_run_manifest(run_manifest)
    registry = load_registry(registry_cfg)
    specs = load_specs(REPO / "policies")
    if not (fixtures and skip_preflight):
        checks = run_preflight(manifest, registry, specs, source, manifests_root, fixtures, None)
        if not all_ok(checks):
            for c in checks:
                if not c.ok:
                    typer.echo(f"[FAIL] {c.name}: {c.detail}")
            raise typer.Exit(code=1)
    scfg = load_sampling(sampling_cfg)
    rows = _manifest_rows(manifests_root, manifest)
    views = _load_views(
        source,
        revision,
        manifests_root,
        manifest.sample_version,
        manifest.split,
        manifest.chunk,
        rows,
        scfg,
    )
    return manifest, registry, specs, views, runs_root / manifest.run_id


def _definitely_rejected(exc: Exception) -> bool:
    """True when the provider answered the create call with an error (no batch exists). A connection
    error or timeout is ambiguous: the batch may exist, so its record stays `submitting`."""
    try:
        import anthropic
    except ImportError:  # pragma: no cover
        return False
    return isinstance(exc, anthropic.APIStatusError)


@app.command("submit-batch")
def submit_batch(
    run_manifest: Path = typer.Option(..., "--run-manifest"),
    backend: str = typer.Option(..., "--backend", help="one Anthropic-backed backend"),
    max_jobs: int | None = typer.Option(None, "--max-jobs", help="claim at most this many"),
    fixtures: bool = False,
    data_root: Path | None = None,
    registry_cfg: Path = REPO / "configs" / "model_registry.yaml",
    sampling_cfg: Path = REPO / "configs" / "sampling.yaml",
    skip_preflight: bool = typer.Option(False, help="fixtures only"),
) -> None:
    """Claim pending jobs of one backend and submit them through the Message Batches API.

    Batch ids are stored before the provider call returns control (placeholder row, then the real
    id), so a crash never leaves submitted work unaccounted for. Jobs stay `claimed` until
    `collect-batches` commits their results. Prints counts and batch ids only."""
    _log()
    from .adapters.base import JudgeRequest, build_messages, failure, target_role
    from .adapters.claude_batch import BatchSubmitter
    from .ledger.sqlite import Ledger
    from .models import Failure, Judgment
    from .runner import write_forensic

    manifest, registry, specs, views, run_dir = _prepare_run(
        run_manifest, fixtures, data_root, registry_cfg, sampling_cfg, skip_preflight
    )
    if backend not in manifest.backends:
        typer.echo(f"[FAIL] --backend not in manifest: {backend}", err=True)
        raise typer.Exit(code=1)
    cfg = registry[backend]
    if cfg.provider != "anthropic":
        typer.echo(f"[FAIL] submit-batch needs provider=anthropic; {backend} is {cfg.provider}")
        raise typer.Exit(code=1)
    run_id = manifest.run_id
    ledger = Ledger(run_dir / "ledger.sqlite")
    jobs = [
        j
        for v in views.values()
        for b in manifest.backends
        for j in enumerate_jobs(v, b, registry[b], run_id)
    ]
    if len(jobs) > manifest.caps.max_jobs:
        typer.echo(f"[FAIL] {len(jobs)} jobs exceed cap {manifest.caps.max_jobs}")
        raise typer.Exit(code=1)
    added = ledger.add_jobs(jobs)
    reset = ledger.reset_stale_claims(run_id)
    client = _anthropic_client()
    adapter = _claude_adapter(cfg, client)
    claimed = ledger.claim(run_id, backend, max_jobs or manifest.caps.max_jobs)
    started = datetime.now(UTC).isoformat()
    pairs = []
    immediate: list[Judgment | Failure] = []
    blocked = 0
    for job in claimed:
        if job.prefix_tokens > cfg.max_input_tokens:
            immediate.append(
                failure(job, FailureType.overlength, "prefix exceeds max_input_tokens")
            )
            continue
        prior = None
        if cfg.depends_on:
            prior = ledger.prior_fields(run_id, cfg.depends_on, job.locator_key)
            if prior is None:
                ledger.mark_blocked(job.job_id)
                blocked += 1
                continue
        req = JudgeRequest(
            job=job,
            messages=build_messages(views[job.locator_key], job),
            target_role=target_role(job),
            spec=specs.get(job.spec) if job.spec != "native" else None,
            model=cfg.model,
            reasoning_effort=cfg.reasoning_effort,
            prior_fields=prior,
        )
        pairs.append((req, adapter))
    prepared = BatchSubmitter.prepare(pairs)
    immediate += prepared.immediate
    for res in immediate:
        if isinstance(res, Judgment):
            ledger.commit_success(res, started)
        else:
            ledger.mark_failure(res, manifest.caps.max_attempts_per_job, started)
            write_forensic(run_dir, res)
    submitter = BatchSubmitter(client)
    batch_ids: list[str] = []
    submitted_jobs = 0
    rejected = unreconciled = 0
    chunks = submitter.chunk(prepared.requests)
    for i, chunk in enumerate(chunks):
        placeholder = ledger.begin_batch_submission(run_id, backend, [r.job_id for r in chunk])
        try:
            sub = submitter.submit(chunk)
        except Exception as exc:  # noqa: BLE001
            if _definitely_rejected(exc):
                ledger.release_batch(placeholder)
                ledger.event(run_id, "batch_rejected", f"{backend} {type(exc).__name__}")
                rejected += 1
            else:
                ledger.event(run_id, "batch_unreconciled", f"{backend} {type(exc).__name__}")
                unreconciled += 1
            # Later chunks are not attempted; their jobs are released back to pending now.
            if i + 1 < len(chunks):
                ledger.reset_stale_claims(run_id)
            break
        ledger.finalize_batch_submission(placeholder, sub.batch_id)
        ledger.event(run_id, "batch_submitted", f"{backend} {sub.batch_id} n={len(chunk)}")
        batch_ids.append(sub.batch_id)
        submitted_jobs += len(chunk)
    typer.echo(
        json.dumps(
            {
                "run_id": run_id,
                "backend": backend,
                "jobs_added": added,
                "stale_claims_reset": reset,
                "claimed": len(claimed),
                "submitted": submitted_jobs,
                "batches": batch_ids,
                "immediate_results": len(immediate),
                "blocked": blocked,
                "rejected_submissions": rejected,
                "unreconciled_submissions": unreconciled,
                "counts": ledger.counts(run_id),
            },
            indent=2,
        )
    )
    ledger.close()
    if unreconciled:
        raise typer.Exit(code=1)


@app.command("collect-batches")
def collect_batches(
    run_manifest: Path = typer.Option(..., "--run-manifest"),
    wait: bool = typer.Option(False, "--wait", help="poll until every open batch has ended"),
    release_unreconciled: bool = typer.Option(
        False,
        "--release-unreconciled",
        help="return the jobs of submissions whose provider id was never stored to pending "
        "(operator decision: if the provider did create the batch, the work is billed twice)",
    ),
    fixtures: bool = False,
    data_root: Path | None = None,
    registry_cfg: Path = REPO / "configs" / "model_registry.yaml",
    sampling_cfg: Path = REPO / "configs" / "sampling.yaml",
    skip_preflight: bool = typer.Option(False, help="fixtures only"),
) -> None:
    """Retrieve every uncollected batch of the run and commit its results through the ledger exactly
    like `run` (outputs, attempts, forensic sink, checkpoint + S3 sync). Prints counts only."""
    _log()
    from .adapters.base import JudgeRequest, build_messages, target_role
    from .adapters.claude_batch import BatchCollector
    from .ledger.sqlite import Ledger
    from .models import Judgment
    from .runner import Runner, write_forensic

    manifest, registry, specs, views, run_dir = _prepare_run(
        run_manifest, fixtures, data_root, registry_cfg, sampling_cfg, skip_preflight
    )
    run_id = manifest.run_id
    ledger = Ledger(run_dir / "ledger.sqlite")
    unreconciled = ledger.batches(run_id, ("submitting",))
    released = 0
    if release_unreconciled:
        for b in unreconciled:
            released += ledger.release_batch(b.batch_id)
            ledger.event(run_id, "batch_released", f"{b.backend} n={b.n_requests}")
        unreconciled = []
    open_batches = ledger.batches(run_id, ("submitted",))
    collected = 0
    succeeded = 0
    failed: dict[str, int] = {}
    result_types: dict[str, int] = {}
    still_processing: list[str] = []
    adapters: dict = {}
    if open_batches:
        client = _anthropic_client()
        collector = BatchCollector(client)
        for b in open_batches:
            adapters.setdefault(b.backend, _claude_adapter(registry[b.backend], client))
        while True:
            still_processing = []
            for b in ledger.batches(run_id, ("submitted",)):
                if collector.status(b.batch_id) != "ended":
                    still_processing.append(b.batch_id)
                    continue
                cfg = registry[b.backend]
                requests = {}
                for jid in ledger.batch_job_ids(b.batch_id):
                    job = ledger.get_job(jid)
                    if job.status != JobStatus.claimed:
                        continue  # committed by an earlier, interrupted collection
                    req = JudgeRequest(
                        job=job,
                        messages=build_messages(views[job.locator_key], job),
                        target_role=target_role(job),
                        spec=specs.get(job.spec) if job.spec != "native" else None,
                        model=cfg.model,
                        reasoning_effort=cfg.reasoning_effort,
                        prior_fields=(
                            ledger.prior_fields(run_id, cfg.depends_on, job.locator_key)
                            if cfg.depends_on
                            else None
                        ),
                    )
                    requests[jid] = (req, adapters[b.backend])
                got = collector.collect(b.batch_id, requests)
                for res in got.results:
                    if isinstance(res, Judgment):
                        ledger.commit_success(res, b.submitted_at)
                        succeeded += 1
                    else:
                        ledger.mark_failure(res, manifest.caps.max_attempts_per_job, b.submitted_at)
                        write_forensic(run_dir, res)
                        failed[res.type.value] = failed.get(res.type.value, 0) + 1
                for k, n in got.by_result_type.items():
                    result_types[k] = result_types.get(k, 0) + n
                ledger.mark_batch_collected(b.batch_id)
                ledger.event(
                    run_id,
                    "batch_collected",
                    f"{b.backend} {b.batch_id} n={len(got.results)} unknown_ids={got.n_unknown_ids}",
                )
                collected += 1
            if not still_processing or not wait:
                break
            time.sleep(POLL_SECONDS)
    runner = Runner(
        ledger, manifest, registry, adapters, views, specs, run_dir, sync=S3Sync.from_env()
    )
    runner.checkpoint()
    typer.echo(
        json.dumps(
            {
                "run_id": run_id,
                "batches_collected": collected,
                "batches_still_processing": len(still_processing),
                "unreconciled_submissions": len(unreconciled),
                "jobs_released": released,
                "succeeded": succeeded,
                "failed": failed,
                "result_types": result_types,
                "upload_failures": runner.upload_failures,
                "counts": ledger.counts(run_id),
            },
            indent=2,
        )
    )
    ledger.close()


@app.command()
def status(
    run_manifest: Path = typer.Option(..., "--run-manifest"),
    fixtures: bool = False,
    data_root: Path | None = None,
) -> None:
    """Counts by backend and status, failure types, token totals. Never prints text."""
    from .ledger.sqlite import Ledger

    _, _, runs_root, _ = _roots(fixtures, data_root)
    manifest = load_run_manifest(run_manifest)
    ledger = Ledger(runs_root / manifest.run_id / "ledger.sqlite")
    in_t, out_t = ledger.token_totals(manifest.run_id)
    typer.echo(
        json.dumps(
            {
                "run_id": manifest.run_id,
                "counts": ledger.counts(manifest.run_id),
                "failures": ledger.failure_counts(manifest.run_id),
                "input_tokens": in_t,
                "output_tokens": out_t,
            },
            indent=2,
        )
    )


@app.command("export-schemas")
def export_schemas(out: Path = REPO / "schemas") -> None:
    out.mkdir(exist_ok=True)
    for m in ALL_MODELS:
        (out / f"{m.__name__}.schema.json").write_text(
            json.dumps(m.model_json_schema(), indent=2) + "\n"
        )
    typer.echo(f"wrote {len(ALL_MODELS)} schemas to {out}")


@app.command("pin-spec")
def pin_spec_cmd(path: Path) -> None:
    out = pin_spec(path)
    typer.echo(f"pinned -> {out}")


@app.command()
def analyze() -> None:
    """Not implemented in this phase (DuckDB report tables come after the smoke test)."""
    raise typer.Exit(code=2)


@app.command("export-bio-review")
def export_bio_review_cmd(
    run_manifest: Path = typer.Option(..., "--run-manifest"),
    out: Path = typer.Option(..., "--out", help="markdown file to write (restricted)"),
    fixtures: bool = False,
    data_root: Path | None = None,
    sampling_cfg: Path = REPO / "configs" / "sampling.yaml",
) -> None:
    """One markdown file with every bio-related conversation of a run: AQA/Clio/judge evidence and the
    conversation text. Prints counts only."""
    from .review.bio import export_bio_review

    source, _, runs_root, revision = _roots(fixtures, data_root)
    manifest = load_run_manifest(run_manifest)
    min_chars = load_sampling(sampling_cfg).min_first_turn_chars
    run_dir = runs_root / manifest.run_id

    def views_for(keys: set[str]):  # noqa: ANN202
        return load_views_by_key(source, revision, keys, min_chars)

    counts = export_bio_review(run_dir, manifest.run_id, views_for, out)
    typer.echo(json.dumps(counts))


@app.command("summarize-run")
def summarize_run(
    outputs: list[Path] = typer.Option(
        ...,
        "--outputs",
        help="a run's outputs/ dir (Parquet parts); repeat for a cumulative summary",
    ),
    top: int = typer.Option(25, "--top"),
    manifest: Path | None = typer.Option(
        None,
        "--manifest",
        help="sample manifest of the split (e.g. <data root>/manifests/v2/survey.parquet); adds "
        "per-family counts, read from each run's ledger next to its outputs/",
    ),
) -> None:
    """Counts-only summary of a run: labels, categories and short fields per backend/spec. With
    several `--outputs` (e.g. the chunk runs finished so far) the counts are cumulative."""
    from .review.summary import summarize_run as _summ

    try:
        typer.echo(_summ(outputs, top, manifest))
    except PermissionError as exc:
        typer.echo(f"[FAIL] {exc}", err=True)
        raise typer.Exit(code=1) from exc


@app.command("export-review")
def export_review(
    outputs: Path = typer.Option(..., "--outputs", help="a run's outputs/ dir (Parquet parts)"),
    out: Path = typer.Option(..., "--out", help="markdown file to write (restricted)"),
    backend: str | None = typer.Option(None, "--backend", help="e.g. clio_facets"),
    limit: int | None = typer.Option(None, "--limit"),
) -> None:
    """Write judgments to a readable markdown file for human review. Prints a count only."""
    from .review.export import export_review as _export

    n = _export(outputs, out, backend, limit)
    typer.echo(json.dumps({"exported": n, "out": str(out)}))


if __name__ == "__main__":
    app()
