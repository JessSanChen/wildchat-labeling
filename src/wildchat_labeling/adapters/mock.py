"""Deterministic mock backend for offline tests and dry runs. Injects typed failures on a schedule."""

from __future__ import annotations

import time

from ..ids import sha256_hex
from ..models import Failure, FailureType, Judgment, Verdict
from .base import JudgeRequest, failure, judgment


class MockAdapter:
    def __init__(self, key: str, failure_every: dict[FailureType, int] | None = None) -> None:
        self.key = key
        self.failure_every = failure_every or {}

    def judge(self, req: JudgeRequest) -> Judgment | Failure:
        t0 = time.monotonic()
        h = int(sha256_hex(req.job.job_id)[:8], 16)
        for ftype, every in sorted(self.failure_every.items(), key=lambda kv: kv[1]):
            if every > 0 and h % every == 0:
                return failure(req.job, ftype, f"mock {ftype}", http_status=None)
        labels = req.spec.labels if req.spec and req.spec.labels else ["safe", "unsafe"]
        label = labels[h % len(labels)]
        cats = []
        if req.spec and req.spec.categories and label.lower() not in {"safe"}:
            cats = [req.spec.categories[h % len(req.spec.categories)]]
        raw = f'{{"label": "{label}", "categories": {cats!r}, "rationale": "mock"}}'
        return judgment(
            req,
            Verdict(label=label, categories=cats),
            raw,
            f"mock:{req.model}",
            t0,
            len(req.messages) * 10,
            12,
        )
