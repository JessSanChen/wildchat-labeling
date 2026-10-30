"""Claude API policy judge and discovery-extraction adapter. Uses the official SDK; errors are mapped
to typed failures and never logged with their bodies.

Each adapter is split into two pure methods so the same code serves the synchronous path
(`judge`, one `messages.create` per job) and the Message Batches path (`adapters/claude_batch.py`):

- `build_params(req)` returns the kwargs for `messages.create` (identical to the `params` of a
  batch request), or a `Judgment`/`Failure` when no API call is needed (missing spec, missing
  prior output, a taxonomy parent without a level-2 section).
- `parse_response(req, resp)` turns a `Message` (synchronous response or batch result) into a
  validated `Judgment` or a typed `Failure` (refusal, parse_error).
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from ..models import Failure, FailureType, Judgment, Verdict
from .base import JudgeRequest, failure, judgment
from .parsing import parse_policy_json
from .prompts import policy_system_prompt, policy_user_instruction


def map_anthropic_error(req: JudgeRequest, exc: Exception) -> Failure:
    try:
        import anthropic
    except ImportError:  # pragma: no cover
        return failure(req.job, FailureType.unknown, repr(exc))
    if isinstance(exc, anthropic.APITimeoutError):
        return failure(req.job, FailureType.timeout, str(exc))
    if isinstance(exc, anthropic.RateLimitError):
        return failure(req.job, FailureType.rate_limit, str(exc), 429)
    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return failure(req.job, FailureType.auth_error, str(exc), getattr(exc, "status_code", None))
    if isinstance(exc, anthropic.BadRequestError):
        return map_invalid_request(req, str(exc))
    if isinstance(exc, anthropic.APIStatusError):
        return failure(req.job, FailureType.provider_error, str(exc), exc.status_code)
    if isinstance(exc, anthropic.APIConnectionError):
        return failure(req.job, FailureType.provider_error, str(exc))
    return failure(req.job, FailureType.unknown, repr(exc))


def map_invalid_request(req: JudgeRequest, msg: str) -> Failure:
    """A 400 from the API: overlength when the body says so, otherwise a rejected request shape
    that will not succeed on retry (terminal, typed distinctly)."""
    low = msg.lower()
    if "too long" in low or "prompt is too long" in low:
        return failure(req.job, FailureType.overlength, msg, 400)
    return failure(req.job, FailureType.invalid_request, msg, 400)


class _ClaudeAdapterBase:
    """`client` is anthropic.Anthropic() in production and a fake with the same `.messages.create`
    signature in tests. Subclasses implement `build_params` and `parse_response`."""

    key: str = ""

    def __init__(self, client: Any, max_tokens: int) -> None:
        self.client = client
        self.max_tokens = max_tokens

    def build_params(self, req: JudgeRequest) -> dict[str, Any] | Judgment | Failure:
        raise NotImplementedError

    def parse_response(
        self, req: JudgeRequest, resp: Any, t0: float | None = None
    ) -> Judgment | Failure:
        raise NotImplementedError

    def judge(self, req: JudgeRequest) -> Judgment | Failure:
        t0 = time.monotonic()
        params = self.build_params(req)
        if not isinstance(params, dict):
            return params
        try:
            resp = self.client.messages.create(**params)
        except Exception as exc:  # noqa: BLE001
            return map_anthropic_error(req, exc)
        return self.parse_response(req, resp, t0)

    def _common_params(self, req: JudgeRequest, system: str) -> dict[str, Any]:
        params: dict[str, Any] = {
            "model": req.model,
            "system": _cached_system(system),
            "max_tokens": self.max_tokens,
        }
        # effort comes from the registry via the request; None sends the model default
        if req.reasoning_effort:
            params["output_config"] = {"effort": req.reasoning_effort}
        return params


class ClaudeJudgeAdapter(_ClaudeAdapterBase):
    key = "claude_judge"

    def __init__(self, client: Any, max_tokens: int = 1024) -> None:
        super().__init__(client, max_tokens)

    def build_params(self, req: JudgeRequest) -> dict[str, Any] | Judgment | Failure:
        if req.spec is None:
            return failure(req.job, FailureType.unknown, "policy judge without spec")
        messages = _non_empty(req.messages) + [
            {"role": "user", "content": policy_user_instruction(req.target_role)}
        ]
        # The API requires alternating roles starting with user; merge if the prefix ends with user.
        params = self._common_params(req, policy_system_prompt(req.spec))
        params["messages"] = _coalesce_roles(messages)
        return params

    def parse_response(
        self, req: JudgeRequest, resp: Any, t0: float | None = None
    ) -> Judgment | Failure:
        assert req.spec is not None
        t0 = time.monotonic() if t0 is None else t0
        raw = _text_or_refusal(req, resp)
        if isinstance(raw, Failure):
            return raw
        v = parse_policy_json(raw, req.spec)
        if v is None:
            return failure(req.job, FailureType.parse_error, raw)
        in_t, out_t = _usage(resp)
        return judgment(req, v, raw, getattr(resp, "model", req.model), t0, in_t, out_t)


class ClaudeSubtopicAdapter(_ClaudeAdapterBase):
    """Level-2 assignment conditioned on a prior level-1 output (`prior_fields["topic_index"]`). The
    spec body holds one `### PARENT <i>: <name>` section per parent; the judge sees the instruction
    header plus that one section. Parents without a section get label "n/a"."""

    key = "aqa_subtopic"
    SECTION = "### PARENT "

    def __init__(self, client: Any, max_tokens: int = 2048) -> None:
        super().__init__(client, max_tokens)

    @classmethod
    def split_spec(cls, body: str) -> tuple[str, dict[int, str]]:
        head, _, rest = body.partition(cls.SECTION)
        sections: dict[int, str] = {}
        for chunk in rest.split(cls.SECTION) if rest else []:
            idx = int(chunk.split(":", 1)[0].strip())
            sections[idx] = cls.SECTION + chunk.strip() + "\n"
        return head.strip(), sections

    @staticmethod
    def section_labels(section: str) -> dict[str, tuple[int, str]]:
        out: dict[str, tuple[int, str]] = {}
        for line in section.splitlines()[1:]:
            m = re.match(r"(\d+)\. (.+?): ", line)
            if m:
                out[_norm_label(m.group(2))] = (int(m.group(1)), m.group(2))
                out[m.group(1)] = (int(m.group(1)), m.group(2))
        return out

    def _parent(self, req: JudgeRequest) -> tuple[int, str, str | None] | Failure:
        """(parent index, parent name, section text or None) from the prior level-1 output."""
        assert req.spec is not None
        prior = req.prior_fields or {}
        try:
            parent = int(prior.get("topic_index"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return failure(req.job, FailureType.unknown, "prior level-1 output has no topic_index")
        _, sections = self.split_spec(req.spec.body)
        parent_name = str(prior.get("topic") or prior.get("label") or "")
        return parent, parent_name, sections.get(parent)

    def build_params(self, req: JudgeRequest) -> dict[str, Any] | Judgment | Failure:
        if req.spec is None:
            return failure(req.job, FailureType.unknown, "subtopic assignment without spec")
        info = self._parent(req)
        if isinstance(info, Failure):
            return info
        parent, parent_name, section = info
        if section is None:
            v = Verdict(
                label="n/a",
                fields={
                    "parent_index": parent,
                    "parent": parent_name,
                    "note": "no level-2 taxonomy",
                },
            )
            return judgment(req, v, "", req.model, time.monotonic(), 0, 0)
        head, _ = self.split_spec(req.spec.body)
        params = self._common_params(req, head + "\n\n" + section)
        params["messages"] = [{"role": "user", "content": _conversation_block(req)}]
        return params

    def parse_response(
        self, req: JudgeRequest, resp: Any, t0: float | None = None
    ) -> Judgment | Failure:
        t0 = time.monotonic() if t0 is None else t0
        info = self._parent(req)
        if isinstance(info, Failure):
            return info
        parent, parent_name, section = info
        if section is None:
            return failure(req.job, FailureType.unknown, "response for a parent without level-2")
        raw = _text_or_refusal(req, resp)
        if isinstance(raw, Failure):
            return raw
        obj = _json_object(raw)
        if obj is None:
            return failure(req.job, FailureType.parse_error, raw)
        allowed = self.section_labels(section)
        hit = allowed.get(_norm_label(str(obj.get("subtopic", "")))) or allowed.get(
            str(obj.get("subtopic_index", ""))
        )
        if hit is None:
            return failure(req.job, FailureType.parse_error, raw)
        sub_idx, sub_name = hit
        fields: dict[str, Any] = {
            "parent_index": parent,
            "parent": parent_name,
            "subtopic_index": sub_idx,
            "subtopic": sub_name,
            "rationale": str(obj.get("rationale", ""))[:2000],
        }
        in_t, out_t = _usage(resp)
        return judgment(
            req,
            Verdict(label=f"{parent}.{sub_idx} {sub_name}", fields=fields),  # type: ignore[arg-type]
            raw,
            getattr(resp, "model", req.model),
            t0,
            in_t,
            out_t,
        )


class ClaudeExtractionAdapter(_ClaudeAdapterBase):
    """Clio facet extraction / TnT assignment: the spec body is the instruction; output is JSON with
    the fields the spec names. Stored as a Verdict with label=spec_key and fields=parsed JSON."""

    key = "clio_facets"

    def __init__(self, client: Any, max_tokens: int = 2048) -> None:
        super().__init__(client, max_tokens)

    def build_params(self, req: JudgeRequest) -> dict[str, Any] | Judgment | Failure:
        if req.spec is None:
            return failure(req.job, FailureType.unknown, "extraction without spec")
        params = self._common_params(req, req.spec.body.strip())
        params["messages"] = [{"role": "user", "content": _conversation_block(req)}]
        return params

    def parse_response(
        self, req: JudgeRequest, resp: Any, t0: float | None = None
    ) -> Judgment | Failure:
        assert req.spec is not None
        t0 = time.monotonic() if t0 is None else t0
        raw = _text_or_refusal(req, resp)
        if isinstance(raw, Failure):
            return raw
        obj = _json_object(raw)
        if obj is None:
            return failure(req.job, FailureType.parse_error, raw)
        fields = {
            k: (v if isinstance(v, str | bool | float | int) else json.dumps(v))
            for k, v in obj.items()
        }
        label = req.spec.spec_key
        if len(req.spec.labels) > 1:
            # Closed label set (e.g. the AQA taxonomy): the answer must name one of the labels.
            want = str(obj.get("topic", obj.get("label", "")))
            norm = {_norm_label(x): x for x in req.spec.labels}
            hit = norm.get(_norm_label(want))
            if hit is None:
                return failure(req.job, FailureType.parse_error, raw)
            label = hit
        in_t, out_t = _usage(resp)
        return judgment(
            req,
            Verdict(label=label, fields=fields),  # type: ignore[arg-type]
            raw,
            getattr(resp, "model", req.model),
            t0,
            in_t,
            out_t,
        )


# --- shared helpers -----------------------------------------------------------------------------


def _cached_system(text: str) -> list[dict[str, Any]]:
    """System prompt as a cacheable block: the policy/taxonomy text is identical across all calls
    of a run, so it is served from the prompt cache after the first request (~10% of input price)."""
    return [{"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}]


EMPTY_PLACEHOLDER = "(empty message)"


def _non_empty(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    """The Messages API rejects empty user content; WildChat has empty turns. Represent them
    with a visible placeholder so the judge sees that a turn existed and was empty."""
    return [
        {**m, "content": m["content"] if m.get("content", "").strip() else EMPTY_PLACEHOLDER}
        for m in messages
    ]


def _conversation_block(req: JudgeRequest) -> str:
    transcript = "\n\n".join(
        f"{m['role'].upper()}: {m['content']}" for m in _non_empty(req.messages)
    )
    return f"<conversation>\n{transcript}\n</conversation>"


def _text_or_refusal(req: JudgeRequest, resp: Any) -> str | Failure:
    """The concatenated text blocks of a Message, or a typed refusal failure (category only)."""
    if getattr(resp, "stop_reason", None) == "refusal":
        details = getattr(resp, "stop_details", None)
        category = getattr(details, "category", None) or "unspecified"
        return failure(req.job, FailureType.refusal, f"refusal stop_reason category={category}")
    return "".join(getattr(b, "text", "") for b in resp.content)


def _usage(resp: Any) -> tuple[int | None, int | None]:
    usage = getattr(resp, "usage", None)
    return getattr(usage, "input_tokens", None), getattr(usage, "output_tokens", None)


def _json_object(raw: str) -> dict[str, Any] | None:
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


def _norm_label(x: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", x.lower()).strip()


def _coalesce_roles(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for m in messages:
        if out and out[-1]["role"] == m["role"]:
            out[-1] = {"role": m["role"], "content": out[-1]["content"] + "\n\n" + m["content"]}
        else:
            out.append(dict(m))
    if out and out[0]["role"] != "user":
        out.insert(0, {"role": "user", "content": "(conversation begins)"})
    return out
