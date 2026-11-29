"""Path confinement for asymmetric-battle inputs and outputs."""

from __future__ import annotations

import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


class UnsafePathError(ValueError):
    """Raised when a path escapes the directories this package may use."""


def _allowed_roots(extra_roots: tuple[Path, ...] = ()) -> tuple[Path, ...]:
    return (ROOT.resolve(), *(root.resolve() for root in extra_roots))


def confined_path(path: str | Path, *, extra_roots: tuple[Path, ...] = ()) -> Path:
    """Resolve ``path`` (relative paths are taken from the repository root) and
    refuse it unless it lies inside the repository or one of ``extra_roots``."""
    candidate = Path(path)
    resolved = (candidate if candidate.is_absolute() else ROOT / candidate).resolve()
    if not any(resolved.is_relative_to(root) for root in _allowed_roots(extra_roots)):
        raise UnsafePathError(f"path is outside the allowed directories: {path}")
    return resolved


def repo_file(path: str | Path) -> Path:
    """A committed input file inside the repository."""
    resolved = confined_path(path)
    if not resolved.is_file():
        raise UnsafePathError(f"input must be a file inside the repository: {path}")
    return resolved


def repo_dir(path: str | Path) -> Path:
    """A committed input directory inside the repository."""
    resolved = confined_path(path)
    if not resolved.is_dir():
        raise UnsafePathError(f"input must be a directory inside the repository: {path}")
    return resolved


def output_dir(path: str | Path) -> Path:
    """An output directory inside the repository or the system temp directory."""
    return confined_path(path, extra_roots=(Path(tempfile.gettempdir()),))


def repo_relative(path: Path) -> str:
    return str(path.resolve().relative_to(ROOT.resolve()))
