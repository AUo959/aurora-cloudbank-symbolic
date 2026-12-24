"""Content-addressed artifact registry for published ``.opaltool`` packages (#1304, Phase 4).

A registry holds packages that cleared every activation gate when they were
published, together with the evidence for that decision. Packages are stored by
the SHA-256 of their archive, so a stored blob can be checked against its name
on every read. A tool version is published once: publishing the same
``tool_id``/``version`` again with a different archive is refused (``OPR-R002``).

Storage is pluggable. ``DirectoryStorage`` keeps everything under one directory,
which can be a local path or a mounted network or object-store volume; another
backend only has to implement ``put``, ``get`` and ``names``. Choosing and paying
for a hosted backend is an owner decision, so none is wired in here.

Codes: ``OPR-R001`` activation refused, ``OPR-R002`` version already published
with another archive, ``OPR-R003`` not found, ``OPR-R004`` stored archive does not
match its digest, ``OPR-R005`` malformed registry record.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Protocol

from .tool_package import verify_opaltool_package
from .tool_trust import ActivationDecision

RECORD_VERSION = 1
_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
_NAME_PART_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class RegistryError(RuntimeError):
    """A registry operation was refused; ``code`` is the stable ``OPR-*`` code."""

    def __init__(self, code: str, message: str) -> None:
        """Keep the code next to the message."""
        super().__init__(f"{code} {message}")
        self.code = code


class Storage(Protocol):
    """The three operations a registry backend provides."""

    def put(self, name: str, data: bytes) -> None:
        """Store ``data`` under ``name`` atomically, replacing nothing that differs."""

    def get(self, name: str) -> bytes | None:
        """Return the bytes stored under ``name``, or ``None``."""

    def names(self, prefix: str) -> list[str]:
        """Return the stored names that start with ``prefix``."""


class DirectoryStorage:
    """A ``Storage`` backend that keeps each name as a file under one root directory."""

    def __init__(self, root: str | Path) -> None:
        """Use (and create) ``root``."""
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, name: str) -> Path:
        parts = name.split("/")
        if not parts or not all(_NAME_PART_RE.match(part) for part in parts):
            raise RegistryError("OPR-R005", f"unsafe storage name: {name!r}")
        return self.root.joinpath(*parts)

    def put(self, name: str, data: bytes) -> None:
        """Write through a temporary file and rename, so a reader never sees a partial file."""
        path = self._path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".partial-")
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(data)
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def get(self, name: str) -> bytes | None:
        """Return the file's bytes, or ``None`` when it does not exist."""
        path = self._path(name)
        return path.read_bytes() if path.is_file() else None

    def names(self, prefix: str) -> list[str]:
        """Return every stored name under ``prefix`` (a directory-like prefix ending in ``/``)."""
        base = self._path(prefix.rstrip("/"))
        if not base.is_dir():
            return []
        return sorted(
            path.relative_to(self.root).as_posix()
            for path in base.rglob("*")
            if path.is_file() and not path.name.startswith(".")
        )


@dataclass(frozen=True)
class PublishedArtifact:
    """One published package version and the evidence it was published with."""

    tool_id: str
    version: str
    archive_sha256: str
    publisher_id: str | None
    key_id: str | None
    published_at: str
    activation: Mapping[str, Any]
    clean_room_sha256: str

    def to_dict(self) -> dict[str, Any]:
        """Return the record as JSON-compatible data."""
        return {
            "record_version": RECORD_VERSION,
            "tool_id": self.tool_id,
            "version": self.version,
            "archive_sha256": self.archive_sha256,
            "publisher_id": self.publisher_id,
            "key_id": self.key_id,
            "published_at": self.published_at,
            "activation": dict(self.activation),
            "clean_room_sha256": self.clean_room_sha256,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "PublishedArtifact":
        """Load a record, refusing one that is not the expected shape."""
        fields = ("tool_id", "version", "archive_sha256", "published_at", "activation", "clean_room_sha256")
        if not isinstance(data, Mapping) or data.get("record_version") != RECORD_VERSION:
            raise RegistryError("OPR-R005", "registry record has the wrong version")
        if any(field not in data for field in fields) or not _DIGEST_RE.match(str(data["archive_sha256"])):
            raise RegistryError("OPR-R005", "registry record is missing fields or has a bad digest")
        return cls(
            tool_id=data["tool_id"],
            version=data["version"],
            archive_sha256=data["archive_sha256"],
            publisher_id=data.get("publisher_id"),
            key_id=data.get("key_id"),
            published_at=data["published_at"],
            activation=data["activation"],
            clean_room_sha256=data["clean_room_sha256"],
        )


def _json(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _blob_name(digest: str) -> str:
    return f"blobs/sha256/{digest}.opaltool"


def _record_name(tool_id: str, version: str) -> str:
    return f"index/{tool_id}/{version}.json"


class ArtifactRegistry:
    """Publish, look up and fetch packages kept in a ``Storage`` backend."""

    def __init__(self, storage: Storage) -> None:
        """Use ``storage`` for blobs, evidence and the index."""
        self.storage = storage

    def publish(
        self, path: str | Path, decision: ActivationDecision, clean_room: Mapping[str, Any]
    ) -> PublishedArtifact:
        """Store a package whose activation decision allowed it, with that decision and its clean-room report."""
        verified = verify_opaltool_package(path)
        if not decision.allowed or decision.trust.archive_sha256 != verified.archive_sha256:
            raise RegistryError("OPR-R001", "only a package whose activation decision allowed it can be published")
        manifest = verified.tool_manifest
        existing = self.lookup(manifest.tool_id, manifest.version, missing_ok=True)
        if existing is not None:
            if existing.archive_sha256 != verified.archive_sha256:
                raise RegistryError("OPR-R002", f"{manifest.tool_id} {manifest.version} is already published")
            return existing
        evidence = _json(dict(clean_room))
        record = PublishedArtifact(
            tool_id=manifest.tool_id,
            version=manifest.version,
            archive_sha256=verified.archive_sha256,
            publisher_id=decision.trust.publisher_id,
            key_id=decision.trust.key_id,
            published_at=datetime.now(timezone.utc).isoformat(),
            activation=decision.to_dict(),
            clean_room_sha256=hashlib.sha256(evidence).hexdigest(),
        )
        self.storage.put(_blob_name(verified.archive_sha256), Path(path).read_bytes())
        self.storage.put(f"evidence/{verified.archive_sha256}/clean_room.json", evidence)
        self.storage.put(_record_name(manifest.tool_id, manifest.version), _json(record.to_dict()))
        return record

    def lookup(self, tool_id: str, version: str, *, missing_ok: bool = False) -> PublishedArtifact | None:
        """Return the record for one tool version."""
        raw = self.storage.get(_record_name(tool_id, version))
        if raw is None:
            if missing_ok:
                return None
            raise RegistryError("OPR-R003", f"{tool_id} {version} is not published")
        try:
            return PublishedArtifact.from_dict(json.loads(raw))
        except ValueError as exc:
            raise RegistryError("OPR-R005", f"registry record for {tool_id} {version} is not JSON") from exc

    def records(self) -> list[PublishedArtifact]:
        """Return every published record, ordered by tool id and version."""
        return [PublishedArtifact.from_dict(json.loads(self.storage.get(name) or b"null")) for name in self._index()]

    def _index(self) -> Iterable[str]:
        return [name for name in self.storage.names("index/") if name.endswith(".json")]

    def fetch(self, archive_sha256: str, destination: str | Path) -> Path:
        """Copy a stored archive to ``destination`` after checking it against its digest."""
        if not _DIGEST_RE.match(archive_sha256):
            raise RegistryError("OPR-R003", "archive digest must be 64 lowercase hex characters")
        data = self.storage.get(_blob_name(archive_sha256))
        if data is None:
            raise RegistryError("OPR-R003", f"archive {archive_sha256} is not in the registry")
        if hashlib.sha256(data).hexdigest() != archive_sha256:
            raise RegistryError("OPR-R004", f"stored archive {archive_sha256} does not match its digest")
        target = Path(destination)
        target.write_bytes(data)
        return target
