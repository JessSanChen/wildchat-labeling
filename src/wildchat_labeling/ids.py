"""Stable identifiers: text normalization, family keys, split assignment, job identity."""

from __future__ import annotations

import hashlib
import re
import unicodedata

from .models import ContextMode, Split, Target

_WS = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    return _WS.sub(" ", unicodedata.normalize("NFKC", text).casefold()).strip()


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def family_key(first_user_turn: str | None, conversation_hash: str, min_chars: int = 32) -> str:
    """Family = normalized first user turn. Short or missing first turns (generic openers like "hi")
    fall back to the whole-conversation content hash, so exact duplicates always share a family but
    unrelated conversations that merely open the same way do not.

    Assumption recorded in DESIGN_v0.2.md §3: this catches exact and near-exact reuse of an opening
    prompt and misses paraphrases and later-turn shared prefixes.
    """
    norm = normalize_text(first_user_turn or "")
    if len(norm) < min_chars:
        return f"conv:{conversation_hash}"
    return f"fam:{sha256_hex(norm)}"


def split_for_family(fkey: str, salt: str, proportions: dict[Split, float]) -> Split:
    """Deterministic family-level split: salted hash mapped to [0, 1) and bucketed."""
    h = hashlib.sha256(f"{salt}|{fkey}".encode()).digest()
    u = int.from_bytes(h[:8], "big") / 2**64
    cum = 0.0
    for split in (Split.smoke, Split.survey, Split.confirmation):
        cum += proportions.get(split, 0.0)
        if u < cum:
            return split
    return Split.unused


def job_id(
    run_id: str,
    backend: str,
    spec: str,
    locator_key: str,
    target: Target,
    target_index: int | None,
    context: ContextMode,
) -> str:
    parts = [run_id, backend, spec, locator_key, target.value, str(target_index), context.value]
    return sha256_hex("|".join(parts))[:32]
