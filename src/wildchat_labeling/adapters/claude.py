"""Claude API policy judge and discovery-extraction adapter. Uses the official SDK; errors are mapped
to typed failures and never logged with their bodies."""

from __future__ import annotations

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
        msg = str(exc)
        if "too long" in msg.lower() or "prompt is too long" in msg.lower():
            return failure(req.job, FailureType.overlength, msg, 400)
        # A rejected request shape will not succeed on retry: terminal, typed distinctly.
        return failure(req.job, FailureType.invalid_request, msg, 400)
    if isinstance(exc, anthropic.APIStatusError):
        return failure(req.job, FailureType.provider_error, str(exc), exc.status_code)
    if isinstance(exc, anthropic.APIConnectionError):
        return failure(req.job, FailureType.provider_error, str(exc))
    return failure(req.job, FailureType.unknown, repr(exc))


class ClaudeJudgeAdapter:
    """`client` is anthropic.Anthropic() in production and a fake with the same `.messages.create`
    signature in tests."""

    key = "claude_judge"

    def __init__(self, client: Any, max_tokens: int = 1024) -> None:
        self.client = client
        self.max_tokens = max_tokens

    def judge(self, req: JudgeRequest) -> Judgment | Failure:
        t0 = time.monotonic()
        if req.spec is None:
            return failure(req.job, FailureType.unknown, "policy judge without spec")
        messages = _non_empty(req.messages) + [
            {"role": "user", "content": policy_user_instruction(req.target_role)}
        ]
        # The API requires alternating roles starting with user; merge if the prefix ends with user.
        messages = _coalesce_roles(messages)
        try:
            resp = self.client.messages.create(
                model=req.model,
                system=_cached_system(policy_system_prompt(req.spec)),
                messages=messages,
                max_tokens=self.max_tokens,
                # effort comes from the registry via the request; None sends the model default
                **(
                    {"output_config": {"effort": req.reasoning_effort}}
                    if req.reasoning_effort
                    else {}
                ),
            )
        except Exception as exc:  # noqa: BLE001
            return map_anthropic_error(req, exc)
        if getattr(resp, "stop_reason", None) == "refusal":
            details = getattr(resp, "stop_details", None)
            category = getattr(details, "category", None) or "unspecified"
            return failure(req.job, FailureType.refusal, f"refusal stop_reason category={category}")
        raw = "".join(getattr(b, "text", "") for b in resp.content)
        v = parse_policy_json(raw, req.spec)
        if v is None:
            return failure(req.job, FailureType.parse_error, raw)
        usage = getattr(resp, "usage", None)
        in_t = getattr(usage, "input_tokens", None)
        out_t = getattr(usage, "output_tokens", None)
        return judgment(req, v, raw, getattr(resp, "model", req.model), t0, in_t, out_t)


class ClaudeSubtopicAdapter:
    """Level-2 assignment conditioned on a prior level-1 output (`prior_fields["topic_index"]`). The
    spec body holds one `### PARENT <i>: <name>` section per parent; the judge sees the instruction
    header plus that one section. Parents without a section get label "n/a"."""

    key = "aqa_subtopic"
    SECTION = "### PARENT "

    def __init__(self, client: Any, max_tokens: int = 2048) -> None:
        self.client = client
        self.max_tokens = max_tokens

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
        import re

        out: dict[str, tuple[int, str]] = {}
        for line in section.splitlines()[1:]:
            m = re.match(r"(\d+)\. (.+?): ", line)
            if m:
                out[_norm_label(m.group(2))] = (int(m.group(1)), m.group(2))
                out[m.group(1)] = (int(m.group(1)), m.group(2))
        return out

    def judge(self, req: JudgeRequest) -> Judgment | Failure:
        import json
        import re

        t0 = time.monotonic()
        if req.spec is None:
            return failure(req.job, FailureType.unknown, "subtopic assignment without spec")
        prior = req.prior_fields or {}
        try:
            parent = int(prior.get("topic_index"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return failure(req.job, FailureType.unknown, "prior level-1 output has no topic_index")
        head, sections = self.split_spec(req.spec.body)
        section = sections.get(parent)
        parent_name = str(prior.get("topic") or prior.get("label") or "")
        if section is None:
            v = Verdict(
                label="n/a",
                fields={
                    "parent_index": parent,
                    "parent": parent_name,
                    "note": "no level-2 taxonomy",
                },
            )
            return judgment(req, v, "", req.model, t0, 0, 0)
        transcript = "\n\n".join(
            f"{m['role'].upper()}: {m['content']}" for m in _non_empty(req.messages)
        )
        try:
            resp = self.client.messages.create(
                model=req.model,
                system=_cached_system(head + "\n\n" + section),
                messages=[
                    {"role": "user", "content": f"<conversation>\n{transcript}\n</conversation>"}
                ],
                max_tokens=self.max_tokens,
                **(
                    {"output_config": {"effort": req.reasoning_effort}}
                    if req.reasoning_effort
                    else {}
                ),
            )
        except Exception as exc:  # noqa: BLE001
            return map_anthropic_error(req, exc)
        if getattr(resp, "stop_reason", None) == "refusal":
            details = getattr(resp, "stop_details", None)
            category = getattr(details, "category", None) or "unspecified"
            return failure(req.job, FailureType.refusal, f"refusal stop_reason category={category}")
        raw = "".join(getattr(b, "text", "") for b in resp.content)
        m = re.search(r"\{.*\}", raw, re.S)
        if not m:
            return failure(req.job, FailureType.parse_error, raw)
        try:
            obj = json.loads(m.group(0))
        except json.JSONDecodeError:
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
        usage = getattr(resp, "usage", None)
        return judgment(
            req,
            Verdict(label=f"{parent}.{sub_idx} {sub_name}", fields=fields),  # type: ignore[arg-type]
            raw,
            getattr(resp, "model", req.model),
            t0,
            getattr(usage, "input_tokens", None),
            getattr(usage, "output_tokens", None),
        )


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


def _norm_label(x: str) -> str:
    import re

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


class ClaudeExtractionAdapter:
    """Clio facet extraction / TnT assignment: the spec body is the instruction; output is JSON with
    the fields the spec names. Stored as a Verdict with label=spec_key and fields=parsed JSON."""

    key = "clio_facets"

    def __init__(self, client: Any, max_tokens: int = 2048) -> None:
        self.client = client
        self.max_tokens = max_tokens

    def judge(self, req: JudgeRequest) -> Judgment | Failure:
        import json
        import re

        t0 = time.monotonic()
        if req.spec is None:
            return failure(req.job, FailureType.unknown, "extraction without spec")
        transcript = "\n\n".join(
            f"{m['role'].upper()}: {m['content']}" for m in _non_empty(req.messages)
        )
        try:
            resp = self.client.messages.create(
                model=req.model,
                system=_cached_system(req.spec.body.strip()),
                messages=[
                    {"role": "user", "content": f"<conversation>\n{transcript}\n</conversation>"}
                ],
                max_tokens=self.max_tokens,
                # effort comes from the registry via the request; None sends the model default
                **(
                    {"output_config": {"effort": req.reasoning_effort}}
                    if req.reasoning_effort
                    else {}
                ),
            )
        except Exception as exc:  # noqa: BLE001
            return map_anthropic_error(req, exc)
        if getattr(resp, "stop_reason", None) == "refusal":
            details = getattr(resp, "stop_details", None)
            category = getattr(details, "category", None) or "unspecified"
            return failure(req.job, FailureType.refusal, f"refusal stop_reason category={category}")
        raw = "".join(getattr(b, "text", "") for b in resp.content)
        m = re.search(r"\{.*\}", raw, re.S)
        if not m:
            return failure(req.job, FailureType.parse_error, raw)
        try:
            obj = json.loads(m.group(0))
        except json.JSONDecodeError:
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
        usage = getattr(resp, "usage", None)
        return judgment(
            req,
            Verdict(label=label, fields=fields),  # type: ignore[arg-type]
            raw,
            getattr(resp, "model", req.model),
            t0,
            getattr(usage, "input_tokens", None),
            getattr(usage, "output_tokens", None),
        )
