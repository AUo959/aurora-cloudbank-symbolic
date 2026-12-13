"""Read-only lookup of committed canon for Aurora's conversation.

The library is a copy of CanonRec at one pinned commit, made by
``deploy/aurora-home/stage.sh``. Names are resolved by ORIONCORE's L1 path
(``aurora_l1``, copied beside it); other questions use a plain word search.
This retrieves text. It decides nothing, so it is not an ACE determination.
"""

from __future__ import annotations

import math
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

AURORA_RECORD = "canon/AURORA.md"
COMMIT_FILE = "COMMIT"
MAX_PHRASE_WORDS = 5
MIN_NAME_LENGTH = 4
EXCERPT_CHARS = 1500
UNSETTLED = ("staging", "reference_sources", "draft")
UNSETTLED_WEIGHT = 0.6
_WORD = re.compile(r"[a-z0-9]+")
_CERTAINTY = re.compile(r'^certainty:\s*"?([A-Z_]+)"?\s*$', re.MULTILINE)
STOPWORDS = frozenset(
    "a about an and are as at be been but by can could did do does for from had has have he her him his how i if in is "
    "it its me my of on or our she should so tell than that the their them then there these they this to up us was we "
    "were what when where which who why will with would you your".split()
)


@dataclass(frozen=True)
class Excerpt:
    """A piece of canon and where it came from."""

    path: str
    heading: str
    standing: str
    text: str


def words(text: str) -> List[str]:
    """Return the searchable words of a text."""
    return [word for word in _WORD.findall(text.lower()) if word not in STOPWORDS]


def phrases(text: str) -> Iterable[str]:
    """Yield every run of up to five words."""
    tokens = re.findall(r"[\w.'-]+", text)
    for size in range(1, MAX_PHRASE_WORDS + 1):
        for start in range(len(tokens) - size + 1):
            yield " ".join(tokens[start:start + size])


def standing_of(path: str, text: str) -> str:
    """Say how settled a source is, using only its own label and location."""
    if any(mark in path.lower() for mark in UNSETTLED):
        return "NOT SETTLED CANON (staging, draft or reference source)"
    match = _CERTAINTY.search(text[:4000])
    return match.group(1) if match else "untagged"


def split_sections(path: str, text: str) -> List[Excerpt]:
    """Split a markdown file at its headings."""
    standing = standing_of(path, text)
    sections = []
    for part in re.split(r"(?m)^(?=#{1,4} )", text):
        body = part.strip()
        if body:
            sections.append(Excerpt(path, body.splitlines()[0].lstrip("# ").strip(), standing, body[:EXCERPT_CHARS]))
    return sections


def split_data(path: str, text: str) -> List[Excerpt]:
    """Cut a data file into pieces that break between lines."""
    pieces, current = [], ""
    for line in text.splitlines(keepends=True):
        if current and len(current) + len(line) > EXCERPT_CHARS:
            pieces.append(current)
            current = ""
        current += line[:EXCERPT_CHARS]
    standing = standing_of(path, "")
    standing = "data file; any certainty label is in the text" if standing == "untagged" else standing
    return [Excerpt(path, f"part {number}", standing, piece) for number, piece in enumerate([*pieces, current], 1)]


class CanonLibrary:
    """Searches one pinned copy of CanonRec."""

    def __init__(self, root: Path) -> None:
        """Index the copy at *root*, failing if Aurora's own record is missing."""
        self.root = Path(root)
        self.commit = (self.root / COMMIT_FILE).read_text(encoding="utf-8").strip()
        self.aurora_record = (self.root / AURORA_RECORD).read_text(encoding="utf-8")
        files = [self.root / "DRIFT_LOG.md", *sorted((self.root / "canon").rglob("*"))]
        self._sections = [section for path in files for section in self._read(path)]
        self._counts = [Counter(words(f"{section.heading} {section.text}")) for section in self._sections]
        self._spread = Counter(word for counts in self._counts for word in counts)
        self._entries, self._normalize = self._load_l1()

    def _read(self, path: Path) -> List[Excerpt]:
        """Split one canon file into searchable sections."""
        split = {".md": split_sections, ".json": split_data, ".yaml": split_data, ".yml": split_data}.get(path.suffix)
        if split is None or not path.is_file():
            return []
        return split(path.relative_to(self.root).as_posix(), path.read_text(encoding="utf-8"))

    def _load_l1(self) -> Any:
        """Load the L1 name index from the copied ORIONCORE module."""
        if str(self.root) not in sys.path:
            sys.path.insert(0, str(self.root))
        from aurora_l1.index import build_l1_index, normalize

        return build_l1_index(self.root), normalize

    def named(self, question: str) -> List[Excerpt]:
        """Return the L1 records whose name or alias appears in the question."""
        keys = {key for key in map(self._normalize, phrases(question)) if len(key) >= MIN_NAME_LENGTH}
        found = [entry for entry in self._entries if entry.names & keys and entry.source_path != AURORA_RECORD]
        return [self._entry_excerpt(entry) for entry in found]

    def _entry_excerpt(self, entry: Any) -> Excerpt:
        """Turn one resolved L1 entry into an excerpt."""
        facts = "; ".join(f"{key}: {value}" for key, value in entry.facts.items())
        path = self.root / entry.source_path
        body = path.read_text(encoding="utf-8") if path.suffix == ".md" else ""
        text = f"{entry.ref} {entry.display_name}. {facts}\n{body}"[: EXCERPT_CHARS * 2]
        return Excerpt(entry.source_path, entry.display_name, entry.certainty or entry.certainty_basis, text)

    def search(self, question: str, limit: int = 7) -> List[Excerpt]:
        """Return the sections that best match the question's words."""
        terms = set(words(question))
        total = len(self._sections)
        scored = []
        for index, counts in enumerate(self._counts):
            hits = [term for term in terms if term in counts]
            if hits:
                length = 1 + math.log(1 + sum(counts.values()))
                score = sum(math.log(1 + total / self._spread[term]) * (1 + math.log(counts[term])) for term in hits)
                weight = UNSETTLED_WEIGHT if self._sections[index].standing.startswith("NOT SETTLED") else 1.0
                scored.append((weight * score / length, -index))
        return [self._sections[-index] for _, index in sorted(scored, reverse=True)[:limit]]

    def look_up(self, question: str) -> List[Excerpt]:
        """Return named L1 records first, then the best matching sections."""
        named = self.named(question)[:4]
        seen = {excerpt.path for excerpt in named} | {AURORA_RECORD}
        return named + [excerpt for excerpt in self.search(question) if excerpt.path not in seen]


def sources(excerpts: Iterable[Excerpt]) -> List[str]:
    """Return each excerpt's path once, in order."""
    return list(dict.fromkeys(excerpt.path for excerpt in excerpts))


def open_library(root: Optional[str]) -> Optional[CanonLibrary]:
    """Open the library when a path is configured."""
    return CanonLibrary(Path(root)) if root else None


def describe(excerpts: Iterable[Excerpt]) -> List[Dict[str, str]]:
    """Return excerpts in the form given to the model."""
    return [{"source": e.path, "section": e.heading, "standing": e.standing, "text": e.text} for e in excerpts]
