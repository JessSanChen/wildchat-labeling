"""Scan pinned Parquet shards row by row without materializing a split in memory."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from ..ids import family_key
from ..models import ConversationView, Role, SourceLocator, Utterance
from .moderation import coalesce

VIEW_COLUMNS = [
    "conversation_hash",
    "model",
    "timestamp",
    "conversation",
    "turn",
    "language",
    "openai_moderation",
    "detoxify_moderation",
    "toxic",
    "redacted",
]


def list_shards(source_dir: Path) -> list[Path]:
    shards = sorted(source_dir.glob("**/*.parquet"))
    if not shards:
        raise FileNotFoundError(f"no parquet shards under {source_dir}")
    return shards


def iter_raw_rows(shard: Path, batch_size: int = 256) -> Iterator[tuple[int, dict[str, Any]]]:
    pf = pq.ParquetFile(shard)
    present = [c for c in VIEW_COLUMNS if c in pf.schema_arrow.names]
    row = 0
    for batch in pf.iter_batches(batch_size=batch_size, columns=present):
        for rec in batch.to_pylist():
            yield row, rec
            row += 1


def build_view(
    revision: str, shard_name: str, row: int, rec: dict[str, Any], min_chars: int
) -> ConversationView:
    locator = SourceLocator(revision=revision, shard=shard_name, row=row)
    utterances: list[Utterance] = []
    for i, u in enumerate(rec.get("conversation") or []):
        role = Role.user if (u.get("role") == "user") else Role.assistant
        utterances.append(
            Utterance(
                index=i,
                role=role,
                content=u.get("content") or "",
                language=u.get("language"),
                token_count=u.get("token_counter"),
                turn_identifier=u.get("turn_identifier"),
                toxic=u.get("toxic"),
            )
        )
    first_user = next((u.content for u in utterances if u.role == Role.user), None)
    mods = [coalesce(m) for m in (rec.get("openai_moderation") or [])]
    detox = rec.get("detoxify_moderation") or []
    tox_scores = [d.get("toxicity") for d in detox if d and d.get("toxicity") is not None]
    return ConversationView(
        locator=locator,
        conversation_hash=rec.get("conversation_hash") or "",
        model=rec.get("model") or "",
        timestamp=rec.get("timestamp"),
        n_turns=int(rec.get("turn") or 0),
        language=rec.get("language"),
        utterances=utterances,
        moderation=mods,
        detoxify_max_toxicity=max(tox_scores) if tox_scores else None,
        toxic=rec.get("toxic"),
        redacted=rec.get("redacted"),
        family_key=family_key(first_user, rec.get("conversation_hash") or locator.key, min_chars),
    )


def iter_views(source_dir: Path, revision: str, min_chars: int = 32) -> Iterator[ConversationView]:
    for shard in list_shards(source_dir):
        for row, rec in iter_raw_rows(shard):
            yield build_view(revision, shard.name, row, rec, min_chars)


def read_rows(shard: Path, rows: set[int]) -> Iterator[tuple[int, dict[str, Any]]]:
    """Read only the given row indices of one shard, touching only the row groups that hold them.
    Row indices are shard-relative, as in SourceLocator."""
    pf = pq.ParquetFile(shard)
    present = [c for c in VIEW_COLUMNS if c in pf.schema_arrow.names]
    md = pf.metadata
    start = 0
    for rg in range(md.num_row_groups):
        n = md.row_group(rg).num_rows
        local = sorted(r - start for r in rows if start <= r < start + n)
        if local:
            table = pf.read_row_group(rg, columns=present)
            for off, rec in zip(local, table.take(local).to_pylist(), strict=True):
                yield start + off, rec
        start += n


def load_views_by_key(
    source_dir: Path, revision: str, keys: set[str], min_chars: int = 32
) -> dict[str, ConversationView]:
    """Second pass: materialize only the sampled rows, reading only their row groups."""
    wanted: dict[str, set[int]] = {}
    for k in keys:
        _, shard_name, row = k.rsplit(":", 2)
        wanted.setdefault(shard_name, set()).add(int(row))
    out: dict[str, ConversationView] = {}
    for shard in list_shards(source_dir):
        rows = wanted.get(shard.name)
        if not rows:
            continue
        for row, rec in read_rows(shard, rows):
            key = SourceLocator(revision=revision, shard=shard.name, row=row).key
            out[key] = build_view(revision, shard.name, row, rec, min_chars)
    return out
