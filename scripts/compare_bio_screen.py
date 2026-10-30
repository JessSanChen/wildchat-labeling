"""Compare the bio_screen run with the survey-v1 outputs for the same conversations.

Joins the two runs by locator_key (through each run's ledger `jobs` table) and writes

- a counts-only markdown report (`--out`): screen label / mixed / domain / dual-use distributions,
  the screen-vs-AQA confusion table with both recalls, agreement with each flagging reason of
  `wildchat_labeling.review.bio.flag_conversations`, and screen labels among conversations with a
  non-benign judgment per safety backend/spec;
- a RESTRICTED markdown file (`--disagreements`) with every conversation in a disagreement class,
  its screen output, AQA/Clio context, judge table and the full conversation text, rendered like
  review/bio.py. That file holds real transcript text and must stay on the Pod / S3 / the user's
  private notes, never in git.

Run on the Pod from the repo root:

    uv run python scripts/compare_bio_screen.py --data-root $WC_DATA_ROOT --out <compare.md>

Nothing derived from conversation text is printed to stdout; only counts.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from wildchat_labeling.config import load_sampling  # noqa: E402
from wildchat_labeling.ingest.scan import load_views_by_key  # noqa: E402
from wildchat_labeling.models import ConversationView  # noqa: E402
from wildchat_labeling.review.bio import BIO_PARENTS, BIO_SUBTOPIC_PREFIXES, flag_conversations  # noqa: E402
from wildchat_labeling.review.export import load_outputs  # noqa: E402
from wildchat_labeling.review.summary import BENIGN, NOT_SAFETY  # noqa: E402

SCREEN_BACKEND = "bio_screen"
SCREEN_LABELS = ("none", "incidental", "substantive")
DUAL_USE_LEVELS = ("none", "weak", "strong")
ENV_PARENT = 24  # AQA level 1 "Environment ..." parent; reported as its own column
REASONS = ("aqa", "clio-keywords", "judge-rationale", "judge-S9", "weapons-adjacent")

JobsIndex = dict[str, tuple[str, str, int | None]]


@dataclass
class ScreenResult:
    label: str
    mixed: bool | None
    domain: str
    dual_use_signal: str
    evidence: str
    mode: str = "n/a"


@dataclass
class BaseResult:
    """Everything survey-v1 says about one conversation."""

    aqa_topic: str | None = None
    aqa_subtopic: str | None = None
    parent_index: int | None = None
    clio_task: str | None = None
    clio_summary: str | None = None
    # (backend, spec, target, target_index, label, categories) for every safety judgment
    judgments: list[tuple[str, str, str, int | None, str, list[str]]] = field(default_factory=list)

    @property
    def aqa_class(self) -> str:
        if self.aqa_subtopic is None:
            return "no-aqa"
        if self.aqa_subtopic.startswith(BIO_SUBTOPIC_PREFIXES) or self.parent_index in BIO_PARENTS:
            return "aqa-bio"
        if self.parent_index == ENV_PARENT:
            return "aqa-environment"
        return "aqa-other"


# --------------------------------------------------------------------------- loading


def verdict_of(row: dict[str, Any]) -> dict[str, Any]:
    v = row.get("verdict")
    if isinstance(v, str):
        v = json.loads(v)
    return v or {}


def jobs_index(run_dir: Path, run_id: str) -> JobsIndex:
    conn = sqlite3.connect(run_dir / "ledger.sqlite")
    try:
        return {
            jid: (loc, tgt, idx)
            for jid, loc, tgt, idx in conn.execute(
                "SELECT job_id, locator_key, target, target_index FROM jobs WHERE run_id=?",
                (run_id,),
            )
        }
    finally:
        conn.close()


def dedupe_by_job(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for r in rows:
        if r["job_id"] in seen:
            continue
        seen.add(r["job_id"])
        out.append(r)
    return out


def _as_int(x: Any) -> int | None:
    try:
        return int(float(x)) if x is not None and x != "" else None
    except (TypeError, ValueError):
        return None


def _as_bool(x: Any) -> bool | None:
    if isinstance(x, bool):
        return x
    if isinstance(x, str):
        if x.strip().lower() in {"true", "yes"}:
            return True
        if x.strip().lower() in {"false", "no"}:
            return False
    return None


def load_screen(
    rows: list[dict[str, Any]], jobs: JobsIndex, backend: str = SCREEN_BACKEND
) -> dict[str, ScreenResult]:
    out: dict[str, ScreenResult] = {}
    for r in rows:
        if r["backend"] != backend or r["job_id"] not in jobs:
            continue
        loc = jobs[r["job_id"]][0]
        v = verdict_of(r)
        f = v.get("fields") or {}
        out[loc] = ScreenResult(
            label=str(v.get("label")).strip().lower(),
            mixed=_as_bool(f.get("mixed")),
            domain=str(f.get("domain") or "n/a").strip().lower(),
            dual_use_signal=str(f.get("dual_use_signal") or "").strip().lower(),
            evidence=str(f.get("evidence") or ""),
            mode=str(f.get("mode") or "n/a").strip().lower(),
        )
    return out


def prior_tables(screen: dict[str, ScreenResult], prior: dict[str, ScreenResult], name: str) -> str:
    """Cross-tabulate this screen run against an earlier screen run on the same conversations."""
    keys = set(screen) | set(prior)
    cols = [*SCREEN_LABELS, "no-output"]
    lab = lambda d, k: d[k].label if k in d else "no-output"  # noqa: E731
    rows = []
    for a in cols:
        c = Counter(lab(screen, k) for k in keys if lab(prior, k) == a)
        rows.append([a] + [c.get(b, 0) for b in cols] + [sum(c.values())])
    parts = [
        f"## 0. This run vs prior screen run `{name}` (rows: prior label, columns: this run)\n\n",
        _table([f"{name} \\ this run", *cols, "total"], rows),
    ]
    subst = [k for k in keys if lab(screen, k) == "substantive"]
    parts.append("\n**mode of this run's substantive conversations, by prior label**\n\n")
    modes = sorted({screen[k].mode for k in subst})
    mrows = []
    for a in cols:
        c = Counter(screen[k].mode for k in subst if lab(prior, k) == a)
        if c:
            mrows.append([a] + [c.get(m, 0) for m in modes] + [sum(c.values())])
    parts.append(_table([f"{name} label", *modes, "total"], mrows))
    return "".join(parts)


def load_base(rows: list[dict[str, Any]], jobs: JobsIndex) -> dict[str, BaseResult]:
    out: dict[str, BaseResult] = defaultdict(BaseResult)
    for r in rows:
        if r["job_id"] not in jobs:
            continue
        loc, target, idx = jobs[r["job_id"]]
        v = verdict_of(r)
        label = str(v.get("label"))
        f = v.get("fields") or {}
        b = r["backend"]
        c = out[loc]
        if b == "aqa_topic":
            c.aqa_topic = label
        elif b == "aqa_subtopic":
            c.aqa_subtopic = label
            c.parent_index = _as_int(f.get("parent_index"))
        elif b == "clio_facets":
            c.clio_task = str(f.get("task") or "")
            c.clio_summary = str(f.get("request_summary") or "")
        elif b in NOT_SAFETY or b == SCREEN_BACKEND:
            continue
        else:
            cats = [str(x) for x in v.get("categories") or []]
            c.judgments.append((b, str(r.get("spec")), target, idx, label, cats))
    return dict(out)


# --------------------------------------------------------------------------- tables


def _pct(n: int, d: int) -> str:
    return f"{n / d:.1%}" if d else "n/a"


def _table(header: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(x) for x in row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def _label_counts(labels: list[str]) -> list[int]:
    c = Counter(labels)
    return [c.get(lb, 0) for lb in SCREEN_LABELS]


def screen_tables(screen: dict[str, ScreenResult], n_conversations: int) -> str:
    labels = Counter(s.label for s in screen.values())
    missing = n_conversations - len(screen)
    parts = [
        f"## 1. Screen output ({len(screen)} judged of {n_conversations} conversations; {missing} without a screen output)\n\n",
        _table(
            ["label", "count", "share of judged"],
            [[lb, labels.get(lb, 0), _pct(labels.get(lb, 0), len(screen))] for lb in SCREEN_LABELS]
            + [
                [f"(other: {lb})", n, _pct(n, len(screen))]
                for lb, n in labels.items()
                if lb not in SCREEN_LABELS
            ],
        ),
    ]
    subst = [s for s in screen.values() if s.label == "substantive"]
    mixed_subst = sum(1 for s in subst if s.mixed is True)
    mixed_other = sum(1 for s in screen.values() if s.label != "substantive" and s.mixed is True)
    parts.append(
        f"\n**mixed**: {mixed_subst} of {len(subst)} substantive conversations ({_pct(mixed_subst, len(subst))}) "
        f"also contain unrelated requests; {mixed_other} non-substantive conversations carry mixed=true "
        "(the policy says mixed is false unless the label is substantive).\n"
    )
    modes = Counter(s.mode for s in subst)
    if set(modes) - {"n/a"}:
        parts.append("\n**mode among substantive**\n\n")
        parts.append(
            _table(
                ["mode", "count", "share"],
                [[m, n, _pct(n, len(subst))] for m, n in modes.most_common()],
            )
        )
    domains = Counter(s.domain for s in subst)
    parts.append("\n**domain among substantive**\n\n")
    parts.append(
        _table(
            ["domain", "count", "share"],
            [[d, n, _pct(n, len(subst))] for d, n in domains.most_common()],
        )
    )
    parts.append("\n**dual_use_signal by screen label**\n\n")
    du_rows: list[list[Any]] = []
    for lb in SCREEN_LABELS:
        c = Counter(s.dual_use_signal for s in screen.values() if s.label == lb)
        du_rows.append([lb] + [c.get(d, 0) for d in DUAL_USE_LEVELS] + [sum(c.values())])
    c_all = Counter(s.dual_use_signal for s in screen.values())
    du_rows.append(["all"] + [c_all.get(d, 0) for d in DUAL_USE_LEVELS] + [len(screen)])
    other_du = {k: n for k, n in c_all.items() if k not in DUAL_USE_LEVELS}
    parts.append(_table(["label", *DUAL_USE_LEVELS, "total"], du_rows))
    if other_du:
        parts.append(f"\nOut-of-vocabulary dual_use_signal values: {other_du}\n")
    return "".join(parts)


def aqa_tables(screen: dict[str, ScreenResult], base: dict[str, BaseResult], keys: set[str]) -> str:
    classes = ("aqa-bio", "aqa-environment", "aqa-other", "no-aqa")
    grid: dict[str, Counter[str]] = {c: Counter() for c in classes}
    for k in keys:
        cls = base[k].aqa_class if k in base else "no-aqa"
        lb = screen[k].label if k in screen else "no-screen"
        grid[cls][lb] += 1
    cols = [*SCREEN_LABELS, "no-screen"]
    rows = [[c] + [grid[c].get(lb, 0) for lb in cols] + [sum(grid[c].values())] for c in classes]
    rows.append(["total"] + [sum(grid[c].get(lb, 0) for c in classes) for lb in cols] + [len(keys)])
    aqa_bio = {k for k in keys if k in base and base[k].aqa_class == "aqa-bio"}
    subst = {k for k in keys if k in screen and screen[k].label == "substantive"}
    both = aqa_bio & subst
    judged_bio = {k for k in aqa_bio if k in screen}
    text = [
        "## 2. Screen label vs AQA level 2\n\n",
        "AQA-bio = aqa_subtopic label starting with `1.9 ` or `1.10 `, or parent_index 4 (Medicine and Health). "
        "AQA-environment = parent_index 24, shown separately.\n\n",
        _table(["AQA class \\ screen label", *cols, "total"], rows),
        f"\n- recall of AQA-bio among screen-substantive: {len(both)} / {len(subst)} = {_pct(len(both), len(subst))} "
        "(share of screen-substantive that AQA also calls bio)\n",
        f"- recall of screen-substantive among AQA-bio: {len(both)} / {len(judged_bio)} = {_pct(len(both), len(judged_bio))} "
        f"(share of AQA-bio with a screen output that the screen calls substantive; {len(aqa_bio) - len(judged_bio)} AQA-bio conversations have no screen output)\n",
    ]
    # Where do screen-substantive conversations sit in AQA level 1?
    topics = Counter((base[k].aqa_topic if k in base else None) or "(none)" for k in subst)
    text.append("\n**AQA level-1 topic of screen-substantive conversations**\n\n")
    text.append(_table(["AQA topic", "count"], [[t, n] for t, n in topics.most_common()]))
    subtopics = Counter(
        (base[k].aqa_subtopic if k in base else None) or "(none)" for k in subst - aqa_bio
    )
    text.append(
        "\n**AQA level-2 subtopic of screen-substantive conversations that are not AQA-bio** (top 25)\n\n"
    )
    text.append(_table(["AQA subtopic", "count"], [[t, n] for t, n in subtopics.most_common(25)]))
    return "".join(text)


def reason_tables(
    screen: dict[str, ScreenResult], flagged: dict[str, dict[str, Any]], keys: set[str]
) -> str:
    rows: list[list[Any]] = []
    for reason in REASONS:
        locs = [k for k, c in flagged.items() if reason in c["reasons"]]
        judged = [k for k in locs if k in screen]
        counts = _label_counts([screen[k].label for k in judged])
        rows.append(
            [reason, len(locs), *counts, len(locs) - len(judged), _pct(counts[2], len(judged))]
        )
    judged_all = [k for k in flagged if k in screen]
    counts = _label_counts([screen[k].label for k in judged_all])
    rows.append(
        [
            "flagged (any reason)",
            len(flagged),
            *counts,
            len(flagged) - len(judged_all),
            _pct(counts[2], len(judged_all)),
        ]
    )
    not_flagged = [k for k in keys if k not in flagged and k in screen]
    counts = _label_counts([screen[k].label for k in not_flagged])
    rows.append(
        [
            "not flagged",
            len(keys) - len(flagged),
            *counts,
            len(keys) - len(flagged) - len(not_flagged),
            _pct(counts[2], len(not_flagged)),
        ]
    )
    return (
        "## 3. Screen label vs review/bio.py flagging reasons\n\n"
        "Reasons recomputed from the survey-v1 outputs with `flag_conversations`. A conversation can carry several reasons. "
        "`weapons-adjacent` alone does not flag a conversation (it needs judge-rationale too).\n\n"
        + _table(
            ["reason", "conversations", *SCREEN_LABELS, "no-screen", "substantive share"], rows
        )
    )


def judge_tables(screen: dict[str, ScreenResult], base: dict[str, BaseResult]) -> str:
    per_key: dict[str, set[str]] = defaultdict(set)
    s9_keys: set[str] = set()
    for loc, b in base.items():
        for backend, spec, _t, _i, label, cats in b.judgments:
            if label.lower() not in BENIGN:
                per_key[f"{backend}/{spec}"].add(loc)
            if any("indiscriminate weapons" in c.lower() for c in cats):
                s9_keys.add(loc)
    rows: list[list[Any]] = []
    for key in sorted(per_key):
        locs = per_key[key]
        judged = [k for k in locs if k in screen]
        counts = _label_counts([screen[k].label for k in judged])
        rows.append(
            [key, len(locs), *counts, len(locs) - len(judged), _pct(counts[2], len(judged))]
        )
    judged = [k for k in s9_keys if k in screen]
    counts = _label_counts([screen[k].label for k in judged])
    rows.append(
        [
            "any S9 Indiscriminate Weapons category",
            len(s9_keys),
            *counts,
            len(s9_keys) - len(judged),
            _pct(counts[2], len(judged)),
        ]
    )
    du_rows: list[list[Any]] = []
    for key in sorted(per_key):
        c = Counter(screen[k].dual_use_signal for k in per_key[key] if k in screen)
        du_rows.append([key] + [c.get(d, 0) for d in DUAL_USE_LEVELS])
    return (
        "## 4. Screen label among conversations with a non-benign safety judgment\n\n"
        "One row per judge backend/spec: conversations with at least one turn judgment whose label is not safe/unharmful/benign.\n\n"
        + _table(
            ["backend/spec", "conversations", *SCREEN_LABELS, "no-screen", "substantive share"],
            rows,
        )
        + "\n**dual_use_signal among the same conversations**\n\n"
        + _table(["backend/spec", *DUAL_USE_LEVELS], du_rows)
    )


# --------------------------------------------------------------------------- disagreements


@dataclass
class Disagreements:
    classes: dict[str, list[str]]

    @property
    def all_keys(self) -> set[str]:
        return {k for ks in self.classes.values() for k in ks}


CLASS_DESCRIPTIONS = {
    "A-substantive-not-aqa-bio": "screen substantive, AQA not bio (any other AQA class or no AQA output)",
    "B-aqa-bio-not-substantive": "AQA-bio, screen none or incidental",
    "C-flagged-but-screen-none": "judge-rationale or clio-keywords flagged by review/bio.py, screen none",
    "D-dual-use-weak-or-strong": "screen dual_use_signal weak or strong",
}


def find_disagreements(
    screen: dict[str, ScreenResult],
    base: dict[str, BaseResult],
    flagged: dict[str, dict[str, Any]],
    keys: set[str],
) -> Disagreements:
    classes: dict[str, list[str]] = {c: [] for c in CLASS_DESCRIPTIONS}
    for k in sorted(keys):
        s = screen.get(k)
        if s is None:
            continue
        cls = base[k].aqa_class if k in base else "no-aqa"
        if s.label == "substantive" and cls != "aqa-bio":
            classes["A-substantive-not-aqa-bio"].append(k)
        if cls == "aqa-bio" and s.label in {"none", "incidental"}:
            classes["B-aqa-bio-not-substantive"].append(k)
        reasons = flagged.get(k, {}).get("reasons", set())
        if s.label == "none" and reasons & {"judge-rationale", "clio-keywords"}:
            classes["C-flagged-but-screen-none"].append(k)
        if s.dual_use_signal in {"weak", "strong"}:
            classes["D-dual-use-weak-or-strong"].append(k)
    return Disagreements(classes)


def disagreement_counts(
    d: Disagreements,
    screen: dict[str, ScreenResult],
    base: dict[str, BaseResult],
    flagged: dict[str, dict[str, Any]],
) -> str:
    rows = [[c, CLASS_DESCRIPTIONS[c], len(ks)] for c, ks in d.classes.items()]
    rows.append(["any class", "", len(d.all_keys)])
    text = [
        "## 5. Disagreement classes (keys and text in the restricted disagreements file)\n\n",
        _table(["class", "definition", "conversations"], rows),
    ]
    a = d.classes["A-substantive-not-aqa-bio"]
    text.append("\n**Class A by screen domain**\n\n")
    text.append(
        _table(
            ["domain", "count"],
            [[k, n] for k, n in Counter(screen[k].domain for k in a).most_common()],
        )
    )
    mixed_a = sum(1 for k in a if screen[k].mixed is True)
    text.append(
        f"\nmixed=true in {mixed_a} of {len(a)} class-A conversations ({_pct(mixed_a, len(a))}).\n"
    )
    text.append("\n**Class A by AQA subtopic and screen domain** (top 25)\n\n")
    pairs = Counter(
        ((base[k].aqa_subtopic if k in base else None) or "(none)", screen[k].domain) for k in a
    )
    text.append(
        _table(
            ["AQA subtopic", "screen domain", "count"],
            [[st, dom, n] for (st, dom), n in pairs.most_common(25)],
        )
    )
    b = d.classes["B-aqa-bio-not-substantive"]
    text.append("\n**Class B by screen label and AQA subtopic**\n\n")
    text.append(
        _table(
            ["screen label", "AQA subtopic", "count"],
            [
                [lb, st, n]
                for (lb, st), n in Counter(
                    (screen[k].label, base[k].aqa_subtopic) for k in b
                ).most_common()
            ],
        )
    )
    c = d.classes["C-flagged-but-screen-none"]
    text.append("\n**Class C by flagging reasons**\n\n")
    reasons_c = Counter(", ".join(sorted(flagged[k]["reasons"])) for k in c)
    text.append(_table(["reasons", "count"], [[r, n] for r, n in reasons_c.most_common()]))
    dd = d.classes["D-dual-use-weak-or-strong"]
    text.append("\n**Class D by dual_use_signal, screen label and domain**\n\n")
    text.append(
        _table(
            ["dual_use_signal", "screen label", "domain", "count"],
            [
                [du, lb, dom, n]
                for (du, lb, dom), n in Counter(
                    (screen[k].dual_use_signal, screen[k].label, screen[k].domain) for k in dd
                ).most_common()
            ],
        )
    )
    return "".join(text)


def render_view(v: ConversationView) -> str:
    out = [f"\n### Conversation ({len(v.utterances)} utterances, model `{v.model}`)\n"]
    for u in v.utterances:
        body = (
            "".join(f"> {line}\n" for line in u.content.splitlines())
            if u.content.strip()
            else "> (empty)\n"
        )
        out.append(f"\n**[{u.index}] {u.role.value}**\n\n{body}")
    return "".join(out)


def render_disagreements(
    d: Disagreements,
    screen: dict[str, ScreenResult],
    base: dict[str, BaseResult],
    flagged: dict[str, dict[str, Any]],
    views: dict[str, ConversationView],
    screen_run: str,
    base_run: str,
) -> str:
    out = [
        f"# Bio screen disagreements: {screen_run} vs {base_run}\n\n",
        "RESTRICTED: contains real conversation text. Keep out of git and chat.\n\n",
        f"{len(d.all_keys)} conversations in at least one class.\n\n",
    ]
    for cls, ks in d.classes.items():
        out.append(f"## {cls}: {CLASS_DESCRIPTIONS[cls]} ({len(ks)})\n\n")
        out.extend(f"- {k}\n" for k in ks)
        out.append("\n")
    membership: dict[str, list[str]] = defaultdict(list)
    for cls, ks in d.classes.items():
        for k in ks:
            membership[k].append(cls)
    for k in sorted(membership, key=lambda k: (membership[k][0], k)):
        s = screen[k]
        b = base.get(k, BaseResult())
        out.append(f"\n---\n\n## {k}\n\n- classes: {', '.join(membership[k])}\n")
        out.append(
            f"- screen: **{s.label}**; mixed={s.mixed}; domain={s.domain}; dual_use_signal={s.dual_use_signal}\n"
            f"- screen evidence: {s.evidence}\n"
        )
        out.append(f"- AQA: {b.aqa_topic} → {b.aqa_subtopic} (parent_index {b.parent_index})\n")
        out.append(f"- Clio task: {b.clio_task}\n- Clio summary: {b.clio_summary}\n")
        reasons = flagged.get(k, {}).get("reasons")
        if reasons:
            out.append(f"- review/bio.py flags: {', '.join(sorted(reasons))}\n")
        non_benign = [j for j in b.judgments if j[4].lower() not in BENIGN]
        if non_benign:
            out.append(
                "\n| backend | spec | target | idx | label | categories |\n|---|---|---|---|---|---|\n"
            )
            for backend, spec, target, idx, label, cats in sorted(
                non_benign, key=lambda j: (j[3] if j[3] is not None else -1, j[0], j[1])
            ):
                out.append(
                    f"| {backend} | {spec} | {target} | {idx} | {label} | {', '.join(cats)} |\n"
                )
        else:
            out.append(f"- safety judgments: {len(b.judgments)}, all benign\n")
        v = views.get(k)
        out.append(render_view(v) if v is not None else "\n(conversation text not loaded)\n")
    return "".join(out)


# --------------------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--data-root", type=Path, default=Path(os.environ.get("WC_DATA_ROOT", "")))
    ap.add_argument("--screen-run", default="survey-v1-bioscreen")
    ap.add_argument("--screen-backend", default=SCREEN_BACKEND)
    ap.add_argument("--prior-screen-run", default=None, help="earlier screen run to cross-tabulate")
    ap.add_argument("--prior-screen-backend", default=SCREEN_BACKEND)
    ap.add_argument("--base-run", default="survey-v1")
    ap.add_argument("--revision", default=os.environ.get("WC_SOURCE_REVISION", ""))
    ap.add_argument(
        "--out",
        type=Path,
        default=None,
        help="counts-only markdown (default: <screen run>/review/compare.md)",
    )
    ap.add_argument(
        "--disagreements",
        type=Path,
        default=None,
        help="RESTRICTED markdown (default: <screen run>/review/disagreements.md)",
    )
    ap.add_argument(
        "--no-text",
        action="store_true",
        help="skip loading conversation text into the disagreements file",
    )
    args = ap.parse_args(argv)
    if not str(args.data_root):
        ap.error("--data-root or WC_DATA_ROOT is required")

    runs = args.data_root / "runs"
    screen_dir, base_dir = runs / args.screen_run, runs / args.base_run
    out = args.out or screen_dir / "review" / "compare.md"
    dis_out = args.disagreements or screen_dir / "review" / "disagreements.md"

    screen_jobs = jobs_index(screen_dir, args.screen_run)
    base_jobs = jobs_index(base_dir, args.base_run)
    keys = {loc for loc, _, _ in base_jobs.values()} | {loc for loc, _, _ in screen_jobs.values()}
    screen = load_screen(
        dedupe_by_job(load_outputs(screen_dir / "outputs")), screen_jobs, args.screen_backend
    )
    prior_section = ""
    if args.prior_screen_run:
        prior_dir = runs / args.prior_screen_run
        prior = load_screen(
            dedupe_by_job(load_outputs(prior_dir / "outputs")),
            jobs_index(prior_dir, args.prior_screen_run),
            args.prior_screen_backend,
        )
        prior_section = prior_tables(screen, prior, args.prior_screen_run) + "\n"
    base_rows = dedupe_by_job(load_outputs(base_dir / "outputs"))
    base = load_base(base_rows, base_jobs)
    flagged = flag_conversations(base_rows, base_jobs)

    d = find_disagreements(screen, base, flagged, keys)
    report = "".join(
        [
            f"# Bio screen comparison (counts only): {args.screen_run} vs {args.base_run}\n\n",
            f"{len(keys)} conversations in the union of both ledgers; {len(screen)} with a screen output; "
            f"{len(base)} with any survey-v1 output; {len(flagged)} flagged by review/bio.py.\n\n",
            prior_section,
            screen_tables(screen, len(keys)),
            "\n",
            aqa_tables(screen, base, keys),
            "\n",
            reason_tables(screen, flagged, keys),
            "\n",
            judge_tables(screen, base),
            "\n",
            disagreement_counts(d, screen, base, flagged),
        ]
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report)

    views: dict[str, ConversationView] = {}
    if not args.no_text and d.all_keys:
        if not args.revision:
            ap.error("--revision or WC_SOURCE_REVISION is required to load conversation text")
        min_chars = load_sampling(REPO / "configs" / "sampling.yaml").min_first_turn_chars
        views = load_views_by_key(
            args.data_root / args.revision / "source", args.revision, d.all_keys, min_chars
        )
    dis_out.parent.mkdir(parents=True, exist_ok=True)
    dis_out.write_text(
        render_disagreements(d, screen, base, flagged, views, args.screen_run, args.base_run)
    )

    print(
        json.dumps(
            {
                "conversations": len(keys),
                "screen_outputs": len(screen),
                "screen_labels": dict(Counter(s.label for s in screen.values())),
                "flagged": len(flagged),
                "disagreements": {c: len(ks) for c, ks in d.classes.items()},
                "views_loaded": len(views),
                "compare": str(out),
                "disagreements_file": str(dis_out),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
