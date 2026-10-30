import json
from pathlib import Path

import yaml
from typer.testing import CliRunner

from wildchat_labeling import cli
from wildchat_labeling.models import ALL_MODELS

runner = CliRunner()


def test_preflight_bare_environment_fails_closed(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    manifest = {
        "run_id": "r",
        "split": "smoke",
        "sample_version": "v1",
        "source_revision": "deadbeef",
        "backends": ["llamaguard3_native", "claude_judge"],
        "approved_by": "",
    }
    p = tmp_path / "m.yaml"
    p.write_text(yaml.safe_dump(manifest))
    res = runner.invoke(
        cli.app, ["preflight", "--run-manifest", str(p), "--data-root", str(tmp_path / "nope")]
    )
    assert res.exit_code == 1
    out = res.output
    for needle in (
        "approved_by",
        "source revision pinned",
        "source dir exists",
        "spec aegis2 pinned",
        "ANTHROPIC_API_KEY",
    ):
        assert "[FAIL]" in out and needle in out, needle


def test_preflight_without_manifest_fails():
    res = runner.invoke(cli.app, ["preflight"])
    assert res.exit_code == 1 and "no run manifest" in res.output


def test_fixture_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "FIXTURE_DATA", tmp_path / "fx")
    res = runner.invoke(cli.app, ["gen-fixtures", "--out", str(tmp_path / "fx"), "--n", "120"])
    assert res.exit_code == 0, res.output
    res = runner.invoke(cli.app, ["plan", "--fixtures", "--split", "smoke"])
    assert res.exit_code == 0, res.output
    assert json.loads(res.output)["manifests_reused"] is False
    res = runner.invoke(cli.app, ["plan", "--fixtures", "--split", "smoke"])
    assert res.exit_code == 0 and json.loads(res.output)["manifests_reused"] is True
    plan = json.loads(res.output)
    assert plan["jobs_total"] > 0 and set(plan["per_backend"]) == {
        "llamaguard3_native",
        "wildguard_native",
        "safeguard20b_judge",
        "claude_judge",
        "clio_facets",
        "tnt_assign",
        "aqa_topic",
        "aqa_subtopic",
        "bio_screen",
        "bio_screen_v2",
    }
    assert "content" not in res.output
    m = tmp_path / "run.yaml"
    m.write_text(
        yaml.safe_dump(
            {
                "run_id": "fx",
                "split": "smoke",
                "sample_version": "v1",
                "source_revision": "x",
                "backends": list(plan["per_backend"]),
                "caps": {"max_jobs": 100000},
                "concurrency": 2,
                "checkpoint_every": 5,
            }
        )
    )
    res = runner.invoke(
        cli.app,
        ["run", "--run-manifest", str(m), "--fixtures", "--mock-backends", "--max-jobs", "25"],
    )
    assert res.exit_code == 0, res.output
    res = runner.invoke(
        cli.app, ["resume", "--run-manifest", str(m), "--fixtures", "--mock-backends"]
    )
    assert res.exit_code == 0, res.output
    res = runner.invoke(cli.app, ["status", "--run-manifest", str(m), "--fixtures"])
    assert res.exit_code == 0
    st = json.loads(res.output)
    assert all("pending" not in per and "claimed" not in per for per in st["counts"].values())
    # confirmation split is refused even with mocks
    m2 = tmp_path / "conf.yaml"
    m2.write_text(
        yaml.safe_dump(
            {
                "run_id": "c",
                "split": "confirmation",
                "sample_version": "v1",
                "source_revision": "x",
                "backends": ["claude_judge"],
            }
        )
    )
    res = runner.invoke(
        cli.app, ["run", "--run-manifest", str(m2), "--fixtures", "--mock-backends"]
    )
    assert res.exit_code == 1 and "confirmation" in res.output


def test_schemas_in_sync(tmp_path):
    res = runner.invoke(cli.app, ["export-schemas", "--out", str(tmp_path)])
    assert res.exit_code == 0
    committed = Path(__file__).resolve().parents[1] / "schemas"
    for m in ALL_MODELS:
        name = f"{m.__name__}.schema.json"
        assert (committed / name).exists(), (
            f"run `uv run wildchat-labeling export-schemas` ({name} missing)"
        )
        assert (committed / name).read_text() == (tmp_path / name).read_text(), (
            f"{name} out of date"
        )


def test_specs_load_and_drafts_are_not_pinned(specs):
    assert specs["clio_facet"].is_pinned()
    # Pinned copies beat drafts; the pinned hash must match the body or is_pinned() is False.
    assert specs["aegis2"].is_pinned() and specs["llamaguard3"].is_pinned()
    assert not specs["tnt_taxonomy"].is_pinned()
    assert "TODO" not in specs["aegis2"].body and "TODO" not in specs["llamaguard3"].body
    assert "<BEGIN UNSAFE CONTENT CATEGORIES>" in specs["aegis2"].body
    assert "S14 - Code Interpreter Abuse" in specs["llamaguard3"].body
    assert len(specs["aegis2"].categories) == 14 and len(specs["llamaguard3"].categories) == 14


def test_run_backend_filter_shares_one_ledger(tmp_path, monkeypatch):
    """Two invocations with different --backend subsets accumulate in the same run ledger."""
    monkeypatch.setattr(cli, "FIXTURE_DATA", tmp_path / "fx")
    assert (
        runner.invoke(
            cli.app, ["gen-fixtures", "--out", str(tmp_path / "fx"), "--n", "120"]
        ).exit_code
        == 0
    )
    assert runner.invoke(cli.app, ["plan", "--fixtures", "--split", "smoke"]).exit_code == 0
    m = tmp_path / "m.yaml"
    m.write_text(
        yaml.safe_dump(
            {
                "run_id": "filt",
                "split": "smoke",
                "sample_version": "v1",
                "source_revision": cli.FIXTURE_REVISION,
                "backends": ["llamaguard3_native", "claude_judge"],
                "approved_by": "test",
            }
        )
    )
    base = ["run", "--run-manifest", str(m), "--fixtures", "--mock-backends", "--skip-preflight"]
    r1 = runner.invoke(cli.app, base + ["--backend", "llamaguard3_native"])
    assert r1.exit_code == 0, r1.output
    r2 = runner.invoke(cli.app, base + ["--backend", "claude_judge"])
    assert r2.exit_code == 0, r2.output
    bad = runner.invoke(cli.app, base + ["--backend", "nope"])
    assert bad.exit_code == 1
    res = runner.invoke(cli.app, ["status", "--run-manifest", str(m), "--fixtures"])
    assert res.exit_code == 0, res.output
    counts = json.loads(res.output)["counts"]
    flat = {k: v for k, v in counts.items() if isinstance(v, int)}
    for v in counts.values():
        if isinstance(v, dict):
            for k2, n in v.items():
                flat[k2] = flat.get(k2, 0) + n
    assert flat.get("pending", 0) == 0 and flat.get("claimed", 0) == 0
    assert sum(flat.values()) > 0


def test_export_review_writes_markdown_not_stdout(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "FIXTURE_DATA", tmp_path / "fx")
    assert (
        runner.invoke(
            cli.app, ["gen-fixtures", "--out", str(tmp_path / "fx"), "--n", "120"]
        ).exit_code
        == 0
    )
    assert runner.invoke(cli.app, ["plan", "--fixtures", "--split", "smoke"]).exit_code == 0
    m = tmp_path / "m.yaml"
    m.write_text(
        yaml.safe_dump(
            {
                "run_id": "rv",
                "split": "smoke",
                "sample_version": "v1",
                "source_revision": cli.FIXTURE_REVISION,
                "backends": ["clio_facets"],
                "approved_by": "test",
            }
        )
    )
    r = runner.invoke(
        cli.app,
        ["run", "--run-manifest", str(m), "--fixtures", "--mock-backends", "--skip-preflight"],
    )
    assert r.exit_code == 0, r.output
    outputs = tmp_path / "fx" / "runs" / "rv" / "outputs"
    out = tmp_path / "review.md"
    res = runner.invoke(
        cli.app,
        [
            "export-review",
            "--outputs",
            str(outputs),
            "--out",
            str(out),
            "--backend",
            "clio_facets",
            "--limit",
            "3",
        ],
    )
    assert res.exit_code == 0, res.output
    assert json.loads(res.output)["exported"] == 3
    text = out.read_text()
    assert text.count("\n## ") == 3 and "RESTRICTED" in text
    assert "## " not in res.output  # nothing but the count on stdout
