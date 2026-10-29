from pathlib import Path

from wildchat_labeling.adapters.mock import MockAdapter
from wildchat_labeling.ingest.scan import iter_views
from wildchat_labeling.ledger.sqlite import Ledger
from wildchat_labeling.models import FailureType, JobStatus, RunCaps, RunManifest, Split
from wildchat_labeling.runner import Runner
from wildchat_labeling.sampling.jobs import enumerate_jobs

BACKENDS = [
    "llamaguard3_native",
    "wildguard_native",
    "safeguard20b_judge",
    "claude_judge",
    "clio_facets",
    "tnt_assign",
]


def _setup(
    tmp_path: Path, fixture_source, revision, registry, specs, n_views=12, failures=None, caps=None
):
    all_views = list(iter_views(fixture_source, revision))
    chosen = all_views[:n_views] + [
        max(all_views, key=lambda v: v.total_tokens)
    ]  # include an overlength chat
    views = {v.locator.key: v for v in chosen}
    # Make the longest fixture chat overlength for one backend regardless of the registry's caps.
    registry = dict(registry)
    registry["llamaguard3_native"] = registry["llamaguard3_native"].model_copy(
        update={"max_input_tokens": 2000}
    )
    manifest = RunManifest(
        run_id="t",
        split=Split.smoke,
        sample_version="v1",
        source_revision=revision,
        backends=BACKENDS,
        caps=caps or RunCaps(max_attempts_per_job=3, breaker_window=50),
        concurrency=3,
        checkpoint_every=10,
    )
    ledger = Ledger(tmp_path / "ledger.sqlite")
    jobs = [
        j for v in views.values() for b in BACKENDS for j in enumerate_jobs(v, b, registry[b], "t")
    ]
    assert ledger.add_jobs(jobs) == len(jobs)
    assert ledger.add_jobs(jobs) == 0  # idempotent
    adapters = {b: MockAdapter(b, failures) for b in BACKENDS}
    runner = Runner(ledger, manifest, registry, adapters, views, specs, tmp_path / "run")
    return ledger, runner, jobs


def test_run_completes_and_failures_are_typed(tmp_path, fixture_source, revision, registry, specs):
    failures = {
        FailureType.timeout: 7,
        FailureType.rate_limit: 11,
        FailureType.parse_error: 13,
        FailureType.refusal: 17,
        FailureType.auth_error: 0,
    }
    ledger, runner, jobs = _setup(
        tmp_path,
        fixture_source,
        revision,
        registry,
        specs,
        failures=failures,
        caps=RunCaps(max_attempts_per_job=3, breaker_window=50, parse_failure_rate_breaker=0.5),
    )
    runner.run(BACKENDS, install_signals=False)
    counts = ledger.counts("t")
    statuses = {s for per in counts.values() for s in per}
    assert "pending" not in statuses and "claimed" not in statuses
    fc = ledger.failure_counts("t")
    assert {"timeout", "rate_limit", "parse_error", "refusal"} <= set(fc)
    # overlength jobs exist in the fixture (6000-word turn) for the 8k-context backends
    assert any(per.get("overlength", 0) > 0 for per in counts.values())
    assert any(
        per.get("failed_terminal", 0) > 0 for per in counts.values()
    )  # refusals are terminal
    total = sum(n for per in counts.values() for n in per.values())
    assert total == len(jobs)
    parts = list((tmp_path / "run" / "outputs").glob("*.parquet"))
    assert parts and (tmp_path / "run" / "ledger-backup.sqlite").exists()


def test_kill_and_resume_without_duplicates(tmp_path, fixture_source, revision, registry, specs):
    ledger, runner, jobs = _setup(
        tmp_path, fixture_source, revision, registry, specs, failures={FailureType.timeout: 5}
    )
    runner.run(BACKENDS, max_jobs=40, install_signals=False)
    c1 = ledger.counts("t")
    done1 = sum(per.get("succeeded", 0) for per in c1.values())
    assert 0 < done1 < len(jobs)
    # simulate a crash: leave some jobs claimed
    some = ledger.claim("t", BACKENDS[0], 3)
    assert all(j.status == JobStatus.claimed for j in some)
    ledger.close()
    ledger2 = Ledger(tmp_path / "ledger.sqlite")
    reset = ledger2.reset_stale_claims("t")
    assert reset == len(some)
    runner2 = Runner(
        ledger2, runner.manifest, registry, runner.adapters, runner.views, specs, tmp_path / "run"
    )
    runner2.run(BACKENDS, install_signals=False)
    c2 = ledger2.counts("t")
    assert sum(n for per in c2.values() for n in per.values()) == len(jobs)
    n_out = ledger2.conn.execute("SELECT COUNT(*) FROM outputs").fetchone()[0]
    n_succ = sum(per.get("succeeded", 0) for per in c2.values())
    assert n_out == n_succ  # exactly one output per succeeded job
    import pyarrow.parquet as pq

    rows = [
        r
        for p in (tmp_path / "run" / "outputs").glob("*.parquet")
        for r in pq.read_table(p).to_pylist()
    ]
    assert len({r["job_id"] for r in rows}) == n_succ


def test_parse_breaker_halts_backend(tmp_path, fixture_source, revision, registry, specs):
    caps = RunCaps(max_attempts_per_job=2, parse_failure_rate_breaker=0.1, breaker_window=10)
    ledger, runner, _ = _setup(
        tmp_path,
        fixture_source,
        revision,
        registry,
        specs,
        n_views=20,
        failures={FailureType.parse_error: 1},
        caps=caps,
    )
    halted = runner.run(["claude_judge"], install_signals=False)
    assert "claude_judge" in halted and "parse_error" in halted["claude_judge"]
    assert ledger.counts("t")["claude_judge"].get("pending", 0) > 0  # stopped early, work left


def test_retry_bounds(tmp_path, fixture_source, revision, registry, specs):
    caps = RunCaps(max_attempts_per_job=3, breaker_window=1000)
    ledger, runner, _ = _setup(
        tmp_path,
        fixture_source,
        revision,
        registry,
        specs,
        n_views=4,
        failures={FailureType.timeout: 1},
        caps=caps,
    )
    runner.run(["llamaguard3_native"], install_signals=False)
    per = ledger.counts("t")["llamaguard3_native"]
    assert per.get("pending", 0) == 0 and per.get("succeeded", 0) == 0
    attempts = ledger.conn.execute(
        "SELECT MAX(attempts) FROM jobs WHERE backend='llamaguard3_native' AND status='failed_terminal'"
    ).fetchone()[0]
    assert attempts == 3


def test_failure_detail_goes_to_forensic_sink_not_ledger(
    tmp_path, fixture_source, revision, registry, specs
):
    import json

    from wildchat_labeling.adapters.base import failure
    from wildchat_labeling.models import FailureType

    v = next(iter(iter_views(fixture_source, revision)))
    j = enumerate_jobs(v, "claude_judge", registry["claude_judge"], "r")[0]
    f = failure(j, FailureType.provider_error, "SECRET-PAYLOAD body", 400)
    assert f.detail == "SECRET-PAYLOAD body"
    assert "SECRET" not in f.model_dump_json() and "SECRET" not in json.dumps(f.model_dump())
    assert "SECRET" not in repr(f)
