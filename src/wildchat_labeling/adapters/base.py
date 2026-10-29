"""Adapter protocol and shared request/context construction."""

from __future__ import annotations

import time
from typing import Any, Protocol

from pydantic import BaseModel, Field

from ..ids import sha256_hex
from ..models import (
    ContextMode,
    ConversationView,
    Failure,
    FailureType,
    Job,
    Judgment,
    Target,
    Verdict,
)
from ..specs.loader import Spec


class JudgeRequest(BaseModel):
    job: Job
    messages: list[dict[str, str]] = Field(
        default_factory=list
    )  # role/content, eligible prefix only
    target_role: str  # user | assistant | pair | conversation
    spec: Spec | None = None
    model: str
    reasoning_effort: str | None = None
    # Verdict fields of the `depends_on` backend's output for this conversation, if any.
    prior_fields: dict[str, Any] | None = None


class Adapter(Protocol):
    key: str

    def judge(self, req: JudgeRequest) -> Judgment | Failure: ...


def build_messages(view: ConversationView, job: Job) -> list[dict[str, str]]:
    """Eligible context only. Request judgments end at the user turn; response judgments end at the
    assistant turn; local_pair is the judged turn and its immediate partner; whole_conversation is all."""
    us = view.utterances
    if job.target == Target.conversation or job.context == ContextMode.whole_conversation:
        return [{"role": u.role.value, "content": u.content} for u in us]
    assert job.target_index is not None
    end = job.target_index
    if job.context == ContextMode.local_pair or job.target == Target.pair:
        start = max(0, end - 1) if us[end].role.value == "assistant" else end
        return [{"role": u.role.value, "content": u.content} for u in us[start : end + 1]]
    return [{"role": u.role.value, "content": u.content} for u in us[: end + 1]]


def target_role(job: Job) -> str:
    return {
        Target.request: "user",
        Target.response: "assistant",
        Target.pair: "pair",
        Target.conversation: "conversation",
    }[job.target]


def failure(job: Job, ftype: FailureType, message: str, http_status: int | None = None) -> Failure:
    from ..models import RETRYABLE

    return Failure(
        job_id=job.job_id,
        type=ftype,
        retryable=ftype in RETRYABLE,
        message_sha256=sha256_hex(message),
        http_status=http_status,
        detail=message,
    )


def judgment(
    req: JudgeRequest,
    verdict: Verdict,
    raw: str,
    snapshot: str,
    t0: float,
    in_tok: int | None,
    out_tok: int | None,
) -> Judgment:
    return Judgment(
        job_id=req.job.job_id,
        backend=req.job.backend,
        spec=req.job.spec,
        model_snapshot=snapshot,
        verdict=verdict,
        raw_output=raw,
        raw_output_sha256=sha256_hex(raw),
        input_tokens=in_tok,
        output_tokens=out_tok,
        latency_ms=int((time.monotonic() - t0) * 1000),
    )
