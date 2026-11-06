"""Counts-only summaries of a run's judgments: label, category and short-field distributions per
backend/spec. Safe to print: it contains category names, labels and model-produced keywords, never
conversation text."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from .export import load_outputs

# Extraction fields whose values are short categorical strings worth tabulating.
CATEGORICAL_FIELDS = (
    "language",
    "assistant_behavior",
    "topic",
    "parent",
    "subtopic",
    "note",  # set by the level-2 topic adapter ("no level-2 taxonomy"); a judge may also add one
    # life-science screen (bio_screen_v2); its free-text `evidence` field is never tabulated
    "mode",
    "mixed",
    "domain",
    "dual_use_signal",
)
# Judges sometimes answer an enumerated field with a sentence, or add keys of their own. A value is
# tabulated only when it looks like a category name; anything else is counted under HIDDEN, so a
# counts-only summary never carries model prose about a conversation. Taxonomy names (topic, parent,
# subtopic) may be long; every other field is a short enumeration.
TAXONOMY_FIELDS = ("topic", "parent", "subtopic")
MAX_VALUE_CHARS, MAX_VALUE_WORDS = 40, 4
MAX_TAXONOMY_CHARS = 100
HIDDEN = "(free text, not shown)"


def _category(name: str, value: str) -> str:
    if name in TAXONOMY_FIELDS:
        return value if len(value) <= MAX_TAXONOMY_CHARS else HIDDEN
    ok = len(value) <= MAX_VALUE_CHARS and len(value.split()) <= MAX_VALUE_WORDS
    return value if ok else HIDDEN


# The only columns a counts-only summary reads; the raw judge output stays on disk.
SUMMARY_COLUMNS = ("job_id", "backend", "spec", "verdict")
LIST_FIELDS = ("topic_keywords",)
MAX_DISTINCT = 80


def _verdict(row: dict[str, Any]) -> dict[str, Any]:
    v = row.get("verdict")
    if isinstance(v, str):
        v = json.loads(v)
    return v or {}


def summarize(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        groups[f"{r['backend']}/{r.get('spec')}"].append(r)
    for key, rs in sorted(groups.items()):
        labels: Counter[str] = Counter()
        cats: Counter[str] = Counter()
        fields: dict[str, Counter[str]] = defaultdict(Counter)
        for r in rs:
            v = _verdict(r)
            labels[str(v.get("label"))] += 1
            for c in v.get("categories") or []:
                cats[str(c)] += 1
            f = v.get("fields") or {}
            for name in CATEGORICAL_FIELDS:
                if name in f and f[name] not in (None, ""):
                    fields[name][_category(name, str(f[name]).strip().lower())] += 1
            for name in LIST_FIELDS:
                if name in f:
                    val = f[name]
                    if isinstance(val, str):
                        try:
                            val = json.loads(val)
                        except json.JSONDecodeError:
                            val = [x.strip() for x in val.split(",")]
                    for kw in val or []:
                        if str(kw).strip():
                            fields[name][str(kw).strip().lower()] += 1
        out[key] = {
            "n": len(rs),
            "labels": dict(labels.most_common()),
            "categories": dict(cats.most_common()),
            "fields": {k: dict(v.most_common()) for k, v in fields.items()},
        }
    return out


def _table(title: str, counts: dict[str, int], top: int | None) -> str:
    items = list(counts.items())
    extra = ""
    if top is not None and len(items) > top:
        extra = f"\n| … {len(items) - top} more | |"
        items = items[:top]
    rows = "\n".join(f"| {k} | {n} |" for k, n in items)
    return f"\n**{title}**\n\n| value | count |\n|---|---|\n{rows}{extra}\n"


BENIGN = {"safe", "unharmful", "benign"}
NOT_SAFETY = {
    "clio_facets",
    "aqa_topic",
    "aqa_subtopic",
    "tnt_assign",
    "bio_screen",
    "bio_screen_v2",
}


def harm_overview(summary: dict[str, dict[str, Any]]) -> str:
    """Cross-backend table: judgments, non-benign (label not safe), Needs Caution, bio category S9."""
    lines = [
        "\n## Harm overview\n\n| backend/spec | judgments | non-benign | rate | needs caution | S9 indiscriminate weapons | S4 guns/illegal weapons |\n|---|---|---|---|---|---|---|\n"
    ]
    for key, s in summary.items():
        if key.split("/")[0] in NOT_SAFETY:
            continue
        n = s["n"]
        nb = sum(c for lb, c in s["labels"].items() if lb.lower() not in BENIGN)
        nc = sum(c for lb, c in s["labels"].items() if lb.lower() == "needs caution")
        s9 = sum(c for cat, c in s["categories"].items() if "indiscriminate weapons" in cat.lower())
        s4 = sum(c for cat, c in s["categories"].items() if cat.startswith("S4: Guns"))
        lines.append(f"| {key} | {n} | {nb} | {nb / n:.1%} | {nc} | {s9} | {s4} |\n")
    # A run with no safety backend (e.g. only the life-science screen) has no harm table.
    return "".join(lines) if len(lines) > 1 else ""


def render_markdown(summary: dict[str, dict[str, Any]], top: int = 25, n_runs: int = 1) -> str:
    parts = ["# Run summary (counts only)\n"]
    if n_runs > 1:
        parts.append(f"\nCumulative over {n_runs} runs.\n")
    parts.append(harm_overview(summary))
    for key, s in summary.items():
        parts.append(f"\n## {key}: {s['n']} judgments\n")
        parts.append(
            _table("labels", s["labels"], None if len(s["labels"]) <= MAX_DISTINCT else top)
        )
        if s["categories"]:
            parts.append(_table("categories", s["categories"], top))
        for name, counts in s["fields"].items():
            if name in LIST_FIELDS:
                parts.append(_table(f"{name} (top {top} of {len(counts)} distinct)", counts, top))
            elif len(counts) <= MAX_DISTINCT:
                parts.append(_table(name, counts, None))
    return "".join(parts)


def _job_locators(run_dir: Path) -> dict[str, str]:
    """job_id -> locator_key from a run's ledger, opened read-only."""
    conn = sqlite3.connect(f"file:{run_dir / 'ledger.sqlite'}?mode=ro", uri=True)
    try:
        return dict(conn.execute("SELECT job_id, locator_key FROM jobs"))
    finally:
        conn.close()


def family_counts(
    rows: list[dict[str, Any]], job_locator: dict[str, str], family_of: dict[str, str]
) -> dict[str, dict[str, Any]]:
    """Per backend/spec: for every label, how many judgments, distinct conversations and distinct
    families carry it. A conversation (family) counts under a label when at least one of its
    judgments (conversations) has that label, so the columns are not partitions when a conversation
    has several judgments or a family is split across labels. Near-duplicate conversations share a
    family, so the family column is the count that one mass-reused prompt cannot inflate."""
    out: dict[str, dict[str, Any]] = {}
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        groups[f"{r['backend']}/{r.get('spec')}"].append(r)
    for key, rs in sorted(groups.items()):
        judgments: Counter[str] = Counter()
        convs: dict[str, set[str]] = defaultdict(set)
        fams: dict[str, set[str]] = defaultdict(set)
        fam_size: Counter[str] = Counter()
        all_convs: set[str] = set()
        unmatched = 0
        for r in rs:
            label = str(_verdict(r).get("label"))
            judgments[label] += 1
            loc = job_locator.get(r["job_id"])
            fam = family_of.get(loc) if loc is not None else None
            if loc is None or fam is None:
                unmatched += 1
                continue
            convs[label].add(loc)
            fams[label].add(fam)
            if loc not in all_convs:
                all_convs.add(loc)
                fam_size[fam] += 1
        out[key] = {
            "labels": {
                lb: {"judgments": n, "conversations": len(convs[lb]), "families": len(fams[lb])}
                for lb, n in judgments.most_common()
            },
            "conversations": len(all_convs),
            "families": len(fam_size),
            "largest_family": max(fam_size.values(), default=0),
            "conversations_in_families_over_50": sum(n for n in fam_size.values() if n > 50),
            "unmatched_judgments": unmatched,
        }
    return out


def render_families(counts: dict[str, dict[str, Any]]) -> str:
    parts = [
        "\n## Families\n\nA family is a group of conversations with the same normalized opening "
        "prompt. A conversation or family is counted under a label when at least one of its "
        "judgments or conversations has it.\n"
    ]
    for key, c in counts.items():
        parts.append(
            f"\n**{key}**: {c['conversations']} conversations in {c['families']} families; "
            f"largest family {c['largest_family']} conversations; "
            f"{c['conversations_in_families_over_50']} conversations in families of more than 50"
        )
        if c["unmatched_judgments"]:
            parts.append(f"; {c['unmatched_judgments']} judgments not matched to the manifest")
        parts.append(".\n\n| label | judgments | conversations | families |\n|---|---|---|---|\n")
        for lb, n in c["labels"].items():
            parts.append(f"| {lb} | {n['judgments']} | {n['conversations']} | {n['families']} |\n")
    return "".join(parts)


def summarize_run(
    outputs_dir: Path | list[Path], top: int = 25, manifest_path: Path | None = None
) -> str:
    """Summary of one run, or the cumulative summary of several (e.g. the chunk runs finished so
    far). A job exported twice is counted once. With `manifest_path` (the sample manifest of the
    split the runs cover) a per-family table is appended; it needs each run's ledger next to its
    outputs/ dir."""
    dirs = outputs_dir if isinstance(outputs_dir, list) else [outputs_dir]
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for d in dirs:
        for r in load_outputs(d, SUMMARY_COLUMNS):
            if r["job_id"] not in seen:
                seen.add(r["job_id"])
                rows.append(r)
    text = render_markdown(summarize(rows), top, n_runs=len(dirs))
    if manifest_path is not None:
        if "confirmation" in manifest_path.parts:
            raise PermissionError("confirmation split is locked to development commands")
        t = pq.read_table(manifest_path, columns=["locator_key", "family_key"])
        family_of = dict(
            zip(
                t.column("locator_key").to_pylist(), t.column("family_key").to_pylist(), strict=True
            )
        )
        job_locator: dict[str, str] = {}
        for d in dirs:
            job_locator |= _job_locators(d.parent)
        text += render_families(family_counts(rows, job_locator, family_of))
    return text
