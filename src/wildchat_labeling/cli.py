"""CLI: preflight, plan, run, resume, status, export-schemas, pin-spec, gen-fixtures. Defaults to
fixtures/dry-run. Real-data execution needs an approved run manifest and a passing preflight."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import typer

from .config import load_registry, load_run_manifest, load_sampling, salt_is_placeholder
from .ingest.scan import iter_views, load_views_by_key
from .models import ALL_MODELS, FailureType, Split
from .preflight import all_ok, run_preflight
from .sampling.jobs import enumerate_jobs, summarize
from .sampling.plan import existing_summary, read_manifest, sample, write_manifests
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
) -> None:
    """Build family-disjoint sample manifests and print job/token counts per backend. Counts only."""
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
    rows = read_manifest(manifests_root, cfg.sample_version, split)
    views = load_views_by_key(
        source, revision, {r.locator_key for r in rows}, cfg.min_first_turn_chars
    )
    jobs = [
        j
        for v in views.values()
        for b, bc in registry.items()
        for j in enumerate_jobs(v, b, bc, run_id)
    ]
    out = {
        "sample": summary,
        "manifests_reused": reused is not None,
        "split_planned": split.value,
        "conversations": len(views),
        "jobs_total": len(jobs),
        "per_backend": summarize(jobs, registry),
    }
    typer.echo(json.dumps(out, indent=2, default=str))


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
            import anthropic

            from .adapters.claude import (
                ClaudeExtractionAdapter,
                ClaudeJudgeAdapter,
                ClaudeSubtopicAdapter,
            )

            client = anthropic.Anthropic()
            if cfg.unit == "turn":
                adapters[b] = ClaudeJudgeAdapter(client)
            elif cfg.depends_on:
                adapters[b] = ClaudeSubtopicAdapter(client)
            else:
                adapters[b] = ClaudeExtractionAdapter(client)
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
    rows = read_manifest(manifests_root, manifest.sample_version, manifest.split)
    views = load_views_by_key(
        source, revision, {r.locator_key for r in rows}, scfg.min_first_turn_chars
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
    outputs: Path = typer.Option(..., "--outputs", help="a run's outputs/ dir (Parquet parts)"),
    top: int = typer.Option(25, "--top"),
) -> None:
    """Counts-only summary of a run: labels, categories and short fields per backend/spec."""
    from .review.summary import summarize_run as _summ

    typer.echo(_summ(outputs, top))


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
