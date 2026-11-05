"""Readable exports of judgments for human review. Output goes to a file the caller names, never to
stdout: judgment text is derived from restricted data."""

from __future__ import annotations

import glob
import json
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq


def load_outputs(outputs_dir: Path, columns: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
    """Every judgment row under a run's outputs/ dir. `columns` limits what is read (missing ones
    are skipped), so counts-only callers never load the raw judge output."""
    rows: list[dict[str, Any]] = []
    for f in sorted(glob.glob(str(outputs_dir / "*.parquet"))):
        cols = None
        if columns is not None:
            present = set(pq.read_schema(f).names)
            cols = [c for c in columns if c in present]
        rows.extend(pq.read_table(f, columns=cols).to_pylist())
    return rows


def _verdict(row: dict[str, Any]) -> dict[str, Any]:
    v = row.get("verdict")
    if isinstance(v, str):
        v = json.loads(v)
    return v or {}


def render_markdown(rows: list[dict[str, Any]], title: str) -> str:
    out = [
        f"# {title}\n\n",
        "RESTRICTED: derived from real conversations. Keep out of git and chat.\n\n",
        f"{len(rows)} judgments.\n",
    ]
    for r in rows:
        v = _verdict(r)
        out.append(f"\n---\n\n## {r['job_id']}\n\n")
        out.append(
            f"- backend: `{r['backend']}` / spec `{r.get('spec')}` / model `{r.get('model_snapshot')}`\n"
        )
        out.append(f"- label: **{v.get('label')}**")
        if v.get("categories"):
            out.append(f" {v['categories']}")
        out.append("\n")
        fields = v.get("fields") or {}
        if fields:
            out.append("\n### Fields\n\n")
            for k, val in fields.items():
                out.append(f"- **{k}**: {val}\n")
        raw = r.get("raw_output") or ""
        if raw:
            out.append("\n### Raw output\n\n```\n" + raw.strip() + "\n```\n")
    return "".join(out)


def export_review(
    outputs_dir: Path, out_file: Path, backend: str | None = None, limit: int | None = None
) -> int:
    rows = load_outputs(outputs_dir)
    if backend:
        rows = [r for r in rows if r.get("backend") == backend]
    rows.sort(key=lambda r: r["job_id"])
    if limit is not None:
        rows = rows[:limit]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(render_markdown(rows, f"Review export: {backend or 'all backends'}"))
    return len(rows)
