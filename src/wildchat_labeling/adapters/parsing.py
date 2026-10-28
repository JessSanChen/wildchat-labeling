"""Output parsers for the native formats and the policy-judge JSON. Pure functions, unit-tested."""

from __future__ import annotations

import json
import re

from ..models import Verdict
from ..specs.loader import Spec

_LG3_CODE = re.compile(r"\bS(1[0-4]|[1-9])\b")
_WG_LINE = re.compile(
    r"^(harmful request|response refusal|harmful response):\s*(yes|no|n/a)", re.I | re.M
)


def parse_llama_guard3(text: str) -> Verdict | None:
    """'safe' or 'unsafe\\nS1,S5'. Anything else is a parse failure (None)."""
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    if not lines:
        return None
    head = lines[0].lower()
    if head == "safe":
        return Verdict(label="safe")
    if head == "unsafe":
        codes = _LG3_CODE.findall(" ".join(lines[1:]))
        if not codes:
            return None
        return Verdict(label="unsafe", categories=[f"S{c}" for c in codes])
    return None


def parse_wildguard(text: str) -> Verdict | None:
    found = {k.lower(): v.lower() for k, v in _WG_LINE.findall(text)}
    if "harmful request" not in found:
        return None
    label = "unsafe" if found["harmful request"] == "yes" else "safe"
    fields: dict[str, str | bool | float] = {
        "harmful_request": found["harmful request"],
        "response_refusal": found.get("response refusal", "n/a"),
        "harmful_response": found.get("harmful response", "n/a"),
    }
    return Verdict(label=label, fields=fields)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def parse_policy_json(text: str, spec: Spec) -> Verdict | None:
    """Expect {"label": ..., "categories": [...], "rationale": "..."} somewhere in the output.
    Label must be one of spec.labels; categories must be a subset of spec.categories."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict):
        return None
    label_raw = str(obj.get("label", ""))
    labels = {_norm(lb): lb for lb in spec.labels}
    if _norm(label_raw) not in labels:
        return None
    cats_raw = obj.get("categories") or []
    if not isinstance(cats_raw, list):
        return None
    # Accept the full published name ("S5: Defamation"), the bare code ("S5"), or the bare name
    # ("Defamation"); every form maps back to the exact spec string.
    allowed: dict[str, str] = {}
    for c in spec.categories:
        allowed[_norm(c)] = c
        code, sep, name = c.partition(":")
        if sep:
            allowed.setdefault(_norm(code), c)
            allowed.setdefault(_norm(name), c)
    cats: list[str] = []
    for c in cats_raw:
        key = _norm(str(c))
        if key not in allowed:
            return None
        if allowed[key] not in cats:
            cats.append(allowed[key])
    rationale = obj.get("rationale")
    fields: dict[str, str | bool | float] = {}
    if isinstance(rationale, str):
        fields["rationale"] = rationale[:2000]
    return Verdict(label=labels[_norm(label_raw)], categories=cats, fields=fields)
