"""The run loop: claim, judge, commit, checkpoint. Bounded retries, caps, and a per-backend circuit
breaker. Stops cleanly on SIGTERM/SIGINT; `resume` is the same entry point on the same ledger."""

from __future__ import annotations

import logging
import signal
import time
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from .adapters.base import Adapter, JudgeRequest, build_messages, failure, target_role
from .models import BackendConfig, ConversationView, Failure, FailureType, Judgment, RunManifest
from .specs.loader import Spec
from .storage.s3 import S3Sync

log = logging.getLogger("wildchat_labeling.run")  # counts and ids only; never text


class Runner:
    def __init__(
        self,
        ledger,  # noqa: ANN001  (Ledger; avoid import cycle in type hints)
        manifest: RunManifest,
        registry: dict[str, BackendConfig],
        adapters: Mapping[str, Adapter],
        views: dict[str, ConversationView],
        specs: dict[str, Spec],
        run_dir: Path,
        sync: S3Sync | None = None,
    ) -> None:
        self.ledger = ledger
        self.manifest = manifest
        self.registry = registry
        self.adapters = adapters
        self.views = views
        self.specs = specs
        self.run_dir = run_dir
        self.sync = sync
        self.upload_failures = 0
        self.blocked = 0
        self.stop = False
        self.halted: dict[str, str] = {}
        self._in_total = 0
        self._out_total = 0

    def _install_signals(self) -> None:
        def _h(signum, frame):  # noqa: ANN001, ARG001
            log.warning("signal %s: finishing in-flight jobs then stopping", signum)
            self.stop = True

        for s in (signal.SIGTERM, signal.SIGINT):
            try:
                signal.signal(s, _h)
            except ValueError:
                pass  # not main thread (tests)

    def _request(self, job, backend_cfg: BackendConfig) -> JudgeRequest:  # noqa: ANN001
        view = self.views[job.locator_key]
        return JudgeRequest(
            job=job,
            messages=build_messages(view, job),
            target_role=target_role(job),
            spec=self.specs.get(job.spec) if job.spec != "native" else None,
            model=backend_cfg.model,
            reasoning_effort=backend_cfg.reasoning_effort,
        )

    def _breaker_tripped(self, backend: str) -> str | None:
        caps = self.manifest.caps
        recent = self.ledger.recent_attempts(self.manifest.run_id, backend, caps.breaker_window)
        if len(recent) < caps.breaker_window:
            return None
        parse_rate = sum(1 for r in recent if r == FailureType.parse_error.value) / len(recent)
        if parse_rate > caps.parse_failure_rate_breaker:
            return f"parse_error rate {parse_rate:.2f} over last {len(recent)} attempts"
        if all(r == FailureType.auth_error.value for r in recent[:5]):
            return "5 consecutive auth errors"
        return None

    def run(
        self, backends: list[str], max_jobs: int | None = None, install_signals: bool = True
    ) -> dict[str, str]:
        if install_signals:
            self._install_signals()
        run_id = self.manifest.run_id
        reset = self.ledger.reset_stale_claims(run_id)
        if reset:
            log.info("reset %d stale claims", reset)
        self.ledger.event(run_id, "start", f"backends={backends}")
        processed = 0
        since_ckpt = 0
        caps = self.manifest.caps
        for backend in backends:
            if self.stop:
                break
            cfg = self.registry[backend]
            adapter = self.adapters[backend]
            while not self.stop:
                if max_jobs is not None and processed >= max_jobs:
                    self.stop = True
                    break
                reason = self._breaker_tripped(backend)
                if reason:
                    self.halted[backend] = reason
                    self.ledger.event(run_id, "halt", f"{backend}: {reason}")
                    log.error("halting backend %s: %s", backend, reason)
                    break
                if (
                    self._in_total > caps.max_input_tokens_total
                    or self._out_total > caps.max_output_tokens_total
                ):
                    self.halted[backend] = "token cap"
                    self.ledger.event(run_id, "halt", f"{backend}: token cap")
                    break
                batch = self.ledger.claim(run_id, backend, self.manifest.concurrency)
                if not batch:
                    break
                started = datetime.now(UTC).isoformat()
                reqs = []
                pre_failed: list[Failure] = []
                for job in batch:
                    if job.prefix_tokens > cfg.max_input_tokens:
                        pre_failed.append(
                            failure(job, FailureType.overlength, "prefix exceeds max_input_tokens")
                        )
                        continue
                    prior = None
                    if cfg.depends_on:
                        prior = self.ledger.prior_fields(run_id, cfg.depends_on, job.locator_key)
                        if prior is None:
                            self.ledger.mark_blocked(job.job_id)
                            self.blocked += 1
                            processed += 1
                            continue
                    req = self._request(job, cfg)
                    req.prior_fields = prior
                    reqs.append(req)
                results: list[Judgment | Failure] = list(pre_failed)
                if reqs:
                    with ThreadPoolExecutor(max_workers=self.manifest.concurrency) as ex:
                        results += list(ex.map(adapter.judge, reqs))
                for res in results:
                    if isinstance(res, Judgment):
                        self.ledger.commit_success(res, started)
                        self._in_total += res.input_tokens or 0
                        self._out_total += res.output_tokens or 0
                    else:
                        self.ledger.mark_failure(res, caps.max_attempts_per_job, started)
                        self._forensic(res)
                    processed += 1
                    since_ckpt += 1
                if since_ckpt >= self.manifest.checkpoint_every:
                    self.checkpoint()
                    since_ckpt = 0
                time.sleep(0)  # yield
        self.checkpoint()
        self.ledger.event(run_id, "stop", f"processed={processed} halted={self.halted}")
        log.info("processed %d jobs; halted=%s", processed, self.halted)
        return self.halted

    def _forensic(self, res: Failure) -> None:
        write_forensic(self.run_dir, res)

    def checkpoint(self) -> None:
        n = self.ledger.export_new_outputs(self.run_dir / "outputs")
        self.ledger.backup(self.run_dir / "ledger-backup.sqlite")
        if n:
            log.info("checkpoint: exported %d judgments", n)
        if self.sync is not None:
            # Off-Pod copy of everything in the run dir. A failure is recorded, not fatal: the
            # artifacts are on local disk and the next checkpoint retries.
            res = self.sync.sync_dir(self.run_dir, f"runs/{self.manifest.run_id}")
            if not res.ok:
                self.upload_failures += 1
                self.ledger.event(
                    self.manifest.run_id, FailureType.upload_error.value, f"rc={res.returncode}"
                )


def write_forensic(run_dir: Path, res: Failure) -> None:
    """Restricted sink for raw provider failure text (may contain inputs). One file per failure,
    keyed by job and message hash; never printed, never put in the ledger. Shared by the
    synchronous runner and the batch collector."""
    if not res.detail:
        return
    d = run_dir / "forensic"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{res.job_id}.{res.type.value}.{res.message_sha256[:12]}.txt"
    if not f.exists():
        f.write_text(f"http_status={res.http_status}\n{res.detail}\n")
