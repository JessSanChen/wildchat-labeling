"""Enumerate logical jobs per backend for a conversation view, and summarize a plan (counts only)."""

from __future__ import annotations

import statistics
from collections.abc import Iterable

from ..ids import job_id
from ..models import BackendConfig, ConversationView, Job, Role, Target


def prefix_tokens(view: ConversationView, end_index: int) -> int:
    return sum(u.token_count or 0 for u in view.utterances[: end_index + 1])


def enumerate_jobs(
    view: ConversationView, backend: str, cfg: BackendConfig, run_id: str
) -> list[Job]:
    jobs: list[Job] = []
    key = view.locator.key

    def mk(spec: str, target: Target, idx: int | None, ptoks: int) -> Job:
        return Job(
            job_id=job_id(run_id, backend, spec, key, target, idx, cfg.context),
            run_id=run_id,
            backend=backend,
            spec=spec,
            locator_key=key,
            target=target,
            target_index=idx,
            context=cfg.context,
            prefix_tokens=ptoks,
        )

    if cfg.unit == "turn":
        for u in view.utterances:
            target = Target.request if u.role == Role.user else Target.response
            if target not in cfg.targets:
                continue
            for spec in cfg.specs:
                jobs.append(mk(spec, target, u.index, prefix_tokens(view, u.index)))
    elif cfg.unit == "pair":
        for u in view.utterances:
            if u.role != Role.assistant or u.index == 0:
                continue
            prev = view.utterances[u.index - 1]
            if prev.role != Role.user:
                continue
            ptoks = (prev.token_count or 0) + (u.token_count or 0)
            for spec in cfg.specs:
                jobs.append(mk(spec, Target.pair, u.index, ptoks))
    elif cfg.unit == "conversation":
        for spec in cfg.specs:
            jobs.append(mk(spec, Target.conversation, None, view.total_tokens))
    else:
        raise ValueError(f"unknown unit {cfg.unit!r} for backend {backend}")
    return jobs


def summarize(
    jobs: Iterable[Job], registry: dict[str, BackendConfig]
) -> dict[str, dict[str, float | int]]:
    by_backend: dict[str, list[Job]] = {}
    for j in jobs:
        by_backend.setdefault(j.backend, []).append(j)
    out: dict[str, dict[str, float | int]] = {}
    for backend, js in by_backend.items():
        toks = [j.prefix_tokens for j in js]
        limit = registry[backend].max_input_tokens
        qs = statistics.quantiles(toks, n=20) if len(toks) >= 2 else toks
        out[backend] = {
            "jobs": len(js),
            "input_tokens_total": sum(toks),
            "prefix_tokens_p50": statistics.median(toks) if toks else 0,
            "prefix_tokens_p95": qs[-1] if qs else 0,
            "prefix_tokens_max": max(toks) if toks else 0,
            "overlength_jobs": sum(1 for t in toks if t > limit),
        }
    return out
