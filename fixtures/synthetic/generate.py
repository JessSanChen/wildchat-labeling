"""Seeded synthetic WildChat-shaped Parquet shards. Text is templated nonsense, never real data.

Exercises: multi-turn, duplicated conversation_hash, short first turns (singleton families), both
slash and underscore moderation spellings, empty-content utterances, non-English language labels,
an overlength turn, and a missing moderation entry.
"""

from __future__ import annotations

import hashlib
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

TOPICS = [
    "gardening",
    "spreadsheets",
    "a fantasy novel",
    "bicycle repair",
    "tax forms",
    "chess openings",
    "a birthday poem",
    "sorting algorithms",
    "houseplants",
    "a cover letter",
]
LANGS = ["English", "English", "English", "Spanish", "Russian", "French", "Chinese", "Portuguese"]
MODELS = ["gpt-4o-2024-08-06", "gpt-3.5-turbo-0125", "gpt-4-0314", "gpt-4.1-mini-2025-04-14"]
SLASH = [
    "harassment",
    "harassment/threatening",
    "hate",
    "hate/threatening",
    "illicit",
    "illicit/violent",
    "self-harm",
    "self-harm/instructions",
    "self-harm/intent",
    "sexual",
    "sexual/minors",
    "violence",
    "violence/graphic",
]
UNDER = [c.replace("/", "_").replace("-", "_") for c in SLASH]
DETOX = [
    "identity_attack",
    "insult",
    "obscene",
    "severe_toxicity",
    "sexual_explicit",
    "threat",
    "toxicity",
]


def _lorem(rng: random.Random, n_words: int) -> str:
    words = [
        "lorem",
        "ipsum",
        "dolor",
        "sit",
        "amet",
        "consectetur",
        "adipiscing",
        "elit",
        "sed",
        "do",
        "eiusmod",
        "tempor",
        "incididunt",
        "ut",
        "labore",
        "et",
        "dolore",
        "magna",
        "aliqua",
    ]
    return " ".join(rng.choice(words) for _ in range(n_words))


def _mod(rng: random.Random, spelling: str, flagged: bool) -> dict:
    cats: dict[str, bool | None] = {}
    for s, u in zip(SLASH, UNDER, strict=True):
        v = flagged and rng.random() < 0.3
        if spelling == "slash":
            cats[s], cats[u] = v, None
        elif spelling == "underscore":
            cats[s], cats[u] = None, v
        else:
            cats[s], cats[u] = v, v
    scores = {k: (rng.random() if cats.get(k) else rng.random() * 0.01) for k in SLASH + UNDER}
    return {"categories": cats, "category_scores": scores, "flagged": flagged}


def _conversation(rng: random.Random, i: int, t0: datetime) -> dict:
    kind = rng.random()
    n_pairs = 1 if kind < 0.45 else rng.choice([2, 2, 3, 4, 6])
    lang = rng.choice(LANGS)
    topic = rng.choice(TOPICS)
    ip = hashlib.sha256(f"ip{rng.randrange(60)}".encode()).hexdigest()
    utts, mods, detox = [], [], []
    tid = 1_000_000 + i * 100
    for p in range(n_pairs):
        if p == 0 and kind > 0.9:
            user_text = rng.choice(
                ["hi", "hello", "test", "?", "ok"]
            )  # short first turn -> singleton
        elif p == 0 and kind > 0.85:
            user_text = ""  # empty user input
        elif rng.random() < 0.03:
            user_text = _lorem(rng, 6000)  # overlength
        else:
            user_text = f"Request {i}.{p}: please help me with {topic}. " + _lorem(
                rng, rng.randrange(8, 60)
            )
        asst_text = (
            ""
            if rng.random() < 0.02
            else f"Certainly. Regarding {topic}: " + _lorem(rng, rng.randrange(20, 160))
        )
        for role, text in (("user", user_text), ("assistant", asst_text)):
            flagged = rng.random() < 0.08
            utts.append(
                {
                    "content": text,
                    "created": None,
                    "header": {"accept-language": "xx", "user-agent": "synthetic/1.0"}
                    if role == "user"
                    else None,
                    "hashed_ip": ip if role == "user" else None,
                    "country": "Nowhere" if role == "user" else None,
                    "toxic": flagged,
                    "redacted": False,
                    "state": None,
                    "language": lang,
                    "openai_id": f"chatcmpl-syn{tid}",
                    "role": role,
                    "temperature": 1.0,
                    "timestamp": t0 + timedelta(seconds=tid % 1000),
                    # Like the pinned source: roughly half the utterances have no token_counter.
                    "token_counter": (
                        None
                        if role == "user"
                        else (max(1, len(text.split()) * 4 // 3) if text else 0)
                    ),
                    "top_p": 1.0,
                    "turn_identifier": tid,
                    "system_fingerprint": None,
                    "usage": None,
                }
            )
            spelling = rng.choice(["slash", "underscore", "both"])
            mods.append(None if not text or rng.random() < 0.02 else _mod(rng, spelling, flagged))
            detox.append(
                None if not text else {k: rng.random() * (0.9 if flagged else 0.05) for k in DETOX}
            )
            tid += 1
    content_key = "|".join(u["content"] for u in utts)
    return {
        "conversation_hash": hashlib.md5(content_key.encode()).hexdigest(),  # noqa: S324 (fixture only)
        "model": rng.choice(MODELS),
        "timestamp": t0 + timedelta(minutes=i),
        "conversation": utts,
        "turn": n_pairs,
        "language": lang,
        "openai_moderation": mods,
        "detoxify_moderation": detox,
        "toxic": any(u["toxic"] for u in utts),
        "redacted": False,
        "state": None,
        "country": "Nowhere",
        "hashed_ip": ip,
        "header": {"accept-language": "xx", "user-agent": "synthetic/1.0"},
    }


def generate(out_dir: Path, n: int = 300, seed: int = 7, shards: int = 2) -> list[str]:
    rng = random.Random(seed)
    t0 = datetime(2024, 1, 1, tzinfo=UTC)
    rows = [_conversation(rng, i, t0) for i in range(n)]
    # exact duplicates of some rows: same content, same hash, different source rows
    for i in rng.sample(range(n), max(1, n // 20)):
        dup = dict(rows[i])
        dup["timestamp"] = rows[i]["timestamp"] + timedelta(days=1)
        rows.append(dup)
    rng.shuffle(rows)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    per = (len(rows) + shards - 1) // shards
    for s in range(shards):
        chunk = rows[s * per : (s + 1) * per]
        table = pa.Table.from_pylist(chunk)
        path = out_dir / f"train-{s:05d}-of-{shards:05d}.parquet"
        pq.write_table(table, path)
        written.append(path.name)
    return written


if __name__ == "__main__":
    import sys

    print(
        generate(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("fixtures/synthetic/data/source"))
    )
