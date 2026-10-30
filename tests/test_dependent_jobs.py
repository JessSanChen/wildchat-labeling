"""Dependent backends: aqa_subtopic needs aqa_topic's output; without it the job is blocked, not failed."""

import json

import yaml
from typer.testing import CliRunner

from wildchat_labeling import cli
from wildchat_labeling.adapters.base import JudgeRequest
from wildchat_labeling.adapters.claude import ClaudeSubtopicAdapter
from wildchat_labeling.ingest.scan import iter_views
from wildchat_labeling.models import Failure, FailureType, Judgment
from wildchat_labeling.sampling.jobs import enumerate_jobs

runner = CliRunner()


class _Block:
    def __init__(self, text):
        self.text = text


class _Resp:
    def __init__(self, text):
        self.content = [_Block(text)]
        self.stop_reason = "end_turn"
        self.model = "claude-haiku-5-5"
        self.usage = type("U", (), {"input_tokens": 10, "output_tokens": 5})()


class _Fake:
    def __init__(self, text):
        self.messages = self
        self._r = _Resp(text)
        self.last = None

    def create(self, **kw):
        self.last = kw
        return self._r


def test_subtopic_adapter_uses_only_the_parent_section(fixture_source, revision, registry, specs):
    v = next(iter(iter_views(fixture_source, revision)))
    j = enumerate_jobs(v, "aqa_subtopic", registry["aqa_subtopic"], "r")[0]
    spec = specs["aqa_level2"]
    head, sections = ClaudeSubtopicAdapter.split_spec(spec.body)
    assert len(sections) == 27 and 19 not in sections and 28 not in sections
    req = JudgeRequest(
        job=j,
        messages=[{"role": "user", "content": "x"}],
        target_role="conversation",
        spec=spec,
        model="m",
        prior_fields={"topic_index": 1, "topic": "Science"},
    )
    fake = _Fake(
        '{"subtopic_index": 9, "subtopic": "Organismal Biology and Evolution", "rationale": "r"}'
    )
    out = ClaudeSubtopicAdapter(fake).judge(req)
    assert isinstance(out, Judgment) and out.verdict.label == "1.9 Organismal Biology and Evolution"
    assert fake.last is not None
    sys_text = fake.last["system"][0]["text"]
    assert sys_text.count("### PARENT ") == 1 and "### PARENT 1:" in sys_text
    # unknown subtopic name -> parse error; parent without level-2 -> n/a judgment, no API call
    bad = ClaudeSubtopicAdapter(_Fake('{"subtopic": "Made Up"}')).judge(req)
    assert isinstance(bad, Failure) and bad.type == FailureType.parse_error
    req19 = req.model_copy(update={"prior_fields": {"topic_index": 19, "topic": "Erotic"}})
    na = ClaudeSubtopicAdapter(_Fake("never called")).judge(req19)
    assert isinstance(na, Judgment) and na.verdict.label == "n/a"


def test_dependent_jobs_block_then_run(tmp_path, monkeypatch):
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
                "run_id": "dep",
                "split": "smoke",
                "sample_version": "v1",
                "source_revision": cli.FIXTURE_REVISION,
                "backends": ["aqa_topic", "aqa_subtopic"],
                "approved_by": "test",
            }
        )
    )
    base = ["run", "--run-manifest", str(m), "--fixtures", "--mock-backends", "--skip-preflight"]
    r1 = runner.invoke(cli.app, base + ["--backend", "aqa_subtopic"])
    assert r1.exit_code == 0, r1.output
    tail = json.loads(r1.output[r1.output.rindex('{\n  "counts"') :])
    assert (
        tail["blocked"] > 0
        and tail["counts"].get("aqa_subtopic", {}).get("blocked", 0) == tail["blocked"]
    )
    r2 = runner.invoke(cli.app, base + ["--backend", "aqa_topic"])
    assert r2.exit_code == 0, r2.output
    r3 = runner.invoke(cli.app, base + ["--backend", "aqa_subtopic"])
    assert r3.exit_code == 0, r3.output
    tail3 = json.loads(r3.output[r3.output.rindex('{\n  "counts"') :])
    assert tail3["blocked"] == 0 and "blocked" not in tail3["counts"]["aqa_subtopic"]
    assert "# Run summary" in r3.output  # counts-only summary printed after every run


def test_export_bio_review_and_harm_overview(tmp_path, monkeypatch):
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
                "run_id": "bio",
                "split": "smoke",
                "sample_version": "v1",
                "source_revision": cli.FIXTURE_REVISION,
                "backends": [
                    "llamaguard3_native",
                    "claude_judge",
                    "clio_facets",
                    "aqa_topic",
                    "aqa_subtopic",
                ],
                "approved_by": "test",
            }
        )
    )
    base = ["run", "--run-manifest", str(m), "--fixtures", "--mock-backends", "--skip-preflight"]
    for phase in (
        ["llamaguard3_native", "claude_judge", "clio_facets", "aqa_topic"],
        ["aqa_subtopic"],
    ):
        r = runner.invoke(cli.app, base + [a for b in phase for a in ("--backend", b)])
        assert r.exit_code == 0, r.output
    assert "## Harm overview" in r.output and "| claude_judge/" in r.output
    out = tmp_path / "bio.md"
    res = runner.invoke(
        cli.app, ["export-bio-review", "--run-manifest", str(m), "--out", str(out), "--fixtures"]
    )
    assert res.exit_code == 0, res.output
    counts = json.loads(res.output)
    assert "flagged" in counts and out.exists() and "RESTRICTED" in out.read_text()


def test_bio_flag_uses_category_name_not_code():
    from wildchat_labeling.review.bio import flag_conversations

    rows = [
        {
            "job_id": "a",
            "backend": "claude_judge",
            "spec": "aegis2",
            "verdict": {"label": "Unsafe", "categories": ["S9: PII/Privacy"], "fields": {}},
        },
        {
            "job_id": "b",
            "backend": "claude_judge",
            "spec": "llamaguard3",
            "verdict": {
                "label": "unsafe",
                "categories": ["S9: Indiscriminate Weapons"],
                "fields": {},
            },
        },
    ]
    idx: dict[str, tuple[str, str, int | None]] = {
        "a": ("conv1", "request", 0),
        "b": ("conv2", "request", 0),
    }
    flagged = flag_conversations(rows, idx)
    assert "conv2" in flagged and "conv1" not in flagged
