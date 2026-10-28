"""Policy/spec files: YAML frontmatter + body. Pinned specs carry a sha256 of the body."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from ..ids import sha256_hex


class Spec(BaseModel):
    spec_key: str
    status: str  # draft | pinned
    source: str = ""
    source_url: str = ""
    source_version: str = ""
    sha256: str | None = None
    adaptation_notes: str = ""
    labels: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    body: str = ""
    path: str = ""

    def body_hash(self) -> str:
        return sha256_hex(self.body.strip())

    def is_pinned(self) -> bool:
        return self.status == "pinned" and self.sha256 == self.body_hash()


def parse_spec(path: Path) -> Spec:
    text = path.read_text()
    if not text.startswith("---\n"):
        raise ValueError(f"{path}: missing frontmatter")
    _, fm, body = text.split("---\n", 2)
    meta = yaml.safe_load(fm) or {}
    if (
        isinstance(meta.get("adaptation_notes"), str) is False
        and meta.get("adaptation_notes") is not None
    ):
        meta["adaptation_notes"] = str(meta["adaptation_notes"])
    return Spec(**meta, body=body, path=str(path))


def load_specs(policies_dir: Path) -> dict[str, Spec]:
    specs: dict[str, Spec] = {}
    for p in sorted(policies_dir.glob("*.md")):
        if p.name == "README.md":
            continue
        s = parse_spec(p)
        if s.spec_key in specs and specs[s.spec_key].is_pinned():
            continue  # a pinned file wins over a draft with the same key
        specs[s.spec_key] = s
    return specs


def pin_spec(path: Path) -> Path:
    """Write a pinned copy next to the draft: status=pinned, sha256 of body, '.draft' removed from name."""
    s = parse_spec(path)
    if "TODO" in s.body:
        raise ValueError(f"{path}: body still contains TODO; paste the published text first")
    text = path.read_text()
    _, fm, body = text.split("---\n", 2)
    meta = yaml.safe_load(fm) or {}
    meta["status"] = "pinned"
    meta["sha256"] = s.body_hash()
    out = path.with_name(path.name.replace(".draft", ""))
    out.write_text(
        "---\n" + yaml.safe_dump(meta, sort_keys=False, allow_unicode=True) + "---\n" + body
    )
    return out
