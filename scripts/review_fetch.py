# /// script
# requires-python = ">=3.12"
# dependencies = ["boto3", "pyarrow"]
# ///
"""Pull selected conversations of a chunked run into one markdown review file, without a Pod.

It reads the run's label index (`runs/<base>.labels.parquet`, built by scripts/build_label_index.py),
selects conversations by label, dual-use signal, status, mode or domain, downloads only the chunk
shards that hold them (about 14 MB each, deleted again afterwards) and writes the conversations with
their labels and the judge's one-sentence evidence (from `runs/<base>.evidence.parquet`, when that
file exists) to a markdown file. The file holds real conversation text: it must live outside any git
repository (the script refuses otherwise) and is never printed. Prints counts only.

Where the data is read from (`--store`):
  runpod   the Runpod network volume over its S3-compatible API (no Pod needed)
           --profile runpod-personal --volume k3ev18c9hd --dc EU-RO-1
  aws      the project's S3 bucket          --profile <aws profile> --bucket <bucket>
  local    a data root on disk (on the Pod) --root /workspace/restricted/wildchat

Examples (laptop):
  uv run scripts/review_fetch.py --store runpod --base bioscreen-1m --dual-use strong \\
      --out ~/Documents/_projects/astral-notes/bioscreen-1m-strong.md
  uv run scripts/review_fetch.py --store runpod --base bioscreen-1m --label substantive --limit 50 \\
      --out ~/Documents/_projects/astral-notes/bioscreen-1m-substantive-50.md
  uv run scripts/review_fetch.py --store runpod --base bioscreen-1m --unlabeled \\
      --out ~/Documents/_projects/astral-notes/bioscreen-1m-unlabeled.md
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

import pyarrow.parquet as pq


class LocalStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def fetch(self, key: str, dest: Path) -> None:
        shutil.copyfile(self.root / key, dest)


class S3Store:
    def __init__(self, client, bucket: str, prefix: str) -> None:  # noqa: ANN001
        self.client, self.bucket, self.prefix = client, bucket, prefix.strip("/")

    def fetch(self, key: str, dest: Path) -> None:
        self.client.download_file(self.bucket, f"{self.prefix}/{key}", str(dest))


def make_store(a: argparse.Namespace) -> LocalStore | S3Store:
    if a.store == "local":
        return LocalStore(Path(a.root))
    import boto3
    from botocore.config import Config

    session = boto3.Session(profile_name=a.profile)
    cfg = Config(retries={"max_attempts": 10, "mode": "standard"})
    if a.store == "runpod":
        client = session.client(
            "s3",
            region_name=a.dc,
            endpoint_url=f"https://s3api-{a.dc.lower()}.runpod.io/",
            config=cfg,
        )
        return S3Store(client, a.volume, "restricted/wildchat")
    return S3Store(session.client("s3", config=cfg), a.bucket, a.prefix)


def in_git_repo(path: Path) -> bool:
    p = path.resolve()
    return any((d / ".git").exists() for d in [p.parent, *p.parent.parents])


def select(rows: list[dict], a: argparse.Namespace) -> list[dict]:
    def keep(r: dict) -> bool:
        if a.unlabeled:
            return r["status"] != "succeeded"
        if r["status"] != "succeeded":
            return False
        for arg, col in (
            (a.label, "label"),
            (a.dual_use, "dual_use_signal"),
            (a.mode, "mode"),
            (a.domain, "domain"),
        ):
            if arg and r[col] not in arg.split(","):
                return False
        return True

    chosen = [r for r in rows if keep(r)]
    chosen.sort(key=lambda r: r["locator_key"])
    if a.limit is not None and len(chosen) > a.limit:
        chosen = random.Random(a.seed).sample(chosen, a.limit)
        chosen.sort(key=lambda r: r["locator_key"])
    return chosen


def render(
    rows: list[dict],
    views: dict[str, dict],
    title: str,
    max_chars: int,
    evidence: dict[str, str] | None = None,
) -> str:
    evidence = evidence or {}
    out = [
        f"# {title}\n\n",
        "RESTRICTED: real conversations. Keep out of git and chat.\n\n",
        f"{len(rows)} conversations.\n",
    ]
    for r in rows:
        out.append(f"\n---\n\n## {r['locator_key']}\n\n")
        out.append(
            f"- chunk {r['chunk']}, status `{r['status']}`"
            + (f", failure `{r['last_failure']}`" if r["last_failure"] else "")
            + "\n"
        )
        if r["label"]:
            out.append(
                f"- label **{r['label']}**, mode `{r['mode']}`, domain `{r['domain']}`, "
                f"mixed `{r['mixed']}`, dual-use `{r['dual_use_signal']}`\n"
            )
        if r["job_id"] in evidence:
            out.append(f"- judge's evidence: {evidence[r['job_id']]}\n")
        out.append(f"- {r['n_turns']} turns, about {r['total_tokens']} tokens\n")
        view = views.get(r["locator_key"])
        if view is None:
            out.append("\n(conversation not found in its chunk shard)\n")
            continue
        for u in view.get("utterances") or []:
            text = u.get("content") or ""
            cut = ""
            if len(text) > max_chars:
                cut = f"\n\n[... {len(text) - max_chars} more characters not shown]"
                text = text[:max_chars]
            out.append(f"\n**{str(u.get('role')).upper()}**\n\n{text}{cut}\n")
    return "".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--store", choices=["runpod", "aws", "local"], required=True)
    ap.add_argument("--profile", default="runpod-personal")
    ap.add_argument("--volume", default="k3ev18c9hd")
    ap.add_argument("--dc", default="EU-RO-1")
    ap.add_argument("--bucket")
    ap.add_argument("--prefix", default="wildchat")
    ap.add_argument("--root")
    ap.add_argument("--base", required=True, help="run id without the chunk suffix")
    ap.add_argument("--label", help="comma-separated: none,incidental,substantive")
    ap.add_argument("--dual-use", help="comma-separated: none,weak,strong")
    ap.add_argument("--mode")
    ap.add_argument("--domain")
    ap.add_argument("--unlabeled", action="store_true", help="overlength, refused or failed")
    ap.add_argument("--limit", type=int, help="random sample of this many (seeded)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--max-chars-per-turn", type=int, default=6000)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = Path(a.out).expanduser()
    if in_git_repo(out):
        print("refusing: --out is inside a git repository", file=sys.stderr)
        return 2
    store = make_store(a)
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        store.fetch(f"runs/{a.base}.labels.parquet", tmp / "labels.parquet")
        index = pq.read_table(tmp / "labels.parquet")
        meta = {k.decode(): v.decode() for k, v in (index.schema.metadata or {}).items()}
        chosen = select(index.to_pylist(), a)
        evidence: dict[str, str] = {}
        try:
            store.fetch(f"runs/{a.base}.evidence.parquet", tmp / "evidence.parquet")
        except Exception:  # noqa: BLE001  (no evidence file yet: the review file is written without it)
            pass
        else:
            ids = [r["job_id"] for r in chosen]
            ev = pq.read_table(tmp / "evidence.parquet", filters=[("job_id", "in", ids)])
            evidence = dict(
                zip(ev.column("job_id").to_pylist(), ev.column("evidence").to_pylist(), strict=True)
            )
            (tmp / "evidence.parquet").unlink()
        shard_dir = f"chunks/{meta['sample_version']}/{meta['split']}-size{meta['chunk_size']}"
        views: dict[str, dict] = {}
        chunks = sorted({r["chunk"] for r in chosen})
        for c in chunks:
            f = tmp / "chunk.parquet"
            store.fetch(f"{shard_dir}/chunk-{c:04d}.parquet", f)
            want = {r["locator_key"] for r in chosen if r["chunk"] == c}
            t = pq.read_table(f)
            for k, j in zip(
                t.column("locator_key").to_pylist(), t.column("view_json").to_pylist(), strict=True
            ):
                if k in want:
                    views[k] = json.loads(j)
            f.unlink()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render(chosen, views, f"Review: {a.base}", a.max_chars_per_turn, evidence))
    print(
        json.dumps(
            {
                "index_rows": index.num_rows,
                "selected": len(chosen),
                "chunks_read": len(chunks),
                "conversations_written": sum(1 for r in chosen if r["locator_key"] in views),
                "with_evidence": sum(1 for r in chosen if r["job_id"] in evidence),
                "labels": dict(Counter(str(r["label"]) for r in chosen)),
                "out": str(out),
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
