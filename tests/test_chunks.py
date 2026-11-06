"""Chunked runs: a large split is run one fixed-size chunk at a time. Chunks partition the manifest,
do not depend on row order, and each chunk is its own run (own run_id, ledger and outputs)."""

import json
import random
import sqlite3
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from wildchat_labeling import cli, preflight
from wildchat_labeling.ingest.chunks import (
    COMPLETE,
    chunk_shard_dir,
    chunk_shard_path,
    read_chunk_views,
    write_chunk_shards,
)
from wildchat_labeling.ingest.scan import iter_views, load_views_by_key
from wildchat_labeling.models import ChunkSpec, Split
from wildchat_labeling.sampling import plan
from wildchat_labeling.sampling.plan import (
    chunk_count,
    chunk_rows,
    manifest_row_count,
    read_manifest,
    read_manifest_chunk,
    rows_for_run,
    sample,
    write_manifests,
)

runner = CliRunner()


def test_chunks_partition_and_ignore_row_order():
    keys = [f"rev:shard-{i % 3}.parquet:{i}" for i in range(53)]
    n = chunk_count(len(keys), 10)
    assert n == 6
    chunks = [chunk_rows(keys, "v9", ChunkSpec(index=i, size=10)) for i in range(n)]
    assert [len(c) for c in chunks] == [10, 10, 10, 10, 10, 3]
    flat = [i for c in chunks for i in c]
    assert sorted(flat) == list(range(53))
    # same membership whatever order the manifest rows were written in
    shuffled = keys[:]
    random.Random(3).shuffle(shuffled)
    for i, c in enumerate(chunks):
        again = chunk_rows(shuffled, "v9", ChunkSpec(index=i, size=10))
        assert {keys[j] for j in c} == {shuffled[j] for j in again}
    # a different sample version chunks differently; chunks do not follow the written order
    other = chunk_rows(keys, "v10", ChunkSpec(index=0, size=10))
    assert {keys[j] for j in other} != {keys[j] for j in chunks[0]}
    assert chunks[0] != list(range(10))
    with pytest.raises(IndexError):
        chunk_rows(keys, "v9", ChunkSpec(index=6, size=10))


def test_manifest_chunks_and_the_unchunked_limit(
    fixture_source, revision, sampling_cfg, tmp_path, monkeypatch
):
    write_manifests(
        tmp_path, sampling_cfg, sample(iter_views(fixture_source, revision), sampling_cfg)
    )
    v = sampling_cfg.sample_version
    whole = read_manifest(tmp_path, v, Split.survey)
    assert manifest_row_count(tmp_path, v, Split.survey) == len(whole) > 12
    size = 6
    seen: list[str] = []
    for i in range(chunk_count(len(whole), size)):
        rows = read_manifest_chunk(tmp_path, v, Split.survey, ChunkSpec(index=i, size=size))
        assert all(r.split == Split.survey for r in rows)
        seen += [r.locator_key for r in rows]
    assert sorted(seen) == sorted(r.locator_key for r in whole)
    assert rows_for_run(tmp_path, v, Split.survey, None) == whole
    monkeypatch.setattr(plan, "MAX_UNCHUNKED_ROWS", 5)
    with pytest.raises(ValueError, match="must name a chunk"):
        rows_for_run(tmp_path, v, Split.survey, None)
    assert len(rows_for_run(tmp_path, v, Split.survey, ChunkSpec(index=0, size=size))) == size
    # the confirmation lock holds for the chunk readers too
    with pytest.raises(PermissionError):
        read_manifest_chunk(tmp_path, v, Split.confirmation, ChunkSpec(index=0, size=size))
    with pytest.raises(PermissionError):
        manifest_row_count(tmp_path, v, Split.confirmation)


def test_survey_count_does_not_change_other_splits(fixture_source, revision, sampling_cfg):
    """v2 only raises the survey count: each split has its own seeded reservoir, so the smoke and
    confirmation draws stay exactly v1's and the family-to-split assignment is untouched."""
    bigger = sampling_cfg.model_copy(
        update={"sample_version": "v2", "counts": {**sampling_cfg.counts, Split.survey: 10_000}}
    )
    a = sample(iter_views(fixture_source, revision), sampling_cfg)
    b = sample(iter_views(fixture_source, revision), bigger)
    for split in (Split.smoke, Split.confirmation):
        assert a[split].items == b[split].items and a[split].seen == b[split].seen
    assert a[Split.survey].seen == b[Split.survey].seen
    assert len(b[Split.survey].items) == b[Split.survey].seen > len(a[Split.survey].items)
    assert {r.inclusion_prob for r in b[Split.survey].items} == {1.0}


def test_committed_v2_design_matches_v1_except_the_survey_count():
    from pathlib import Path

    from wildchat_labeling.config import load_sampling

    cfgs = Path(__file__).resolve().parents[1] / "configs"
    v1, v2 = load_sampling(cfgs / "sampling.yaml"), load_sampling(cfgs / "sampling_v2.yaml")
    assert (v1.sample_version, v2.sample_version) == ("v1", "v2")
    same = {"seed", "family_salt", "min_first_turn_chars", "split_proportions"}
    assert v1.model_dump(include=same) == v2.model_dump(include=same)
    assert v2.counts == {**v1.counts, Split.survey: 1_000_000}


def _manifest(tmp_path, run_id: str, chunk: dict | None) -> str:
    m = tmp_path / f"{run_id}.yaml"
    body = {
        "run_id": run_id,
        "split": "survey",
        "sample_version": "v1",
        "source_revision": cli.FIXTURE_REVISION,
        "backends": ["bio_screen_v2"],
        "approved_by": "test",
        "checkpoint_every": 5,
    }
    if chunk is not None:
        body["chunk"] = chunk
    m.write_text(yaml.safe_dump(body))
    return str(m)


def _locators(tmp_path, run_id: str) -> set[str]:
    conn = sqlite3.connect(tmp_path / "fx" / "runs" / run_id / "ledger.sqlite")
    try:
        return {r[0] for r in conn.execute("SELECT locator_key FROM jobs")}
    finally:
        conn.close()


def test_cli_chunked_runs_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "FIXTURE_DATA", tmp_path / "fx")
    res = runner.invoke(cli.app, ["gen-fixtures", "--out", str(tmp_path / "fx"), "--n", "160"])
    assert res.exit_code == 0, res.output
    res = runner.invoke(cli.app, ["plan", "--fixtures", "--split", "survey"])
    assert res.exit_code == 0, res.output
    whole = json.loads(res.output)
    n_rows = whole["split_rows"]
    assert n_rows == whole["conversations"] > 40
    size = 20
    n_chunks = chunk_count(n_rows, size)
    res = runner.invoke(
        cli.app,
        ["plan", "--fixtures", "--split", "survey", "--chunk-index", "1", "--chunk-size", "20"],
    )
    assert res.exit_code == 0, res.output
    one = json.loads(res.output)
    assert one["chunk"] == {"index": 1, "size": size} and one["chunks_available"] == n_chunks
    assert one["conversations"] == size and one["per_backend"]["bio_screen_v2"]["jobs"] == size
    res = runner.invoke(
        cli.app,
        ["plan", "--fixtures", "--split", "survey", "--chunk-index", "99", "--chunk-size", "20"],
    )
    assert res.exit_code == 1 and "out of range" in res.output

    # one run per chunk: separate ledgers, disjoint conversations, together the whole split
    covered: set[str] = set()
    succeeded = 0
    for i in range(n_chunks):
        run_id = f"fxc-c{i:04d}"
        m = _manifest(tmp_path, run_id, {"index": i, "size": size})
        res = runner.invoke(cli.app, ["run", "--run-manifest", m, "--fixtures", "--mock-backends"])
        assert res.exit_code == 0, res.output
        locs = _locators(tmp_path, run_id)
        assert len(locs) == min(size, n_rows - i * size) and not (locs & covered)
        covered |= locs
        st = json.loads(
            runner.invoke(cli.app, ["status", "--run-manifest", m, "--fixtures"]).output
        )
        assert sum(st["counts"]["bio_screen_v2"].values()) == len(locs)
        succeeded += st["counts"]["bio_screen_v2"].get("succeeded", 0)
    assert len(covered) == n_rows

    # rolling artifacts: one summary per chunk, and a cumulative one over the chunks done so far
    outs = [str(tmp_path / "fx" / "runs" / f"fxc-c{i:04d}" / "outputs") for i in range(n_chunks)]
    res = runner.invoke(cli.app, ["summarize-run", "--outputs", outs[0]])
    assert res.exit_code == 0 and "Cumulative" not in res.output
    args = [a for o in outs for a in ("--outputs", o)]
    res = runner.invoke(cli.app, ["summarize-run", *args])
    assert res.exit_code == 0, res.output
    assert f"Cumulative over {n_chunks} runs." in res.output
    assert f"bio_screen_v2/bio_screen_v2: {succeeded} judgments" in res.output
    # a run listed twice is not double counted
    res = runner.invoke(cli.app, ["summarize-run", *args, "--outputs", outs[0]])
    assert f"bio_screen_v2/bio_screen_v2: {succeeded} judgments" in res.output

    # per-family counts: conversations joined to families through the ledgers and the manifest
    man = tmp_path / "fx" / "manifests" / "v1" / "survey.parquet"
    res = runner.invoke(cli.app, ["summarize-run", *args, "--manifest", str(man)])
    assert res.exit_code == 0, res.output
    fam_of = {
        r.locator_key: r.family_key for r in read_manifest(man.parents[1], "v1", Split.survey)
    }
    judged: set[str] = set()
    for i in range(n_chunks):
        conn = sqlite3.connect(tmp_path / "fx" / "runs" / f"fxc-c{i:04d}" / "ledger.sqlite")
        judged |= {
            r[0] for r in conn.execute("SELECT locator_key FROM jobs JOIN outputs USING(job_id)")
        }
        conn.close()
    n_fam = len({fam_of[k] for k in judged})
    assert len(judged) == succeeded and n_fam < succeeded  # the fixtures contain duplicates
    assert f"{succeeded} conversations in {n_fam} families" in res.output
    assert "not matched" not in res.output
    table = res.output[res.output.index("## Families") :]
    cells = [
        [int(c) for c in line.strip("|\n").split("|")[1:]]
        for line in table.splitlines()
        if line.startswith("| ") and not line.startswith("| label")
    ]
    assert sum(c[0] for c in cells) == sum(c[1] for c in cells) == succeeded
    assert all(c[2] <= c[1] for c in cells) and sum(c[2] for c in cells) >= n_fam
    conf = tmp_path / "fx" / "manifests" / "v1" / "confirmation" / "confirmation.parquet"
    res = runner.invoke(cli.app, ["summarize-run", *args, "--manifest", str(conf)])
    assert res.exit_code == 1 and "confirmation split is locked" in res.output

    # fail closed: wrong run_id for the chunk, index out of range, large split without a chunk
    bad_name = _manifest(tmp_path, "fxc-c0000-again", {"index": 1, "size": size})
    res = runner.invoke(
        cli.app, ["run", "--run-manifest", bad_name, "--fixtures", "--mock-backends"]
    )
    assert res.exit_code == 1 and "run_id names its chunk" in res.output
    bad_index = _manifest(tmp_path, "fxc-c0099", {"index": 99, "size": size})
    res = runner.invoke(cli.app, ["preflight", "--run-manifest", bad_index, "--fixtures"])
    assert res.exit_code == 1 and "[FAIL] chunk index in range" in res.output
    for mod in (plan, preflight, cli):
        monkeypatch.setattr(mod, "MAX_UNCHUNKED_ROWS", 10)
    unchunked = _manifest(tmp_path, "fxc-whole", None)
    res = runner.invoke(cli.app, ["preflight", "--run-manifest", unchunked, "--fixtures"])
    assert res.exit_code == 1 and "[FAIL] chunk named for large split" in res.output
    res = runner.invoke(
        cli.app,
        ["run", "--run-manifest", unchunked, "--fixtures", "--mock-backends", "--skip-preflight"],
    )
    assert res.exit_code == 1 and "must name a chunk" in res.output
    res = runner.invoke(cli.app, ["plan", "--fixtures", "--split", "survey"])
    assert res.exit_code == 0 and "conversations" not in json.loads(res.output)
    assert json.loads(res.output)["chunks_available"] == chunk_count(n_rows, 5000)


def test_chunk_shards_hold_exactly_the_views_of_each_chunk(
    fixture_source, revision, sampling_cfg, tmp_path
):
    man, chunks = tmp_path / "manifests", tmp_path / "chunks"
    write_manifests(man, sampling_cfg, sample(iter_views(fixture_source, revision), sampling_cfg))
    v, size, mc = sampling_cfg.sample_version, 6, sampling_cfg.min_first_turn_chars
    n_rows = manifest_row_count(man, v, Split.survey)
    res = write_chunk_shards(fixture_source, revision, man, chunks, v, Split.survey, size, mc)
    assert res == {"chunks": chunk_count(n_rows, size), "rows": n_rows}
    shard_dir = chunk_shard_dir(chunks, v, Split.survey, size)
    assert (shard_dir / COMPLETE).exists() and not list(chunks.rglob("*.partial"))
    for i in range(res["chunks"]):
        spec = ChunkSpec(index=i, size=size)
        keys = {r.locator_key for r in read_manifest_chunk(man, v, Split.survey, spec)}
        cached = read_chunk_views(chunks, v, Split.survey, spec, revision, mc, keys)
        # identical to the views built straight from the source, quirks included
        assert cached == load_views_by_key(fixture_source, revision, keys, mc)
    spec = ChunkSpec(index=0, size=size)
    keys = {r.locator_key for r in read_manifest_chunk(man, v, Split.survey, spec)}
    # no shards for another chunk size: the caller falls back to the source
    other = ChunkSpec(index=0, size=7)
    assert read_chunk_views(chunks, v, Split.survey, other, revision, mc, keys) is None
    # fail closed on any mismatch between the shards and the run
    with pytest.raises(ValueError, match="another revision or family rule"):
        read_chunk_views(chunks, v, Split.survey, spec, revision, mc + 1, keys)
    with pytest.raises(ValueError, match="another revision or family rule"):
        read_chunk_views(chunks, v, Split.survey, spec, "other-revision", mc, keys)
    with pytest.raises(ValueError, match="does not match the manifest chunk"):
        read_chunk_views(chunks, v, Split.survey, spec, revision, mc, keys | {"x:y:1"})
    # immutable, and never for the confirmation split
    with pytest.raises(FileExistsError):
        write_chunk_shards(fixture_source, revision, man, chunks, v, Split.survey, size, mc)
    with pytest.raises(PermissionError):
        write_chunk_shards(fixture_source, revision, man, chunks, v, Split.confirmation, size, mc)
    with pytest.raises(PermissionError):
        read_chunk_views(chunks, v, Split.confirmation, spec, revision, mc, keys)
    assert chunk_shard_path(shard_dir, 3).name == "chunk-0003.parquet"


def test_cli_chunk_runs_load_from_chunk_shards(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "FIXTURE_DATA", tmp_path / "fx")
    assert (
        runner.invoke(
            cli.app, ["gen-fixtures", "--out", str(tmp_path / "fx"), "--n", "160"]
        ).exit_code
        == 0
    )
    assert runner.invoke(cli.app, ["plan", "--fixtures", "--split", "survey"]).exit_code == 0
    res = runner.invoke(
        cli.app, ["write-chunks", "--fixtures", "--split", "survey", "--chunk-size", "20"]
    )
    assert res.exit_code == 0, res.output
    out = json.loads(res.output)
    assert out["rows"] > 40 and out["chunks"] == chunk_count(out["rows"], 20)
    assert "content" not in res.output
    again = runner.invoke(
        cli.app, ["write-chunks", "--fixtures", "--split", "survey", "--chunk-size", "20"]
    )
    assert again.exit_code == 1 and "already exist" in again.output
    conf = runner.invoke(cli.app, ["write-chunks", "--fixtures", "--split", "confirmation"])
    assert conf.exit_code == 1 and "confirmation split is locked" in conf.output

    def no_source_scan(*a, **k):  # noqa: ANN002, ANN003, ANN202
        raise AssertionError("chunk run read the source shards although a chunk shard exists")

    monkeypatch.setattr(cli, "load_views_by_key", no_source_scan)
    m = _manifest(tmp_path, "shard-c0001", {"index": 1, "size": 20})
    res = runner.invoke(cli.app, ["run", "--run-manifest", m, "--fixtures", "--mock-backends"])
    assert res.exit_code == 0, res.output
    assert len(_locators(tmp_path, "shard-c0001")) == 20
    res = runner.invoke(
        cli.app,
        ["plan", "--fixtures", "--split", "survey", "--chunk-index", "1", "--chunk-size", "20"],
    )
    assert res.exit_code == 0 and json.loads(res.output)["conversations"] == 20


def test_summary_never_prints_free_text_field_values():
    """A judge that answers an enumerated field with a sentence, or adds a `note` key of its own,
    must not get that prose into the counts-only summary."""
    from wildchat_labeling.review.summary import HIDDEN, render_markdown, summarize

    def row(i: int, fields: dict) -> dict:
        return {
            "job_id": f"j{i}",
            "backend": "bio_screen_v2",
            "spec": "bio_screen_v2",
            "verdict": {"label": "none", "categories": [], "fields": fields},
        }

    prose = "the conversation is about a made up thing and nothing else at all"
    rows = [
        row(1, {"mode": "direct", "domain": "genetics_genomics_bioinformatics", "note": prose}),
        row(2, {"mode": prose, "domain": "n/a"}),
        row(3, {"mode": "direct", "domain": "short but five words here"}),
    ]
    out = summarize(rows)["bio_screen_v2/bio_screen_v2"]["fields"]
    assert out["note"] == {HIDDEN: 1}
    kept = summarize([row(4, {"note": "no level-2 taxonomy"})])
    assert kept["bio_screen_v2/bio_screen_v2"]["fields"]["note"] == {"no level-2 taxonomy": 1}
    assert out["mode"] == {"direct": 2, HIDDEN: 1}
    assert out["domain"] == {"genetics_genomics_bioinformatics": 1, "n/a": 1, HIDDEN: 1}
    text = render_markdown(summarize(rows))
    assert "made up thing" not in text and "five words" not in text and HIDDEN in text


def _script(name: str):  # noqa: ANN202
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_label_index_and_review_fetch_without_a_pod(tmp_path, monkeypatch, capsys):
    """The label index has one text-free row per conversation, and review_fetch turns a selection of
    it into a restricted markdown file by reading only the chunk shards it needs."""
    fx = tmp_path / "fx"
    monkeypatch.setattr(cli, "FIXTURE_DATA", fx)
    assert runner.invoke(cli.app, ["gen-fixtures", "--out", str(fx), "--n", "160"]).exit_code == 0
    assert runner.invoke(cli.app, ["plan", "--fixtures", "--split", "survey"]).exit_code == 0
    assert (
        runner.invoke(
            cli.app, ["write-chunks", "--fixtures", "--split", "survey", "--chunk-size", "20"]
        ).exit_code
        == 0
    )
    (fx / "runs").mkdir(exist_ok=True)
    for i in (0, 1):
        m = fx / "runs" / f"ix-c{i:04d}.manifest.yaml"
        m.write_text(
            yaml.safe_dump(
                {
                    "run_id": f"ix-c{i:04d}",
                    "split": "survey",
                    "sample_version": "v1",
                    "source_revision": cli.FIXTURE_REVISION,
                    "backends": ["bio_screen_v2"],
                    "approved_by": "test",
                    "chunk": {"index": i, "size": 20},
                }
            )
        )
        res = runner.invoke(
            cli.app, ["run", "--run-manifest", str(m), "--fixtures", "--mock-backends"]
        )
        assert res.exit_code == 0, res.output
    man = fx / "manifests" / "v1" / "survey.parquet"
    # the mock judge writes no evidence; give two succeeded jobs of chunk 0 a synthetic sentence
    conn = sqlite3.connect(fx / "runs" / "ix-c0000" / "ledger.sqlite")
    with_ev = []
    for job_id, jj in conn.execute("SELECT job_id, judgment_json FROM outputs").fetchall():
        j = json.loads(jj)
        if j["verdict"]["label"] == "none" or len(with_ev) == 2:
            continue
        j["verdict"]["fields"]["evidence"] = f"SYNTHETIC-EVIDENCE for {job_id[:6]}"
        conn.execute("UPDATE outputs SET judgment_json=? WHERE job_id=?", (json.dumps(j), job_id))
        with_ev.append(job_id)
    conn.commit()
    conn.close()
    bli = _script("build_label_index")
    table, ev = bli.build(fx / "runs", "ix", man)
    assert sorted(ev.column("job_id").to_pylist()) == sorted(with_ev)
    assert all(e.startswith("SYNTHETIC-EVIDENCE") for e in ev.column("evidence").to_pylist())
    assert "SYNTHETIC-EVIDENCE" not in str(table.to_pylist())  # the index itself stays text-free
    rows = table.to_pylist()
    assert len(rows) == 40 and {r["chunk"] for r in rows} == {0, 1}
    assert not {"evidence", "raw_output", "content"} & set(table.column_names)
    ok = [r for r in rows if r["status"] == "succeeded"]
    assert 0 < len(ok) < 40  # the mock injects failures
    assert all(r["label"] in {"none", "incidental", "substantive"} for r in ok)
    assert all(r["label"] is None and r["last_failure"] for r in rows if r["status"] != "succeeded")
    assert all(r["family_key"] and r["total_tokens"] is not None for r in rows)
    meta = {k.decode(): v.decode() for k, v in table.schema.metadata.items()}
    assert meta == {"base": "ix", "sample_version": "v1", "split": "survey", "chunk_size": "20"}
    with pytest.raises(PermissionError):
        bli.build_index(fx / "runs", "ix", fx / "manifests" / "v1" / "confirmation" / "c.parquet")
    monkeypatch.setattr("sys.argv", ["build_label_index.py", str(fx / "runs"), "ix", str(man)])
    assert bli.main() == 0
    assert (fx / "runs" / "ix.labels.parquet").exists()
    assert (fx / "runs" / "ix.evidence.parquet").exists()
    assert "SYNTHETIC-EVIDENCE" not in capsys.readouterr().out

    rf = _script("review_fetch")
    common = ["--store", "local", "--root", str(fx), "--base", "ix"]
    out = tmp_path / "notes" / "review.md"
    assert rf.main([*common, "--label", "substantive,incidental", "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    info = json.loads(printed)
    want = [r for r in ok if r["label"] in {"substantive", "incidental"}]
    assert info["selected"] == info["conversations_written"] == len(want) > 0
    text = out.read_text()
    assert text.startswith("# Review: ix") and "RESTRICTED" in text
    assert text.count("\n## ") == len(want) and "**USER**" in text
    assert "USER" not in printed and "lorem" not in printed.lower()
    # the judge's evidence is in the restricted file for the jobs that have one, never on stdout
    n_ev = sum(1 for r in want if r["job_id"] in with_ev)
    assert (
        info["with_evidence"] == n_ev == text.count("- judge's evidence: SYNTHETIC-EVIDENCE") == 2
    )
    assert "SYNTHETIC-EVIDENCE" not in printed
    # without an evidence file the review is still written
    (fx / "runs" / "ix.evidence.parquet").rename(fx / "runs" / "ix.evidence.parquet.away")
    out0 = tmp_path / "notes" / "no-evidence.md"
    assert rf.main([*common, "--label", "substantive,incidental", "--out", str(out0)]) == 0
    assert json.loads(capsys.readouterr().out)["with_evidence"] == 0
    assert "judge's evidence" not in out0.read_text()
    # unlabeled conversations, a seeded sample, and the guard against writing into a repository
    out2 = tmp_path / "notes" / "unlabeled.md"
    assert rf.main([*common, "--unlabeled", "--limit", "3", "--out", str(out2)]) == 0
    assert json.loads(capsys.readouterr().out)["selected"] == min(3, 40 - len(ok))
    repo_file = Path(__file__).resolve().parents[1] / "reports" / "should-not-exist.md"
    assert rf.main([*common, "--unlabeled", "--out", str(repo_file)]) == 2
    assert not repo_file.exists()
