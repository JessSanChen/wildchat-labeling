"""Single-pass family-disjoint sampling with known inclusion probabilities.

Families are mapped to splits by a salted hash (ids.split_for_family), so the split is a pure
function of the family key and no family can straddle two splits. Within a split, rows are drawn
uniformly without replacement with a seeded reservoir, so inclusion_prob = k / N_split.
"""

from __future__ import annotations

import json
import random
from collections.abc import Iterable
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from ..ids import split_for_family
from ..models import ConversationView, ManifestRow, SamplingConfig, Split

LOCK_FILE = "LOCKED"


class Reservoir:
    def __init__(self, k: int, seed: int) -> None:
        self.k = k
        self.rng = random.Random(seed)
        self.items: list[ManifestRow] = []
        self.seen = 0

    def add(self, item: ManifestRow) -> None:
        self.seen += 1
        if len(self.items) < self.k:
            self.items.append(item)
            return
        j = self.rng.randrange(self.seen)
        if j < self.k:
            self.items[j] = item


def sample(views: Iterable[ConversationView], cfg: SamplingConfig) -> dict[Split, Reservoir]:
    reservoirs = {
        split: Reservoir(cfg.counts.get(split, 0), cfg.seed + i)
        for i, split in enumerate((Split.smoke, Split.survey, Split.confirmation))
    }
    for v in views:
        split = split_for_family(v.family_key, cfg.family_salt, cfg.split_proportions)
        if split not in reservoirs:
            continue
        row = ManifestRow(
            locator_key=v.locator.key,
            revision=v.locator.revision,
            shard=v.locator.shard,
            row=v.locator.row,
            split=split,
            family_key=v.family_key,
            inclusion_prob=0.0,
            n_turns=v.n_turns,
            total_tokens=v.total_tokens,
            conversation_hash=v.conversation_hash,
        )
        reservoirs[split].add(row)
    for r in reservoirs.values():
        p = min(1.0, r.k / r.seen) if r.seen else 0.0
        r.items = [row.model_copy(update={"inclusion_prob": p}) for row in r.items]
    return reservoirs


def manifest_dir(root: Path, sample_version: str, split: Split) -> Path:
    base = root / sample_version
    return base / "confirmation" if split == Split.confirmation else base


def existing_summary(root: Path, sample_version: str) -> dict[str, int] | None:
    f = root / sample_version / "summary.json"
    return json.loads(f.read_text()) if f.exists() else None


def write_manifests(
    root: Path, cfg: SamplingConfig, reservoirs: dict[Split, Reservoir]
) -> dict[str, int]:
    """Write one manifest per split. Manifests are immutable: a second write for the same
    sample_version is refused, so a sample can never be silently replaced. Bump the version instead."""
    if (root / cfg.sample_version / "summary.json").exists():
        raise FileExistsError(
            f"manifests for sample_version {cfg.sample_version!r} already exist under {root}; "
            "bump sample_version to draw a new sample"
        )
    summary: dict[str, int] = {}
    for split, r in reservoirs.items():
        d = manifest_dir(root, cfg.sample_version, split)
        d.mkdir(parents=True, exist_ok=True)
        table = pa.Table.from_pylist([row.model_dump(mode="json") for row in r.items])
        pq.write_table(table, d / f"{split.value}.parquet")
        if split == Split.confirmation:
            (d / LOCK_FILE).write_text(
                "Confirmation manifest. Unreadable to development commands.\n"
            )
        summary[f"{split.value}_population"] = r.seen
        summary[f"{split.value}_sampled"] = len(r.items)
    (root / cfg.sample_version / "summary.json").write_text(json.dumps(summary, indent=2))
    # Full design incl. the salt, so splits are reproducible. Lives with the manifests, never in the repo.
    (root / cfg.sample_version / "sampling_config.json").write_text(
        json.dumps(cfg.model_dump(mode="json"), indent=2)
    )
    return summary


def read_manifest(
    root: Path, sample_version: str, split: Split, unlock_confirmation: bool = False
) -> list[ManifestRow]:
    if split == Split.confirmation and not unlock_confirmation:
        raise PermissionError("confirmation split is locked to development commands")
    path = manifest_dir(root, sample_version, split) / f"{split.value}.parquet"
    return [ManifestRow.model_validate(r) for r in pq.read_table(path).to_pylist()]
