"""Single-coordinator job ledger on SQLite. One writer. Outputs table has a UNIQUE job_id so a resumed
run can never commit the same judgment twice."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from ..models import Failure, FailureType, Job, JobStatus, Judgment

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  job_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, backend TEXT NOT NULL, spec TEXT NOT NULL,
  locator_key TEXT NOT NULL, target TEXT NOT NULL, target_index INTEGER, context TEXT NOT NULL,
  prefix_tokens INTEGER NOT NULL, status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
  last_failure TEXT, claimed_at TEXT, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_run_backend_status ON jobs(run_id, backend, status);
CREATE TABLE IF NOT EXISTS attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL, attempt_no INTEGER NOT NULL,
  started_at TEXT NOT NULL, finished_at TEXT NOT NULL, outcome TEXT NOT NULL, failure_type TEXT,
  failure_sha256 TEXT, http_status INTEGER, input_tokens INTEGER, output_tokens INTEGER, latency_ms INTEGER
);
CREATE TABLE IF NOT EXISTS outputs (
  job_id TEXT PRIMARY KEY, judgment_json TEXT NOT NULL, committed_at TEXT NOT NULL,
  exported INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS run_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, at TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT
);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Ledger:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(path, isolation_level=None)  # autocommit; explicit BEGIN below
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(_SCHEMA)

    def close(self) -> None:
        self.conn.close()

    # --- jobs -------------------------------------------------------------------------------
    def add_jobs(self, jobs: list[Job]) -> int:
        rows = [
            (
                j.job_id,
                j.run_id,
                j.backend,
                j.spec,
                j.locator_key,
                j.target.value,
                j.target_index,
                j.context.value,
                j.prefix_tokens,
                j.status.value,
                0,
                None,
                None,
                _now(),
            )
            for j in jobs
        ]
        with self.conn:
            self.conn.execute("BEGIN")
            cur = self.conn.executemany(
                "INSERT OR IGNORE INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows
            )
            self.conn.execute("COMMIT")
        return cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else 0

    def reset_stale_claims(self, run_id: str) -> int:
        """On startup: anything left `claimed` by a dead process goes back to pending. Its outputs, if
        any were committed, make the job `succeeded` instead (crash between commit and status update)."""
        with self.conn:
            self.conn.execute("BEGIN")
            self.conn.execute(
                "UPDATE jobs SET status='succeeded', updated_at=? WHERE run_id=? AND status='claimed' "
                "AND job_id IN (SELECT job_id FROM outputs)",
                (_now(), run_id),
            )
            cur = self.conn.execute(
                "UPDATE jobs SET status='pending', claimed_at=NULL, updated_at=? "
                "WHERE run_id=? AND status IN ('claimed', 'blocked')",
                (_now(), run_id),
            )
            self.conn.execute("COMMIT")
        return cur.rowcount

    def mark_blocked(self, job_id: str) -> None:
        """A dependency is not satisfied yet; the job is retried on the next run/resume."""
        with self.conn:
            self.conn.execute(
                "UPDATE jobs SET status='blocked', claimed_at=NULL, updated_at=? WHERE job_id=?",
                (_now(), job_id),
            )

    def prior_fields(self, run_id: str, backend: str, locator_key: str) -> dict[str, Any] | None:
        """Verdict fields of a succeeded conversation-level output of `backend` for this conversation."""
        r = self.conn.execute(
            "SELECT o.judgment_json FROM outputs o JOIN jobs j USING(job_id) "
            "WHERE j.run_id=? AND j.backend=? AND j.locator_key=? LIMIT 1",
            (run_id, backend, locator_key),
        ).fetchone()
        if r is None:
            return None
        v = json.loads(r[0]).get("verdict") or {}
        fields = dict(v.get("fields") or {})
        fields.setdefault("label", v.get("label"))
        return fields

    def claim(self, run_id: str, backend: str, limit: int) -> list[Job]:
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            rows = self.conn.execute(
                "SELECT job_id FROM jobs WHERE run_id=? AND backend=? AND status='pending' "
                "ORDER BY prefix_tokens ASC, job_id ASC LIMIT ?",
                (run_id, backend, limit),
            ).fetchall()
            ids = [r[0] for r in rows]
            if ids:
                q = ",".join("?" * len(ids))
                self.conn.execute(
                    f"UPDATE jobs SET status='claimed', claimed_at=?, updated_at=? WHERE job_id IN ({q})",
                    (_now(), _now(), *ids),
                )
            self.conn.execute("COMMIT")
        return [self.get_job(i) for i in ids]

    def get_job(self, job_id: str) -> Job:
        r = self.conn.execute(
            "SELECT job_id, run_id, backend, spec, locator_key, target, target_index, context, "
            "prefix_tokens, status, attempts FROM jobs WHERE job_id=?",
            (job_id,),
        ).fetchone()
        if r is None:
            raise KeyError(job_id)
        return Job(
            job_id=r[0],
            run_id=r[1],
            backend=r[2],
            spec=r[3],
            locator_key=r[4],
            target=r[5],
            target_index=r[6],
            context=r[7],
            prefix_tokens=r[8],
            status=r[9],
            attempts=r[10],
        )

    # --- outcomes ---------------------------------------------------------------------------
    def commit_success(self, j: Judgment, started_at: str) -> bool:
        """Returns False if an output already existed (duplicate completion after a retry race)."""
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            cur = self.conn.execute(
                "INSERT OR IGNORE INTO outputs(job_id, judgment_json, committed_at, exported) VALUES (?,?,?,0)",
                (j.job_id, j.model_dump_json(), _now()),
            )
            inserted = cur.rowcount == 1
            self.conn.execute(
                "UPDATE jobs SET status='succeeded', attempts=attempts+1, updated_at=? WHERE job_id=?",
                (_now(), j.job_id),
            )
            attempt_no = self.conn.execute(
                "SELECT attempts FROM jobs WHERE job_id=?", (j.job_id,)
            ).fetchone()[0]
            self.conn.execute(
                "INSERT INTO attempts(job_id, attempt_no, started_at, finished_at, outcome, input_tokens, "
                "output_tokens, latency_ms) VALUES (?,?,?,?,?,?,?,?)",
                (
                    j.job_id,
                    attempt_no,
                    started_at,
                    _now(),
                    "success",
                    j.input_tokens,
                    j.output_tokens,
                    j.latency_ms,
                ),
            )
            self.conn.execute("COMMIT")
        return inserted

    def mark_failure(self, f: Failure, max_attempts: int, started_at: str) -> JobStatus:
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            attempts = (
                self.conn.execute(
                    "SELECT attempts FROM jobs WHERE job_id=?", (f.job_id,)
                ).fetchone()[0]
                + 1
            )
            if f.type == FailureType.overlength:
                status = JobStatus.overlength
            elif f.type == FailureType.parse_error and attempts >= 2:
                status = JobStatus.failed_terminal
            elif f.retryable and attempts < max_attempts:
                status = JobStatus.pending
            else:
                status = JobStatus.failed_terminal
            self.conn.execute(
                "UPDATE jobs SET status=?, attempts=?, last_failure=?, claimed_at=NULL, updated_at=? WHERE job_id=?",
                (status.value, attempts, f.type.value, _now(), f.job_id),
            )
            self.conn.execute(
                "INSERT INTO attempts(job_id, attempt_no, started_at, finished_at, outcome, failure_type, "
                "failure_sha256, http_status) VALUES (?,?,?,?,?,?,?,?)",
                (
                    f.job_id,
                    attempts,
                    started_at,
                    _now(),
                    "failure",
                    f.type.value,
                    f.message_sha256,
                    f.http_status,
                ),
            )
            self.conn.execute("COMMIT")
        return status

    def event(self, run_id: str, kind: str, detail: str = "") -> None:
        self.conn.execute(
            "INSERT INTO run_events(run_id, at, kind, detail) VALUES (?,?,?,?)",
            (run_id, _now(), kind, detail),
        )

    # --- reporting (counts only) ------------------------------------------------------------
    def counts(self, run_id: str) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        for backend, status, n in self.conn.execute(
            "SELECT backend, status, COUNT(*) FROM jobs WHERE run_id=? GROUP BY backend, status",
            (run_id,),
        ):
            out.setdefault(backend, {})[status] = n
        return out

    def failure_counts(self, run_id: str) -> dict[str, int]:
        return {
            ft: n
            for ft, n in self.conn.execute(
                "SELECT a.failure_type, COUNT(*) FROM attempts a JOIN jobs j ON a.job_id=j.job_id "
                "WHERE j.run_id=? AND a.outcome='failure' GROUP BY a.failure_type",
                (run_id,),
            )
        }

    def token_totals(self, run_id: str) -> tuple[int, int]:
        r = self.conn.execute(
            "SELECT COALESCE(SUM(a.input_tokens),0), COALESCE(SUM(a.output_tokens),0) FROM attempts a "
            "JOIN jobs j ON a.job_id=j.job_id WHERE j.run_id=?",
            (run_id,),
        ).fetchone()
        return int(r[0]), int(r[1])

    def recent_attempts(self, run_id: str, backend: str, window: int) -> list[str]:
        """Outcome/failure_type of the last `window` attempts for a backend, newest first."""
        return [
            (row[1] or row[0])
            for row in self.conn.execute(
                "SELECT a.outcome, a.failure_type FROM attempts a JOIN jobs j ON a.job_id=j.job_id "
                "WHERE j.run_id=? AND j.backend=? ORDER BY a.id DESC LIMIT ?",
                (run_id, backend, window),
            )
        ]

    # --- persistence ------------------------------------------------------------------------
    def export_new_outputs(self, out_dir: Path) -> int:
        """Write not-yet-exported judgments to a new Parquet part, then flag them. A crash between the
        two steps can duplicate rows across parts; readers deduplicate on job_id."""
        rows = self.conn.execute(
            "SELECT job_id, judgment_json FROM outputs WHERE exported=0 ORDER BY committed_at"
        ).fetchall()
        if not rows:
            return 0
        out_dir.mkdir(parents=True, exist_ok=True)
        recs = [json.loads(r[1]) for r in rows]
        for rec in recs:
            rec["verdict"] = json.dumps(rec["verdict"])
        part = out_dir / f"part-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%f')}.parquet"
        pq.write_table(pa.Table.from_pylist(recs), part)
        with self.conn:
            self.conn.execute("BEGIN")
            self.conn.executemany(
                "UPDATE outputs SET exported=1 WHERE job_id=?", [(r[0],) for r in rows]
            )
            self.conn.execute("COMMIT")
        return len(rows)

    def backup(self, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        bck = sqlite3.connect(dest)
        with bck:
            self.conn.backup(bck)
        bck.close()
