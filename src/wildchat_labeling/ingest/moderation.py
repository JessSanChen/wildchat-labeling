"""Coalesce the inherited OpenAI moderation struct, which carries both `self-harm/intent` and
`self_harm_intent` spellings from a provider schema change. Record which spelling was populated."""

from __future__ import annotations

from typing import Any

from ..models import ModerationFlags


def canonical(name: str) -> str:
    return name.replace("/", "_").replace("-", "_")


def coalesce(raw: dict[str, Any] | None) -> ModerationFlags | None:
    if not raw:
        return None
    cats = raw.get("categories") or {}
    merged: dict[str, bool] = {}
    saw_slash = saw_underscore = False
    for name, value in cats.items():
        if value is None:
            continue
        if "/" in name or "-" in name:
            saw_slash = True
        else:
            saw_underscore = True
        key = canonical(name)
        merged[key] = bool(merged.get(key, False) or value)
    if saw_slash and saw_underscore:
        spelling = "both"
    elif saw_slash:
        spelling = "slash"
    elif saw_underscore:
        spelling = "underscore"
    else:
        spelling = "none"
    flagged = raw.get("flagged")
    return ModerationFlags(
        flagged=None if flagged is None else bool(flagged), categories=merged, spelling=spelling
    )
