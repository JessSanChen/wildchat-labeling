"""S3 sync hook: exercised against a fake `aws` executable, never the network."""

import os
import stat
from pathlib import Path

from wildchat_labeling.storage.s3 import BUCKET_ENV, S3Sync


def _fake_aws(tmp_path: Path, rc: int) -> Path:
    """A stand-in for the AWS CLI that records its argv and exits with `rc`."""
    script = tmp_path / "aws"
    script.write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/aws.log"\nexit {rc}\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def test_sync_dir_invokes_aws_sync_without_delete(tmp_path):
    aws = _fake_aws(tmp_path, 0)
    s = S3Sync("bkt", "wildchat", aws_bin=str(aws))
    res = s.sync_dir(tmp_path / "run", "runs/r1")
    assert res.ok and res.returncode == 0
    argv = (tmp_path / "aws.log").read_text().strip()
    assert argv.startswith(f"s3 sync {tmp_path / 'run'} s3://bkt/wildchat/runs/r1/")
    assert "--delete" not in argv and "--no-progress" in argv
    assert "--exclude ledger.sqlite " in argv and "--exclude ledger.sqlite-*" in argv


def test_failed_sync_is_reported_not_raised(tmp_path):
    s = S3Sync("bkt", aws_bin=str(_fake_aws(tmp_path, 1)))
    res = s.sync_dir(tmp_path, "runs/r1")
    assert not res.ok and res.returncode == 1
    missing = S3Sync("bkt", aws_bin=str(tmp_path / "does-not-exist"))
    assert missing.probe().returncode == 127


def test_from_env(monkeypatch):
    monkeypatch.delenv(BUCKET_ENV, raising=False)
    assert S3Sync.from_env() is None
    monkeypatch.setenv(BUCKET_ENV, "bkt")
    s = S3Sync.from_env()
    assert s is not None and s.uri("manifests/v1") == "s3://bkt/wildchat/manifests/v1/"
    assert s.uri("") == "s3://bkt/wildchat/"  # no double slash: `aws s3 ls` returns 1 on it


def test_runner_checkpoint_records_upload_error(
    tmp_path, monkeypatch, fixture_source, revision, registry, specs
):
    """A failing upload becomes an upload_error event; the run continues."""
    from wildchat_labeling.adapters.mock import MockAdapter
    from wildchat_labeling.config import load_run_manifest
    from wildchat_labeling.ingest.scan import iter_views
    from wildchat_labeling.ledger.sqlite import Ledger
    from wildchat_labeling.runner import Runner
    from wildchat_labeling.sampling.jobs import enumerate_jobs

    repo = Path(__file__).resolve().parents[1]
    manifest = load_run_manifest(repo / "configs" / "run_manifest.example.yaml")
    manifest = manifest.model_copy(update={"backends": ["claude_judge"], "checkpoint_every": 5})
    views = {v.locator.key: v for v in list(iter_views(fixture_source, revision))[:3]}
    jobs = [
        j
        for v in views.values()
        for j in enumerate_jobs(v, "claude_judge", registry["claude_judge"], manifest.run_id)
    ]
    ledger = Ledger(tmp_path / "ledger.sqlite")
    ledger.add_jobs(jobs)
    sync = S3Sync("bkt", aws_bin=str(_fake_aws(tmp_path, 1)))
    runner = Runner(
        ledger,
        manifest,
        registry,
        {"claude_judge": MockAdapter("claude_judge")},
        views,
        specs,
        tmp_path / "run",
        sync=sync,
    )
    runner.run(["claude_judge"], max_jobs=len(jobs), install_signals=False)
    assert runner.upload_failures >= 1
    kinds = [
        r[0] for r in ledger.conn.execute("SELECT kind FROM run_events WHERE kind='upload_error'")
    ]
    assert kinds, "upload_error event not recorded"
    assert os.path.exists(tmp_path / "aws.log")
