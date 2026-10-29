"""Counts-only summaries of a run's judgments: label, category and short-field distributions per
backend/spec. Safe to print: it contains category names, labels and model-produced keywords, never
conversation text."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .export import load_outputs

# Extraction fields whose values are short categorical strings worth tabulating.
CATEGORICAL_FIELDS = ("language", "assistant_behavior", "topic", "parent", "subtopic", "note")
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
                    fields[name][str(f[name]).strip().lower()] += 1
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


def render_markdown(summary: dict[str, dict[str, Any]], top: int = 25) -> str:
    parts = ["# Run summary (counts only)\n"]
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


def summarize_run(outputs_dir: Path, top: int = 25) -> str:
    return render_markdown(summarize(load_outputs(outputs_dir)), top)
