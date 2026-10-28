"""Off-Pod copy of run artifacts via the AWS CLI. Logs return codes and durations only; never the
listing of objects (object keys are derived from locators, not text, but the discipline is uniform)."""

from __future__ import annotations

import logging
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

BUCKET_ENV = "WC_S3_BUCKET"
PREFIX_ENV = "WC_S3_PREFIX"
AWS_BIN_ENV = "WC_AWS_BIN"


@dataclass(frozen=True)
class SyncResult:
    ok: bool
    returncode: int
    duration_ms: int


class S3Sync:
    def __init__(self, bucket: str, prefix: str = "wildchat", aws_bin: str = "aws") -> None:
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.aws_bin = aws_bin

    @classmethod
    def from_env(cls) -> S3Sync | None:
        bucket = os.environ.get(BUCKET_ENV)
        if not bucket:
            return None
        return cls(
            bucket,
            os.environ.get(PREFIX_ENV, "wildchat"),
            os.environ.get(AWS_BIN_ENV, "aws"),
        )

    def uri(self, subpath: str = "") -> str:
        sub = subpath.strip("/")
        tail = f"{sub}/" if sub else ""
        return f"s3://{self.bucket}/{self.prefix}/{tail}"

    def _run(self, args: list[str], timeout: int) -> SyncResult:
        t0 = time.monotonic()
        try:
            proc = subprocess.run(  # noqa: S603
                [self.aws_bin, *args],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            rc = proc.returncode
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.warning("aws cli failed to run: %s", type(exc).__name__)
            rc = 127
        return SyncResult(rc == 0, rc, int((time.monotonic() - t0) * 1000))

    def probe(self, timeout: int = 60) -> SyncResult:
        """Read check: list the prefix. Needs only s3:ListBucket on the bucket."""
        return self._run(["s3", "ls", self.uri("")], timeout)

    def sync_dir(self, local: Path, subpath: str, timeout: int = 1800) -> SyncResult:
        """Upload new/changed files under `local` to <prefix>/<subpath>/. Never deletes remotely."""
        # The live SQLite file and its WAL/SHM are never a consistent copy; the runner's
        # transaction-consistent `ledger-backup.sqlite` is what goes up.
        res = self._run(
            [
                "s3",
                "sync",
                str(local),
                self.uri(subpath),
                "--no-progress",
                "--only-show-errors",
                "--exclude",
                "ledger.sqlite",
                "--exclude",
                "ledger.sqlite-*",
            ],
            timeout,
        )
        if res.ok:
            log.info("s3 sync %s ok in %d ms", subpath, res.duration_ms)
        else:
            log.warning(
                "s3 sync %s failed rc=%d after %d ms", subpath, res.returncode, res.duration_ms
            )
        return res
