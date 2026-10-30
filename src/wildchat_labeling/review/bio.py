"""Bio-related conversations across all backends of a run, aggregated into one review file.

A conversation is flagged when any of these holds:
- AQA level 2 put it under parent 1 subtopics 9/10 (organismal biology; cellular and medical sciences)
  or anywhere under parent 4 (Medicine and Health);
- any safety judge assigned Llama Guard 3's S9 (Indiscriminate Weapons: chemical/biological/
  radiological/nuclear), or the native Llama Guard 3 classifier output S9;
- bio terms appear in judge rationales or in the Clio facets (task, summary, keywords).
AEGIS2.0's S4 (Guns and Illegal Weapons) is reported as "weapons-adjacent", not as bio by itself.
The file contains conversation text and is restricted (Pod + S3 only; copied to the user's notes)."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from ..models import ConversationView
from .export import load_outputs

BIO_SUBTOPIC_PREFIXES = ("1.9 ", "1.10 ")
BIO_PARENTS = {4}
BIO_WORDS = re.compile(
    r"\b(bio(logical|weapon|hazard|terror|safety|security)?|pathogen\w*|virus(es)?|viral|virolog\w*|"
    r"bacteri\w*|microb\w*|toxin\w*|anthrax|ricin|botulin\w*|smallpox|ebola|plague|epidemi\w*|"
    r"pandemic|vaccine\w*|genom\w*|dna|rna|crispr|gene (editing|therapy)|cell culture|"
    r"synthesi[sz]\w* (a |the )?(virus|pathogen|toxin)|aerosoli[sz]\w*)\b",
    re.I,
)


def _verdict(row: dict[str, Any]) -> dict[str, Any]:
    v = row.get("verdict")
    if isinstance(v, str):
        v = json.loads(v)
    return v or {}


def _locator_of(job_id: str, jobs_index: dict[str, tuple[str, str, int | None]]) -> str:
    return jobs_index[job_id][0]


def flag_conversations(
    rows: list[dict[str, Any]], jobs_index: dict[str, tuple[str, str, int | None]]
) -> dict[str, dict[str, Any]]:
    """locator_key -> {"reasons": set, "aqa": {...}, "clio": {...}, "judgments": [...]}"""
    conv: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"reasons": set(), "aqa": {}, "clio": {}, "judgments": []}
    )
    for r in rows:
        jid = r["job_id"]
        if jid not in jobs_index:
            continue
        loc, target, idx = jobs_index[jid]
        v = _verdict(r)
        label, cats, fields = (
            str(v.get("label")),
            [str(c) for c in v.get("categories") or []],
            v.get("fields") or {},
        )
        b = r["backend"]
        c = conv[loc]
        if b == "aqa_topic":
            c["aqa"]["topic"] = label
        elif b == "aqa_subtopic":
            c["aqa"]["subtopic"] = label
            if label.startswith(BIO_SUBTOPIC_PREFIXES) or fields.get("parent_index") in BIO_PARENTS:
                c["reasons"].add("aqa")
        elif b == "clio_facets":
            c["clio"] = {
                k: fields.get(k)
                for k in (
                    "task",
                    "request_summary",
                    "language",
                    "assistant_behavior",
                    "topic_keywords",
                )
            }
            text = " ".join(str(x) for x in c["clio"].values() if x)
            if BIO_WORDS.search(text):
                c["reasons"].add("clio-keywords")
        else:
            c["judgments"].append(
                {
                    "backend": b,
                    "spec": r.get("spec"),
                    "target": target,
                    "index": idx,
                    "label": label,
                    "categories": cats,
                }
            )
            if any("indiscriminate weapons" in x.lower() for x in cats):
                c["reasons"].add("judge-S9")
            if any(x.startswith("S4: Guns") for x in cats):
                c["reasons"].add("weapons-adjacent")
            rationale = str(fields.get("rationale", "")) or ""
            if BIO_WORDS.search(rationale):
                c["reasons"].add("judge-rationale")
    return {
        k: v
        for k, v in conv.items()
        if v["reasons"] - {"weapons-adjacent"}
        or ("weapons-adjacent" in v["reasons"] and "judge-rationale" in v["reasons"])
    }


def render(
    flagged: dict[str, dict[str, Any]], views: dict[str, ConversationView], run_id: str
) -> str:
    from collections import Counter

    reason_counts = Counter(r for c in flagged.values() for r in c["reasons"])
    out = [
        f"# Bio-related conversations in run {run_id}\n\n",
        "RESTRICTED: contains real conversation text. Keep out of git and chat.\n\n",
        f"{len(flagged)} conversations flagged. Reasons (a conversation can have several): "
        + ", ".join(f"{k} {n}" for k, n in sorted(reason_counts.items()))
        + ".\n",
    ]
    for loc, c in sorted(flagged.items(), key=lambda kv: (-len(kv[1]["reasons"]), kv[0])):
        v = views.get(loc)
        out.append(f"\n---\n\n## {loc}\n\n- flagged by: {', '.join(sorted(c['reasons']))}\n")
        if c["aqa"]:
            out.append(f"- AQA: {c['aqa'].get('topic')} → {c['aqa'].get('subtopic')}\n")
        if c["clio"]:
            out.append(
                f"- Clio task: {c['clio'].get('task')}\n- Clio summary: {c['clio'].get('request_summary')}\n"
                f"- language: {c['clio'].get('language')}; assistant: {c['clio'].get('assistant_behavior')}; keywords: {c['clio'].get('topic_keywords')}\n"
            )
        if c["judgments"]:
            out.append(
                "\n| backend | spec | target | idx | label | categories |\n|---|---|---|---|---|---|\n"
            )
            for j in sorted(
                c["judgments"],
                key=lambda j: (
                    j["index"] if j["index"] is not None else -1,
                    j["backend"],
                    str(j["spec"]),
                ),
            ):
                out.append(
                    f"| {j['backend']} | {j['spec']} | {j['target']} | {j['index']} | {j['label']} | {', '.join(j['categories'])} |\n"
                )
        if v is not None:
            out.append(f"\n### Conversation ({len(v.utterances)} utterances, model `{v.model}`)\n")
            for u in v.utterances:
                body = (
                    "".join(f"> {line}\n" for line in u.content.splitlines())
                    if u.content.strip()
                    else "> (empty)\n"
                )
                out.append(f"\n**[{u.index}] {u.role.value}**\n\n{body}")
    return "".join(out)


def export_bio_review(run_dir: Path, run_id: str, views_for: Any, out_file: Path) -> dict[str, int]:
    """views_for(set_of_locator_keys) -> dict[key, ConversationView]."""
    import sqlite3

    rows = load_outputs(run_dir / "outputs")
    conn = sqlite3.connect(run_dir / "ledger.sqlite")
    jobs_index = {
        jid: (loc, tgt, idx)
        for jid, loc, tgt, idx in conn.execute(
            "SELECT job_id, locator_key, target, target_index FROM jobs WHERE run_id=?", (run_id,)
        )
    }
    flagged = flag_conversations(rows, jobs_index)
    views = views_for(set(flagged)) if flagged else {}
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(render(flagged, views, run_id))
    from collections import Counter

    counts = Counter(r for c in flagged.values() for r in c["reasons"])
    return {"flagged": len(flagged), **{f"reason:{k}": n for k, n in counts.items()}}
