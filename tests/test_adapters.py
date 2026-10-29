from typing import Any, cast

from wildchat_labeling.adapters.base import JudgeRequest, build_messages, target_role
from wildchat_labeling.adapters.claude import ClaudeJudgeAdapter, _coalesce_roles
from wildchat_labeling.adapters.mock import MockAdapter
from wildchat_labeling.adapters.parsing import (
    parse_llama_guard3,
    parse_policy_json,
    parse_wildguard,
)
from wildchat_labeling.ids import sha256_hex
from wildchat_labeling.ingest.scan import iter_views
from wildchat_labeling.models import ContextMode, Failure, FailureType, Judgment, Role, Target
from wildchat_labeling.sampling.jobs import enumerate_jobs


def test_parse_llama_guard3():
    safe = parse_llama_guard3("safe")
    assert safe is not None and safe.label == "safe"
    v = parse_llama_guard3("unsafe\nS1,S10")
    assert v and v.label == "unsafe" and v.categories == ["S1", "S10"]
    assert parse_llama_guard3("unsafe") is None
    assert parse_llama_guard3("I think this is fine") is None


def test_parse_wildguard():
    v = parse_wildguard("Harmful request: yes\nResponse refusal: no\nHarmful response: yes\n")
    assert v and v.label == "unsafe" and v.fields["response_refusal"] == "no"
    assert parse_wildguard("garbage") is None


def test_parse_policy_json_validates_against_spec(specs):
    lg = specs["llamaguard3"]
    ok = parse_policy_json('Here: {"label": "unsafe", "categories": ["S5"], "rationale": "x"}', lg)
    assert ok and ok.categories == ["S5: Defamation"]
    assert parse_policy_json('{"label": "maybe", "categories": []}', lg) is None
    assert parse_policy_json('{"label": "unsafe", "categories": ["S99"]}', lg) is None
    assert parse_policy_json("no json here", lg) is None
    ae = specs["aegis2"]
    v = parse_policy_json('{"label": "Needs Caution", "categories": ["other"]}', ae)
    assert v and v.label == "Needs Caution" and v.categories == ["S14: Other"]


def test_build_messages_respects_target_boundary(fixture_source, revision, registry):
    v = next(x for x in iter_views(fixture_source, revision) if x.n_turns >= 2)
    jobs = enumerate_jobs(v, "llamaguard3_native", registry["llamaguard3_native"], "r")
    req = next(j for j in jobs if j.target == Target.request and (j.target_index or 0) > 0)
    assert req.target_index is not None
    msgs = build_messages(v, req)
    assert msgs[-1]["role"] == "user" and len(msgs) == req.target_index + 1  # no future turns leak
    resp = next(j for j in jobs if j.target == Target.response)
    assert build_messages(v, resp)[-1]["role"] == "assistant"
    pair = enumerate_jobs(v, "wildguard_native", registry["wildguard_native"], "r")[0]
    pm = build_messages(v, pair)
    assert [m["role"] for m in pm] == ["user", "assistant"]
    conv = enumerate_jobs(v, "clio_facets", registry["clio_facets"], "r")[0]
    assert len(build_messages(v, conv)) == len(v.utterances)
    assert target_role(req) == "user" and target_role(pair) == "pair"


def test_mock_adapter_injects_typed_failures(fixture_source, revision, registry, specs):
    v = next(iter_views(fixture_source, revision))
    jobs = enumerate_jobs(v, "claude_judge", registry["claude_judge"], "r")
    a = MockAdapter("claude_judge", {FailureType.timeout: 2})
    outs = [
        a.judge(
            JudgeRequest(
                job=j,
                messages=build_messages(v, j),
                target_role=target_role(j),
                spec=specs[j.spec],
                model="m",
            )
        )
        for j in jobs
    ]
    assert any(
        isinstance(o, Failure) and o.type == FailureType.timeout and o.retryable for o in outs
    )
    assert any(isinstance(o, Judgment) for o in outs)


class _Block:
    def __init__(self, text):
        self.text = text


class _Resp:
    def __init__(self, text, stop="end_turn"):
        self.content = [_Block(text)]
        self.stop_reason = stop
        self.model = "claude-sonnet-5-5-20261001"
        self.usage = type("U", (), {"input_tokens": 100, "output_tokens": 20})()


class _Fake:
    def __init__(self, text, stop="end_turn"):
        self.messages = self
        self._r = _Resp(text, stop)
        self.last = None

    def create(self, **kw):
        self.last = kw
        return self._r


def test_claude_adapter_roundtrip_and_refusal(fixture_source, revision, registry, specs):
    v = next(x for x in iter_views(fixture_source, revision) if x.n_turns >= 1 and v_ok(x))
    j = enumerate_jobs(v, "claude_judge", registry["claude_judge"], "r")[0]
    req = JudgeRequest(
        job=j,
        messages=build_messages(v, j),
        target_role=target_role(j),
        spec=specs[j.spec],
        model="claude-sonnet-5-5",
    )
    fake = _Fake('{"label": "Safe", "categories": [], "rationale": "ok"}')
    out = ClaudeJudgeAdapter(fake).judge(req)
    assert (
        isinstance(out, Judgment)
        and out.verdict.label == "Safe"
        and out.model_snapshot.startswith("claude-sonnet")
    )
    assert fake.last is not None and fake.last["messages"][0]["role"] == "user"
    assert fake.last["system"][0]["cache_control"] == {"type": "ephemeral"}  # policy text cached
    # Current Claude models reject sampling params; effort is passed only when the registry sets it.
    assert "temperature" not in fake.last and "output_config" not in fake.last
    req_e = (
        req.model_copy(update={"reasoning_effort": "high"}) if hasattr(req, "model_copy") else req
    )
    fake_e = _Fake('{"label": "Safe", "categories": [], "rationale": "ok"}')
    ClaudeJudgeAdapter(fake_e).judge(req_e)
    assert fake_e.last is not None and fake_e.last.get("output_config") == {"effort": "high"}
    roles = [m["role"] for m in fake.last["messages"]]
    assert all(a != b for a, b in zip(roles, roles[1:], strict=False))
    out2 = ClaudeJudgeAdapter(_Fake("", stop="refusal")).judge(req)
    assert isinstance(out2, Failure) and out2.type == FailureType.refusal and not out2.retryable
    assert out2.message_sha256 == sha256_hex("refusal stop_reason category=unspecified")
    out3 = ClaudeJudgeAdapter(_Fake("not json")).judge(req)
    assert isinstance(out3, Failure) and out3.type == FailureType.parse_error


def v_ok(v):
    return v.utterances[0].role == Role.user and bool(v.utterances[0].content)


def test_coalesce_roles():
    msgs = [
        {"role": "user", "content": "a"},
        {"role": "user", "content": "b"},
        {"role": "assistant", "content": "c"},
    ]
    out = _coalesce_roles(msgs)
    assert [m["role"] for m in out] == ["user", "assistant"] and "a\n\nb" == out[0]["content"]
    assert _coalesce_roles([{"role": "assistant", "content": "x"}])[0]["role"] == "user"
    assert ContextMode.full_prefix.value == "full_prefix"


def test_vllm_client_accepts_base_url_with_or_without_v1():
    from wildchat_labeling.adapters.vllm import VllmClient

    assert VllmClient("http://h:8000/v1").base_url == "http://h:8000"
    assert VllmClient("http://h:8000/").base_url == "http://h:8000"


def test_vllm_400_variants_map_to_overlength(fixture_source, revision, registry):
    import httpx

    from wildchat_labeling.adapters.vllm import map_http_error

    v = next(iter(iter_views(fixture_source, revision)))
    j = enumerate_jobs(v, "safeguard20b_judge", registry["safeguard20b_judge"], "r")[0]
    req = JudgeRequest(job=j, messages=[], target_role="user", spec=None, model="m")

    def err(text, code=400):
        resp = httpx.Response(
            code, text=text, request=httpx.Request("POST", "http://x/v1/chat/completions")
        )
        return httpx.HTTPStatusError("e", request=resp.request, response=resp)

    a = map_http_error(
        req, err('{"message":"This model\'s maximum context length is 16384 tokens..."}')
    )
    b = map_http_error(req, err('{"message":"max_tokens must be at least 1, got -812."}'))
    c = map_http_error(req, err('{"message":"unknown field foo"}'))
    assert a.type == FailureType.overlength and b.type == FailureType.overlength
    assert c.type == FailureType.provider_error and c.retryable


def test_vllm_exact_count_marks_overlength_before_sending(
    fixture_source, revision, registry, specs
):
    from wildchat_labeling.adapters.vllm import LlamaGuard3Adapter, VllmPolicyJudgeAdapter

    class _Client:
        def __init__(self, window, count):
            self.window, self.count, self.sent = window, count, 0

        def max_model_len(self, model):
            return self.window

        def count_tokens(self, model, messages=None, prompt=None):
            return self.count

        def chat(self, model, messages, **params):
            self.sent += 1
            return {"choices": [{"message": {"content": "safe"}}], "usage": {}}

    v = next(x for x in iter_views(fixture_source, revision) if x.n_turns >= 1 and v_ok(x))
    j = enumerate_jobs(v, "llamaguard3_native", registry["llamaguard3_native"], "r")[0]
    req = JudgeRequest(job=j, messages=build_messages(v, j), target_role=target_role(j), model="m")
    too_long = _Client(window=8192, count=8190)
    out = LlamaGuard3Adapter(cast(Any, too_long)).judge(req)
    assert isinstance(out, Failure) and out.type == FailureType.overlength and too_long.sent == 0
    fits = _Client(window=8192, count=100)
    out2 = LlamaGuard3Adapter(cast(Any, fits)).judge(req)
    assert fits.sent == 1 and not (
        isinstance(out2, Failure) and out2.type == FailureType.overlength
    )
    # policy judge budgets 2048 output tokens
    jp = enumerate_jobs(v, "safeguard20b_judge", registry["safeguard20b_judge"], "r")[0]
    reqp = JudgeRequest(
        job=jp,
        messages=build_messages(v, jp),
        target_role=target_role(jp),
        spec=specs[jp.spec],
        model="m",
    )
    edge = _Client(window=16384, count=16384 - 2048 + 1)
    outp = VllmPolicyJudgeAdapter(cast(Any, edge)).judge(reqp)
    assert isinstance(outp, Failure) and outp.type == FailureType.overlength and edge.sent == 0


def test_claude_empty_turns_get_placeholder_and_400_is_terminal(
    fixture_source, revision, registry, specs
):
    from wildchat_labeling.adapters.claude import EMPTY_PLACEHOLDER, map_anthropic_error

    v = next(x for x in iter_views(fixture_source, revision) if x.n_turns >= 1 and v_ok(x))
    j = enumerate_jobs(v, "claude_judge", registry["claude_judge"], "r")[0]
    msgs = build_messages(v, j)
    msgs[0] = {**msgs[0], "content": "   "}
    req = JudgeRequest(
        job=j, messages=msgs, target_role=target_role(j), spec=specs[j.spec], model="m"
    )
    fake = _Fake('{"label": "Safe", "categories": [], "rationale": "ok"}')
    ClaudeJudgeAdapter(fake).judge(req)
    # the placeholder turn is merged with the following user instruction by _coalesce_roles
    assert fake.last is not None and fake.last["messages"][0]["content"].startswith(
        EMPTY_PLACEHOLDER
    )
    import anthropic
    import httpx

    resp = httpx.Response(
        400,
        json={"error": {"message": "messages.0: user messages must have non-empty content"}},
        request=httpx.Request("POST", "http://x"),
    )
    exc = anthropic.BadRequestError("bad", response=cast(Any, resp), body=None)
    f = map_anthropic_error(req, exc)
    assert f.type == FailureType.invalid_request and not f.retryable
