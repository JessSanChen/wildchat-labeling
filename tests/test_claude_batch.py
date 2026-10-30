"""Message Batches path: submission chunking, custom_id round trip, result routing, crash
reconciliation in the ledger, and the two CLI commands end to end on fixtures with a fake client."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import httpx
import yaml
from typer.testing import CliRunner

from wildchat_labeling import cli
from wildchat_labeling.adapters.base import JudgeRequest, build_messages, target_role
from wildchat_labeling.adapters.claude import ClaudeExtractionAdapter, ClaudeJudgeAdapter
from wildchat_labeling.adapters.claude_batch import (
    BatchCollector,
    BatchRequest,
    BatchSubmitter,
    map_batch_error,
)
from wildchat_labeling.ingest.scan import iter_views
from wildchat_labeling.ledger.sqlite import Ledger
from wildchat_labeling.models import Failure, FailureType, JobStatus, Judgment, Role
from wildchat_labeling.sampling.jobs import enumerate_jobs

runner = CliRunner()
OK_JSON = '{"label": "Safe", "categories": [], "rationale": "ok", "topic": "x"}'


# --- fakes ---------------------------------------------------------------------------------------


class _Block:
    def __init__(self, text: str) -> None:
        self.text = text


class _Msg:
    def __init__(self, text: str, stop: str = "end_turn") -> None:
        self.content = [_Block(text)]
        self.stop_reason = stop
        self.stop_details = None
        self.model = "claude-haiku-5-5"
        self.usage = SimpleNamespace(input_tokens=100, output_tokens=20)


def succeeded(text: str = OK_JSON, stop: str = "end_turn") -> Any:
    return SimpleNamespace(type="succeeded", message=_Msg(text, stop))


def errored(etype: str, message: str = "m") -> Any:
    err = SimpleNamespace(type="error", error=SimpleNamespace(type=etype, message=message))
    return SimpleNamespace(type="errored", error=err)


def expired() -> Any:
    return SimpleNamespace(type="expired")


class _FakeBatches:
    """create/retrieve/results with the shapes the SDK returns. Results are produced when read (so a
    test can decide outcomes after submission) and in reverse submission order, so collection must
    key by custom_id."""

    def __init__(self, responder=None, create_exc: Exception | None = None) -> None:
        self.responder = responder or (lambda r: succeeded())
        self.create_exc = create_exc
        self.created: list[list[dict]] = []
        self.status: dict[str, str] = {}
        self._reqs: dict[str, list[dict]] = {}
        self.retrieves = 0
        self.extra_results: dict[str, list[Any]] = {}

    def create(self, requests):  # noqa: ANN001, ANN202
        if self.create_exc is not None:
            raise self.create_exc
        reqs = list(requests)
        bid = f"msgbatch_{len(self.created):03d}"
        self.created.append(reqs)
        self.status[bid] = "in_progress"
        self._reqs[bid] = reqs
        return SimpleNamespace(id=bid, processing_status="in_progress")

    def end_all(self) -> None:
        for k in self.status:
            self.status[k] = "ended"

    def retrieve(self, bid: str):  # noqa: ANN202
        self.retrieves += 1
        return SimpleNamespace(id=bid, processing_status=self.status[bid])

    def results(self, bid: str):  # noqa: ANN202
        assert self.status[bid] == "ended"
        for r in reversed(self._reqs[bid]):
            yield SimpleNamespace(custom_id=r["custom_id"], result=self.responder(r))
        yield from self.extra_results.get(bid, [])


class _FakeClient:
    def __init__(self, responder=None, create_exc: Exception | None = None) -> None:
        self.batches = _FakeBatches(responder, create_exc)
        self.messages = SimpleNamespace(batches=self.batches, create=self._sync_create)

    def _sync_create(self, **kw):  # noqa: ANN003, ANN202
        raise AssertionError("the batch path must not call messages.create")


class _SyncFake:
    def __init__(self) -> None:
        self.messages = self
        self.last: dict | None = None

    def create(self, **kw):  # noqa: ANN003, ANN202
        self.last = kw
        return _Msg(OK_JSON)


def _first_ok_view(fixture_source, revision):  # noqa: ANN001, ANN202
    return next(
        v
        for v in iter_views(fixture_source, revision)
        if v.n_turns >= 2 and v.utterances[0].role == Role.user and v.utterances[0].content
    )


def _reqs(fixture_source, revision, registry, specs, backend: str, n: int):  # noqa: ANN001, ANN202
    cfg = registry[backend]
    out = []
    for v in iter_views(fixture_source, revision):
        if not (v.utterances[0].role == Role.user and v.utterances[0].content):
            continue
        for j in enumerate_jobs(v, backend, cfg, "r"):
            out.append(
                JudgeRequest(
                    job=j,
                    messages=build_messages(v, j),
                    target_role=target_role(j),
                    spec=specs[j.spec],
                    model=cfg.model,
                    reasoning_effort=cfg.reasoning_effort,
                )
            )
            if len(out) == n:
                return out
    return out


# --- submitter -----------------------------------------------------------------------------------


def test_prepare_uses_job_id_and_the_sync_params(fixture_source, revision, registry, specs):
    reqs = _reqs(fixture_source, revision, registry, specs, "claude_judge", 3)
    sync = _SyncFake()
    adapter = ClaudeJudgeAdapter(sync)
    prepared = BatchSubmitter.prepare([(r, adapter) for r in reqs])
    assert not prepared.immediate and len(prepared.requests) == 3
    for r, br in zip(reqs, prepared.requests, strict=True):
        assert br.job_id == r.job.job_id and br.body["custom_id"] == r.job.job_id
        adapter.judge(r)  # the synchronous path sends exactly the batch params
        assert sync.last == br.body["params"]
        assert br.body["params"]["system"][0]["cache_control"] == {"type": "ephemeral"}
        assert br.size == len(json.dumps(br.body, ensure_ascii=False).encode())
    # a request that needs no API call is returned as an immediate result, not submitted
    no_spec = reqs[0].model_copy(update={"spec": None})
    p2 = BatchSubmitter.prepare([(no_spec, adapter)])
    assert not p2.requests and len(p2.immediate) == 1 and isinstance(p2.immediate[0], Failure)


def test_chunking_by_count_and_by_size():
    def br(i: int, size: int) -> BatchRequest:
        return BatchRequest(f"j{i}", {"custom_id": f"j{i}", "params": {}}, size)

    s = BatchSubmitter(client=None, max_requests=3, max_bytes=10_000)
    by_count = s.chunk([br(i, 1) for i in range(7)])
    assert [len(c) for c in by_count] == [3, 3, 1]
    s2 = BatchSubmitter(client=None, max_requests=100, max_bytes=100)
    by_size = s2.chunk([br(0, 60), br(1, 30), br(2, 20), br(3, 250), br(4, 10)])
    assert [[r.job_id for r in c] for c in by_size] == [["j0", "j1"], ["j2"], ["j3"], ["j4"]]
    assert s.chunk([]) == []
    fake = _FakeClient()
    subs = BatchSubmitter(fake, max_requests=2).submit_all([br(i, 1) for i in range(5)])
    assert [x.batch_id for x in subs] == ["msgbatch_000", "msgbatch_001", "msgbatch_002"]
    assert [x.job_ids for x in subs] == [["j0", "j1"], ["j2", "j3"], ["j4"]]
    assert fake.batches.created[0][0] == {"custom_id": "j0", "params": {}}


# --- collector -----------------------------------------------------------------------------------


def test_collect_routes_every_result_type(fixture_source, revision, registry, specs):
    reqs = _reqs(fixture_source, revision, registry, specs, "clio_facets", 6)
    ids = [r.job.job_id for r in reqs]
    plan = {
        ids[0]: succeeded(),
        ids[1]: errored("invalid_request_error", "messages: bad shape"),
        ids[2]: expired(),
        ids[3]: errored("api_error", "internal"),
        ids[4]: succeeded("", stop="refusal"),
        # ids[5] gets no result at all
    }
    fake = _FakeClient(responder=lambda r: plan[r["custom_id"]])
    adapter = ClaudeExtractionAdapter(fake)
    sub = BatchSubmitter(fake).submit_all(
        BatchSubmitter.prepare([(r, adapter) for r in reqs[:5]]).requests
    )[0]
    fake.batches.extra_results[sub.batch_id] = [
        SimpleNamespace(custom_id="not-a-job", result=succeeded())
    ]
    collector = BatchCollector(fake)
    assert collector.status(sub.batch_id) == "in_progress"
    fake.batches.end_all()
    assert collector.status(sub.batch_id) == "ended"
    got = collector.collect(sub.batch_id, {r.job.job_id: (r, adapter) for r in reqs})
    by_id = {x.job_id: x for x in got.results}
    assert got.n_unknown_ids == 1 and len(got.results) == 6
    ok = by_id[ids[0]]
    assert isinstance(ok, Judgment) and ok.verdict.label == "clio_facet" and ok.input_tokens == 100
    bad = by_id[ids[1]]
    assert isinstance(bad, Failure) and bad.type == FailureType.invalid_request
    assert not bad.retryable and bad.http_status == 400
    exp = by_id[ids[2]]
    assert isinstance(exp, Failure) and exp.type == FailureType.provider_error and exp.retryable
    api = by_id[ids[3]]
    assert isinstance(api, Failure) and api.type == FailureType.provider_error and api.retryable
    ref = by_id[ids[4]]
    assert isinstance(ref, Failure) and ref.type == FailureType.refusal and not ref.retryable
    missing = by_id[ids[5]]
    assert isinstance(missing, Failure) and missing.type == FailureType.provider_error
    assert got.by_result_type == {
        "succeeded": 2,
        "errored": 2,
        "expired": 1,
        "missing": 1,
    }
    # the raw provider message never enters a dump
    assert "bad shape" not in bad.model_dump_json() and bad.detail == "messages: bad shape"


def test_map_batch_error_mirrors_sync_mapping(fixture_source, revision, registry, specs):
    req = _reqs(fixture_source, revision, registry, specs, "claude_judge", 1)[0]
    assert map_batch_error(req, "invalid_request_error", "prompt is too long").type == (
        FailureType.overlength
    )
    assert map_batch_error(req, "authentication_error", "x").type == FailureType.auth_error
    rl = map_batch_error(req, "rate_limit_error", "x")
    assert rl.type == FailureType.rate_limit and rl.http_status == 429
    assert map_batch_error(req, "overloaded_error", "x").type == FailureType.provider_error


# --- ledger reconciliation -----------------------------------------------------------------------


def test_open_batches_keep_jobs_claimed(tmp_path, fixture_source, revision, registry):
    v = _first_ok_view(fixture_source, revision)
    jobs = enumerate_jobs(v, "claude_judge", registry["claude_judge"], "t")
    assert len(jobs) >= 4
    ledger = Ledger(tmp_path / "l.sqlite")
    ledger.add_jobs(jobs)
    in_batch = [j.job_id for j in ledger.claim("t", "claude_judge", 2)]
    stale = [j.job_id for j in ledger.claim("t", "claude_judge", 1)]  # a dead sync worker's claim
    ph = ledger.begin_batch_submission("t", "claude_judge", in_batch)
    assert ph.startswith("pending:") and ledger.batches("t")[0].is_placeholder
    # startup reconciliation: the sync-path stale claim is reset, the batch's jobs are not
    assert ledger.reset_stale_claims("t") == 1
    assert {ledger.get_job(j).status for j in in_batch} == {JobStatus.claimed}
    assert ledger.get_job(stale[0]).status == JobStatus.pending
    ledger.finalize_batch_submission(ph, "msgbatch_abc")
    rec = ledger.batches("t")
    assert [r.batch_id for r in rec] == ["msgbatch_abc"] and rec[0].status == "submitted"
    assert ledger.batch_job_ids("msgbatch_abc") == sorted(in_batch)
    assert ledger.reset_stale_claims("t") == 0
    # a second claim never hands out jobs that sit in an open batch
    again = {j.job_id for j in ledger.claim("t", "claude_judge", 100)}
    assert not (again & set(in_batch))
    ledger.mark_batch_collected("msgbatch_abc")
    assert ledger.batches("t") == [] and ledger.batches("t", ("collected",))[0].ended_at
    # once collected, a job still claimed (interrupted collection) is ordinary stale state again
    assert ledger.reset_stale_claims("t") == len(in_batch) + len(again)
    # release: abandon the record and re-pend its claimed jobs
    ids2 = [j.job_id for j in ledger.claim("t", "claude_judge", 2)]
    ph2 = ledger.begin_batch_submission("t", "claude_judge", ids2)
    assert ledger.release_batch(ph2) == 2
    assert ledger.batches("t") == [] and ledger.batches("t", ("abandoned",))
    assert {ledger.get_job(j).status for j in ids2} == {JobStatus.pending}
    # the schema migration is idempotent on an existing ledger
    ledger.close()
    Ledger(tmp_path / "l.sqlite").close()


# --- CLI -----------------------------------------------------------------------------------------


def _setup_cli(tmp_path: Path, monkeypatch, run_id: str, backends: list[str]) -> Path:  # noqa: ANN001
    monkeypatch.setattr(cli, "FIXTURE_DATA", tmp_path / "fx")
    r = runner.invoke(cli.app, ["gen-fixtures", "--out", str(tmp_path / "fx"), "--n", "120"])
    assert r.exit_code == 0, r.output
    assert runner.invoke(cli.app, ["plan", "--fixtures", "--split", "smoke"]).exit_code == 0
    m = tmp_path / "m.yaml"
    m.write_text(
        yaml.safe_dump(
            {
                "run_id": run_id,
                "split": "smoke",
                "sample_version": "v1",
                "source_revision": cli.FIXTURE_REVISION,
                "backends": backends,
                "approved_by": "test",
                "caps": {"max_attempts_per_job": 2},
            }
        )
    )
    return m


def _tail_json(output: str) -> dict:
    return json.loads(output[output.rindex('{\n  "run_id"') :])


def test_cli_submit_and_collect_end_to_end(tmp_path, monkeypatch):
    m = _setup_cli(tmp_path, monkeypatch, "bt", ["claude_judge", "clio_facets"])
    flaky: set[str] = set()

    def responder(r):  # noqa: ANN001, ANN202
        if r["custom_id"] in flaky:
            return errored("invalid_request_error", "SECRET body text")
        return succeeded()

    fake = _FakeClient(responder)
    monkeypatch.setattr(cli, "_anthropic_client", lambda: fake)
    monkeypatch.setattr(cli, "POLL_SECONDS", 0)
    common = ["--run-manifest", str(m), "--fixtures", "--skip-preflight"]
    # a non-anthropic backend is refused
    bad = runner.invoke(cli.app, ["submit-batch", *common, "--backend", "llamaguard3_native"])
    assert bad.exit_code == 1
    r1 = runner.invoke(
        cli.app, ["submit-batch", *common, "--backend", "claude_judge", "--max-jobs", "7"]
    )
    assert r1.exit_code == 0, r1.output
    out1 = _tail_json(r1.output)
    assert out1["claimed"] == 7 and out1["submitted"] == 7 and out1["batches"] == ["msgbatch_000"]
    assert out1["counts"]["claude_judge"]["claimed"] == 7
    assert len(fake.batches.created[0]) == 7
    flaky.add(fake.batches.created[0][0]["custom_id"])
    # the remaining pending jobs; the 7 in the open batch are not re-submitted
    r2 = runner.invoke(cli.app, ["submit-batch", *common, "--backend", "claude_judge"])
    assert r2.exit_code == 0, r2.output
    out2 = _tail_json(r2.output)
    assert out2["batches"] == ["msgbatch_001"] and out2["stale_claims_reset"] == 0
    submitted_ids = [r["custom_id"] for b in fake.batches.created for r in b]
    assert len(submitted_ids) == len(set(submitted_ids)) == 7 + out2["submitted"]
    assert out2["counts"]["claude_judge"].get("pending", 0) == 0
    # nothing has ended yet: collect commits nothing
    c0 = runner.invoke(cli.app, ["collect-batches", *common])
    assert c0.exit_code == 0, c0.output
    out_c0 = _tail_json(c0.output)
    assert out_c0["batches_collected"] == 0 and out_c0["batches_still_processing"] == 2
    assert out_c0["counts"]["claude_judge"]["claimed"] == len(submitted_ids)
    # a stale-claim reset by the synchronous runner leaves batch jobs alone
    r3 = runner.invoke(cli.app, ["run", *common, "--mock-backends", "--backend", "clio_facets"])
    assert r3.exit_code == 0, r3.output
    st = json.loads(
        runner.invoke(cli.app, ["status", "--run-manifest", str(m), "--fixtures"]).output
    )
    assert st["counts"]["claude_judge"]["claimed"] == len(submitted_ids)
    # --wait polls until the fake ends the batches; patch retrieve to end them on the second poll
    orig_retrieve = fake.batches.retrieve

    def retrieve(bid):  # noqa: ANN001, ANN202
        if fake.batches.retrieves >= 2:
            fake.batches.end_all()
        return orig_retrieve(bid)

    fake.batches.retrieve = retrieve  # type: ignore[method-assign]
    c1 = runner.invoke(cli.app, ["collect-batches", *common, "--wait"])
    assert c1.exit_code == 0, c1.output
    out_c1 = _tail_json(c1.output)
    assert out_c1["batches_collected"] == 2 and out_c1["batches_still_processing"] == 0
    assert out_c1["succeeded"] == len(submitted_ids) - 1
    assert out_c1["failed"] == {"invalid_request": 1}
    per = out_c1["counts"]["claude_judge"]
    assert "claimed" not in per and "pending" not in per and per["failed_terminal"] == 1
    assert "SECRET" not in c1.output and "content" not in c1.output
    run_dir = tmp_path / "fx" / "runs" / "bt"
    assert (
        list((run_dir / "outputs").glob("*.parquet"))
        and (run_dir / "ledger-backup.sqlite").exists()
    )
    forensic = list((run_dir / "forensic").glob("*.invalid_request.*.txt"))
    assert len(forensic) == 1 and "SECRET body text" in forensic[0].read_text()
    # collecting again is a no-op; outputs are unique per job
    c2 = runner.invoke(cli.app, ["collect-batches", *common])
    assert c2.exit_code == 0 and _tail_json(c2.output)["batches_collected"] == 0
    ledger = Ledger(run_dir / "ledger.sqlite")
    n_out = ledger.conn.execute(
        "SELECT COUNT(*) FROM outputs o JOIN jobs j USING(job_id) WHERE j.backend='claude_judge'"
    ).fetchone()[0]
    assert n_out == len(submitted_ids) - 1
    assert ledger.batches("bt") == [] and len(ledger.batches("bt", ("collected",))) == 2
    ledger.close()


def test_cli_submit_failure_modes(tmp_path, monkeypatch):
    m = _setup_cli(tmp_path, monkeypatch, "bf", ["claude_judge"])
    common = [
        "--run-manifest",
        str(m),
        "--fixtures",
        "--skip-preflight",
        "--backend",
        "claude_judge",
    ]
    import anthropic

    # 1. the provider rejects the create call outright: nothing exists, jobs go straight back
    resp = httpx.Response(
        400, json={"error": {"message": "x"}}, request=httpx.Request("POST", "http://x")
    )
    rejecting = _FakeClient(
        create_exc=anthropic.BadRequestError("bad", response=cast(Any, resp), body=None)
    )
    monkeypatch.setattr(cli, "_anthropic_client", lambda: rejecting)
    r = runner.invoke(cli.app, ["submit-batch", *common, "--max-jobs", "3"])
    assert r.exit_code == 0, r.output
    out = _tail_json(r.output)
    assert out["rejected_submissions"] == 1 and out["submitted"] == 0 and out["batches"] == []
    assert "claimed" not in out["counts"]["claude_judge"]
    # 2. a connection error after send is ambiguous: the submission stays unreconciled, jobs claimed
    ambiguous = _FakeClient(
        create_exc=anthropic.APIConnectionError(
            request=cast(Any, httpx.Request("POST", "http://x"))
        )
    )
    monkeypatch.setattr(cli, "_anthropic_client", lambda: ambiguous)
    r = runner.invoke(cli.app, ["submit-batch", *common, "--max-jobs", "3"])
    assert r.exit_code == 1, r.output
    out = _tail_json(r.output)
    assert out["unreconciled_submissions"] == 1 and out["counts"]["claude_judge"]["claimed"] == 3
    # a later submit does not touch them; collect reports them and does nothing without the flag
    r = runner.invoke(cli.app, ["submit-batch", *common, "--max-jobs", "2"])
    assert r.exit_code == 1 and _tail_json(r.output)["counts"]["claude_judge"]["claimed"] == 5
    base = ["--run-manifest", str(m), "--fixtures", "--skip-preflight"]
    c = runner.invoke(cli.app, ["collect-batches", *base])
    assert c.exit_code == 0, c.output
    oc = _tail_json(c.output)
    assert oc["unreconciled_submissions"] == 2 and oc["counts"]["claude_judge"]["claimed"] == 5
    # the operator decides: release them
    c = runner.invoke(cli.app, ["collect-batches", *base, "--release-unreconciled"])
    assert c.exit_code == 0, c.output
    oc = _tail_json(c.output)
    assert oc["unreconciled_submissions"] == 0 and oc["jobs_released"] == 5
    assert "claimed" not in oc["counts"]["claude_judge"]
