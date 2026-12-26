#!/usr/bin/env python3
"""Rebuild config/canon_l1_character_index.json from a CanonRec checkout.

Usage:
    python scripts/build_canon_l1_index.py --canon ../CanonRec --revision <commit>
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404 - fixed git argv; no shell or eval.
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
INDEX_PATH = ROOT / "config" / "canon_l1_character_index.json"
FIELDS = {
    "entity_id": "entity_id",
    "name": "name",
    "display_name": "display_name",
    "role": "role",
    "division": "division",
    "certainty": "certainty",
    "record_status": "status",
}


def git(canon: Path, *args: str) -> str:
    """Return the output of a git command run inside the CanonRec checkout."""
    return subprocess.run(  # nosec B603 B607
        ["git", *args], check=True, capture_output=True, text=True, cwd=canon
    ).stdout


def front_matter(text: str) -> Dict[str, str]:
    """Read the quoted top-level fields of a canon record."""
    parts = text.split("---", 2)
    block = parts[1] if len(parts) == 3 else ""
    return dict(re.findall(r'^([a-z_]+): "([^"\n]*)"$', block, re.MULTILINE))


def index_row(canon: Path, tree_line: str) -> Dict[str, str]:
    """Describe one character record at the pinned revision."""
    meta, path = tree_line.split("\t")
    blob = meta.split()[2]
    record = front_matter(git(canon, "cat-file", "blob", blob))
    missing = sorted(source for source in FIELDS.values() if source not in record)
    if missing:
        raise ValueError(f"{path} lacks {', '.join(missing)}")
    row = {target: record[source] for target, source in FIELDS.items()}
    return {**row, "canonrec_path": path, "git_blob_sha1": blob}


def build(index: Dict[str, Any], canon: Path, revision: str) -> Dict[str, Any]:
    """Return the index with its characters read from one CanonRec commit."""
    commit = git(canon, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}").strip()
    source = index["authority"]["source_dir"]
    lines: List[str] = git(canon, "ls-tree", "-r", commit, "--", f"{source}/").splitlines()
    characters = [index_row(canon, line) for line in sorted(lines, key=lambda x: x.split("\t")[1])]
    if not characters:
        raise ValueError("No character records found in the CanonRec checkout")
    return {
        **index,
        "authority": {**index["authority"], "revision": commit},
        "count": len(characters),
        "characters": characters,
    }


def main() -> None:
    """Rewrite the index in place."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--canon", type=Path, required=True, help="CanonRec checkout")
    parser.add_argument("--revision", required=True, help="CanonRec commit to pin")
    args = parser.parse_args()
    index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    updated = build(index, args.canon, args.revision)
    INDEX_PATH.write_text(json.dumps(updated, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Indexed {updated['count']} characters at {updated['authority']['revision'][:7]}.")


if __name__ == "__main__":
    main()
