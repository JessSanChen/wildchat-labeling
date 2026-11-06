"""Label index of a chunked run: one row per conversation, no text.

Reads every chunk run's ledger (`<runs>/<base>-cNNNN/ledger.sqlite`) and the split's sample manifest
and writes `<runs>/<base>.labels.parquet` with, per conversation: chunk, locator, job status, failure
type, the judge's label and its enumerated fields, family key and size counts from the manifest.
The index holds no free text: an enumerated field holding prose is replaced by "(free text, not
shown)". The index is what scripts/review_fetch.py uses to find a conversation's chunk shard without
a Pod.

The judge's one-sentence `evidence` goes to a separate RESTRICTED file, `<runs>/<base>.evidence.parquet`
(job_id, locator_key, evidence). It is prose about a real conversation: it stays under the data root
and in S3, and review_fetch.py copies it only into the restricted review file.

Usage (on the Pod):  uv run python scripts/build_label_index.py <runs-root> <base-run-id> <manifest.parquet>
Prints counts only.
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from wildchat_labeling.review.summary import _category  # noqa: E402

FIELDS = ("mode", "mixed", "domain", "dual_use_signal")


def build_index(runs_root: Path, base: str, manifest_path: Path) -> pa.Table:
    return build(runs_root, base, manifest_path)[0]


def build(runs_root: Path, base: str, manifest_path: Path) -> tuple[pa.Table, pa.Table]:
    """(label index, evidence table). Only the first is free of text."""
    if "confirmation" in manifest_path.parts:
        raise PermissionError("confirmation split is locked to development commands")
    man = pq.read_table(
        manifest_path, columns=["locator_key", "family_key", "n_turns", "total_tokens"]
    ).to_pylist()
    by_loc = {r["locator_key"]: r for r in man}
    rows: list[dict] = []
    evidence: list[dict] = []
    chunk_size = sample_version = split = None
    for run_dir in sorted(runs_root.glob(f"{base}-c[0-9][0-9][0-9][0-9]")):
        ledger = run_dir / "ledger.sqlite"
        if not ledger.exists():
            continue
        chunk = int(run_dir.name[-4:])
        mf = runs_root / f"{run_dir.name}.manifest.yaml"
        if mf.exists() and chunk_size is None:
            text = mf.read_text()
            chunk_size = int(re.search(r"^\s+size:\s*(\d+)", text, re.M).group(1))  # type: ignore[union-attr]
            sample_version = re.search(r"^sample_version:\s*(\S+)", text, re.M).group(1)  # type: ignore[union-attr]
            split = re.search(r"^split:\s*(\S+)", text, re.M).group(1)  # type: ignore[union-attr]
        conn = sqlite3.connect(f"file:{ledger}?mode=ro", uri=True)
        try:
            cur = conn.execute(
                "SELECT j.job_id, j.locator_key, j.backend, j.status, j.last_failure, o.judgment_json "
                "FROM jobs j LEFT JOIN outputs o USING(job_id)"
            )
            for job_id, loc, backend, status, last_failure, jj in cur:
                m = by_loc.get(loc, {})
                row = {
                    "chunk": chunk,
                    "locator_key": loc,
                    "job_id": job_id,
                    "backend": backend,
                    "status": status,
                    "last_failure": last_failure if status != "succeeded" else None,
                    "label": None,
                    **{f: None for f in FIELDS},
                    "family_key": m.get("family_key"),
                    "n_turns": m.get("n_turns"),
                    "total_tokens": m.get("total_tokens"),
                }
                if jj is not None and status == "succeeded":
                    v = json.loads(jj).get("verdict") or {}
                    row["label"] = _category("label", str(v.get("label")).strip().lower())
                    f = v.get("fields") or {}
                    for name in FIELDS:
                        if f.get(name) not in (None, ""):
                            row[name] = _category(name, str(f[name]).strip().lower())
                    if f.get("evidence") not in (None, ""):
                        evidence.append(
                            {"job_id": job_id, "locator_key": loc, "evidence": str(f["evidence"])}
                        )
                rows.append(row)
        finally:
            conn.close()
    if chunk_size is None:
        raise FileNotFoundError(
            f"no {base}-cNNNN run with a ledger and a manifest under {runs_root}"
        )
    schema = pa.schema(
        [
            ("chunk", pa.int32()),
            ("locator_key", pa.string()),
            ("job_id", pa.string()),
            ("backend", pa.string()),
            ("status", pa.string()),
            ("last_failure", pa.string()),
            ("label", pa.string()),
            *[(f, pa.string()) for f in FIELDS],
            ("family_key", pa.string()),
            ("n_turns", pa.int64()),
            ("total_tokens", pa.int64()),
        ]
    )
    meta = {
        "base": base,
        "sample_version": str(sample_version),
        "split": str(split),
        "chunk_size": str(chunk_size),
    }
    ev_schema = pa.schema(
        [("job_id", pa.string()), ("locator_key", pa.string()), ("evidence", pa.string())]
    )
    return (
        pa.Table.from_pylist(rows, schema=schema).replace_schema_metadata(meta),
        pa.Table.from_pylist(evidence, schema=ev_schema),
    )


def main() -> int:
    runs_root, base, manifest = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
    table, ev = build(runs_root, base, manifest)
    out = runs_root / f"{base}.labels.parquet"
    for t, dest in ((table, out), (ev, runs_root / f"{base}.evidence.parquet")):
        tmp = dest.with_suffix(".parquet.tmp")
        pq.write_table(t, tmp, compression="zstd")
        tmp.rename(dest)
    print(
        json.dumps(
            {
                "out": out.name,
                "rows": table.num_rows,
                "evidence_rows": ev.num_rows,
                "chunks": len(set(table.column("chunk").to_pylist())),
                "status": dict(Counter(table.column("status").to_pylist())),
                "label": dict(Counter(str(x) for x in table.column("label").to_pylist())),
                "dual_use_signal": dict(
                    Counter(str(x) for x in table.column("dual_use_signal").to_pylist())
                ),
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
