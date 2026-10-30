"""Message Batches path for the Anthropic-backed adapters.

`BatchSubmitter` turns (JudgeRequest, adapter) pairs into batch requests keyed by job_id, chunks them
under the API limits, and submits one chunk per `client.messages.batches.create` call.
`BatchCollector` reads a finished batch back and routes every result through the adapter's
`parse_response`, so a batch result and a synchronous response are judged by the same code.

Failures are typed, never labels: an errored result is `invalid_request` (terminal) when the
provider rejected the request shape, `auth_error`/`rate_limit` when the body says so, and otherwise
a retryable `provider_error`; expired and canceled results are retryable `provider_error`s so the
job returns to `pending` and is resubmitted. Nothing here logs request or response text.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from ..models import Failure, FailureType, Judgment
from .base import JudgeRequest, failure
from .claude import map_invalid_request

log = logging.getLogger("wildchat_labeling.batch")  # counts and ids only; never text

MAX_REQUESTS_PER_BATCH = 100_000  # API limit
MAX_BATCH_BYTES = 200 * 1024 * 1024  # API limit is 256 MB; margin for the JSON envelope


class ClaudeBatchAdapter(Protocol):
    key: str

    def build_params(self, req: JudgeRequest) -> dict[str, Any] | Judgment | Failure: ...

    def parse_response(
        self, req: JudgeRequest, resp: Any, t0: float | None = None
    ) -> Judgment | Failure: ...


@dataclass(frozen=True)
class BatchRequest:
    job_id: str
    body: dict[str, Any]  # {"custom_id": job_id, "params": {...messages.create kwargs...}}
    size: int  # serialized bytes, for chunking


@dataclass
class Prepared:
    requests: list[BatchRequest] = field(default_factory=list)
    # Results that needed no API call (missing spec, taxonomy parent without level-2, ...).
    immediate: list[Judgment | Failure] = field(default_factory=list)


@dataclass(frozen=True)
class SubmittedBatch:
    batch_id: str
    job_ids: list[str]


class BatchSubmitter:
    """`client` is anthropic.Anthropic() in production and a fake exposing
    `.messages.batches.create(requests=[...])` in tests."""

    def __init__(
        self,
        client: Any,
        max_requests: int = MAX_REQUESTS_PER_BATCH,
        max_bytes: int = MAX_BATCH_BYTES,
    ) -> None:
        self.client = client
        self.max_requests = max_requests
        self.max_bytes = max_bytes

    @staticmethod
    def prepare(pairs: Iterable[tuple[JudgeRequest, ClaudeBatchAdapter]]) -> Prepared:
        out = Prepared()
        for req, adapter in pairs:
            params = adapter.build_params(req)
            if not isinstance(params, dict):
                out.immediate.append(params)
                continue
            body = {"custom_id": req.job.job_id, "params": params}
            size = len(json.dumps(body, ensure_ascii=False).encode("utf-8"))
            out.requests.append(BatchRequest(req.job.job_id, body, size))
        return out

    def chunk(self, requests: list[BatchRequest]) -> list[list[BatchRequest]]:
        """Greedy split by request count and by serialized size. A single request larger than the
        size limit goes in a chunk of its own (the provider then rejects it as invalid_request)."""
        chunks: list[list[BatchRequest]] = []
        cur: list[BatchRequest] = []
        cur_bytes = 0
        for r in requests:
            if cur and (len(cur) >= self.max_requests or cur_bytes + r.size > self.max_bytes):
                chunks.append(cur)
                cur, cur_bytes = [], 0
            cur.append(r)
            cur_bytes += r.size
        if cur:
            chunks.append(cur)
        return chunks

    def submit(self, chunk: list[BatchRequest]) -> SubmittedBatch:
        """One provider call. Raises the SDK's exception on failure so the caller can decide whether
        the submission is known-failed (status error) or ambiguous (connection error)."""
        batch = self.client.messages.batches.create(requests=[r.body for r in chunk])
        job_ids = [r.job_id for r in chunk]
        log.info("submitted batch %s with %d requests", batch.id, len(job_ids))
        return SubmittedBatch(batch_id=batch.id, job_ids=job_ids)

    def submit_all(self, requests: list[BatchRequest]) -> list[SubmittedBatch]:
        return [self.submit(c) for c in self.chunk(requests)]


@dataclass
class Collected:
    results: list[Judgment | Failure] = field(default_factory=list)
    n_unknown_ids: int = 0  # custom_ids the ledger does not know (never expected)
    by_result_type: dict[str, int] = field(default_factory=dict)


class BatchCollector:
    def __init__(self, client: Any) -> None:
        self.client = client

    def status(self, batch_id: str) -> str:
        """`in_progress` | `canceling` | `ended`."""
        return str(self.client.messages.batches.retrieve(batch_id).processing_status)

    def collect(
        self,
        batch_id: str,
        requests: Mapping[str, tuple[JudgeRequest, ClaudeBatchAdapter]],
    ) -> Collected:
        """Map every result of an ended batch to a Judgment or Failure, keyed by custom_id (results
        arrive in any order). Jobs in `requests` without a result get a retryable provider_error."""
        out = Collected()
        seen: set[str] = set()
        for item in self.client.messages.batches.results(batch_id):
            cid = str(item.custom_id)
            pair = requests.get(cid)
            if pair is None:
                out.n_unknown_ids += 1
                continue
            seen.add(cid)
            req, adapter = pair
            rtype = str(getattr(item.result, "type", "unknown"))
            out.by_result_type[rtype] = out.by_result_type.get(rtype, 0) + 1
            out.results.append(_route(req, adapter, item.result, rtype))
        for cid, (req, _) in requests.items():
            if cid not in seen:
                out.by_result_type["missing"] = out.by_result_type.get("missing", 0) + 1
                out.results.append(
                    failure(req.job, FailureType.provider_error, f"no result in batch {batch_id}")
                )
        log.info(
            "batch %s: %d results, %d unknown ids, by type %s",
            batch_id,
            len(out.results),
            out.n_unknown_ids,
            out.by_result_type,
        )
        return out


def _route(
    req: JudgeRequest, adapter: ClaudeBatchAdapter, result: Any, rtype: str
) -> Judgment | Failure:
    if rtype == "succeeded":
        return adapter.parse_response(req, result.message)
    if rtype == "errored":
        err = getattr(getattr(result, "error", None), "error", None)
        etype = str(getattr(err, "type", "") or "")
        msg = str(getattr(err, "message", "") or "")
        return map_batch_error(req, etype, msg)
    if rtype in ("expired", "canceled"):
        # The provider never processed the request; the job goes back to pending for resubmission.
        return failure(req.job, FailureType.provider_error, f"batch request {rtype}")
    return failure(req.job, FailureType.unknown, f"unknown batch result type {rtype!r}")


def map_batch_error(req: JudgeRequest, error_type: str, message: str) -> Failure:
    """Errored batch result -> typed failure, mirroring `map_anthropic_error` for the sync path."""
    if error_type == "invalid_request_error":
        return map_invalid_request(req, message)
    if error_type in ("authentication_error", "permission_error"):
        return failure(req.job, FailureType.auth_error, f"{error_type}: {message}")
    if error_type == "rate_limit_error":
        return failure(req.job, FailureType.rate_limit, f"{error_type}: {message}", 429)
    return failure(req.job, FailureType.provider_error, f"{error_type}: {message}")
