"""Chunk shards: the minimized views of every chunk of a sample manifest, written once.

Loading one chunk from the pinned source touches nearly every row group of every shard, because a
chunk is a random subsample. One sequential pass over the source writes all chunks instead; after
that a chunk loads from a single small file. The files hold conversation text: they live under the
data root next to the manifests, never in the repository, and are immutable once complete.
"""

from __future__ import annotations

import json
import shutil
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from ..models import ChunkSpec, ConversationView, Split
from ..sampling.plan import chunk_assignment, chunk_count, manifest_path
from .scan import build_view, list_shards, read_rows

COMPLETE = "COMPLETE.json"
_SCHEMA = pa.schema([("locator_key", pa.string()), ("view_json", pa.string())])


def chunk_shard_dir(chunks_root: Path, sample_version: str, split: Split, size: int) -> Path:
    return chunks_root / sample_version / f"{split.value}-size{size}"


def chunk_shard_path(shard_dir: Path, index: int) -> Path:
    return shard_dir / f"chunk-{index:04d}.parquet"


def write_chunk_shards(
    source_dir: Path,
    revision: str,
    manifests_root: Path,
    chunks_root: Path,
    sample_version: str,
    split: Split,
    size: int,
    min_chars: int,
) -> dict[str, int]:
    """One pass over the source: write chunk-NNNN.parquet for every chunk of the split's manifest.
    Refuses to replace a complete set. The directory appears only when every row was written."""
    table = pq.read_table(
        manifest_path(manifests_root, sample_version, split),
        columns=["locator_key", "shard", "row"],
    )
    out = chunk_shard_dir(chunks_root, sample_version, split, size)
    if out.exists():
        raise FileExistsError(f"chunk shards already exist under {out}")
    keys = table.column("locator_key").to_pylist()
    chunk_of = chunk_assignment(keys, sample_version, size)
    wanted: dict[str, dict[int, int]] = {}
    for shard, row, chunk in zip(
        table.column("shard").to_pylist(), table.column("row").to_pylist(), chunk_of, strict=True
    ):
        wanted.setdefault(shard, {})[row] = chunk
    tmp = out.with_name(out.name + ".partial")
    if tmp.exists():
        shutil.rmtree(tmp)  # leftover of an interrupted pass
    tmp.mkdir(parents=True)
    writers: dict[int, pq.ParquetWriter] = {}
    written: Counter[int] = Counter()
    try:
        for shard in list_shards(source_dir):
            rows = wanted.get(shard.name)
            if not rows:
                continue
            buf: dict[int, tuple[list[str], list[str]]] = {}
            for row, rec in read_rows(shard, set(rows)):
                view = build_view(revision, shard.name, row, rec, min_chars)
                ks, js = buf.setdefault(rows[row], ([], []))
                ks.append(view.locator.key)
                js.append(view.model_dump_json())
            for i, (ks, js) in sorted(buf.items()):
                if i not in writers:
                    writers[i] = pq.ParquetWriter(
                        chunk_shard_path(tmp, i), _SCHEMA, compression="zstd"
                    )
                writers[i].write_table(
                    pa.table({"locator_key": ks, "view_json": js}, schema=_SCHEMA)
                )
                written[i] += len(ks)
    finally:
        for w in writers.values():
            w.close()
    n_chunks = chunk_count(len(keys), size)
    expected = Counter(chunk_of)
    if written != expected:
        raise RuntimeError(
            f"chunk shards incomplete: wrote {sum(written.values())} of {len(keys)} rows; "
            f"partial output left in {tmp}"
        )
    meta = {
        "sample_version": sample_version,
        "split": split.value,
        "chunk_size": size,
        "chunks": n_chunks,
        "rows": len(keys),
        "revision": revision,
        "min_first_turn_chars": min_chars,
    }
    (tmp / COMPLETE).write_text(json.dumps(meta, indent=2))
    tmp.rename(out)
    return {"chunks": n_chunks, "rows": len(keys)}


def read_chunk_views(
    chunks_root: Path,
    sample_version: str,
    split: Split,
    chunk: ChunkSpec,
    revision: str,
    min_chars: int,
    expected_keys: set[str],
) -> dict[str, ConversationView] | None:
    """Views of one chunk from its shard, or None when no complete set of shards exists for this
    chunk size. Fails closed (ValueError) when the shards do not match the run: a different source
    revision or family rule, or other conversations than the manifest chunk names."""
    if split == Split.confirmation:
        raise PermissionError("confirmation split is locked to development commands")
    shard_dir = chunk_shard_dir(chunks_root, sample_version, split, chunk.size)
    marker = shard_dir / COMPLETE
    if not marker.exists():
        return None
    meta = json.loads(marker.read_text())
    if meta.get("revision") != revision or meta.get("min_first_turn_chars") != min_chars:
        raise ValueError(
            f"chunk shards under {shard_dir} were written for another revision or family rule"
        )
    table = pq.read_table(chunk_shard_path(shard_dir, chunk.index))
    views = {
        k: ConversationView.model_validate_json(j)
        for k, j in zip(
            table.column("locator_key").to_pylist(),
            table.column("view_json").to_pylist(),
            strict=True,
        )
    }
    if set(views) != expected_keys:
        raise ValueError(
            f"chunk shard {chunk.index} under {shard_dir} does not match the manifest chunk"
        )
    return views
