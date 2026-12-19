"""CanonRec resolver with an opt-in DRAFT ship-class overlay.

Canon holds no ship class for some factions (the Velar remnant among them). The
owner allowed DRAFT classes for exploratory runs only (2026-11-28). This
resolver loads those DRAFT records from a directory in this repository, keeps
them apart from the pinned CanonRec sources, and resolves them only when
``allow_draft`` is set. Everything else defers to the unchanged pinned
resolver, so CANON resolution is byte-identical.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Sequence

from simulation.runtime.canonrec_tactical.resolver import (
    CanonRecResolutionError,
    CanonRecTacticalResolver,
    canonical_record_id,
    derive_capability,
    sha256_json,
)

from .paths import repo_dir, repo_relative

DRAFT_CERTAINTY = "DRAFT"
DRAFT_IDENTITY_PROVENANCE = "DRAFT_OVERLAY"
DRAFT_CAPABILITY_PROVENANCE = "DERIVED_FROM_DRAFT"


class DraftOverlayResolver(CanonRecTacticalResolver):
    """Pinned CanonRec resolver plus repository-local DRAFT ship classes."""

    def __init__(
        self,
        canonrec_root: str | Path,
        source_set: Mapping[str, Any],
        *,
        overlay_dir: str | Path | None = None,
        allow_draft: bool = False,
    ) -> None:
        super().__init__(canonrec_root, source_set)
        self.allow_draft = bool(allow_draft)
        self._overlay: Dict[str, Dict[str, Any]] = {}
        if overlay_dir is not None:
            self._load_overlay(Path(overlay_dir))
        self.overlay_sources: List[Dict[str, str]] = [
            dict(holder["source"]) for _, holder in sorted(self._overlay.items())
        ]

    def _load_overlay(self, directory: Path) -> None:
        for path in sorted(repo_dir(directory).glob("*.json")):
            record_id, holder = self._read_overlay_record(path)
            self._overlay[record_id] = holder

    def _read_overlay_record(self, path: Path) -> tuple[str, Dict[str, Any]]:
        raw = path.read_bytes()
        record = json.loads(raw.decode("utf-8"))
        if not isinstance(record, Mapping):
            raise CanonRecResolutionError(f"Draft record is not an object: {path.name}")
        record_id = canonical_record_id(record)
        problem = None
        if not record_id:
            problem = f"Draft record has no id: {path.name}"
        elif str(record.get("entity_kind")) != "ship_class":
            problem = f"Draft overlay accepts ship classes only: {record_id}"
        elif str(record.get("certainty", "")).upper() != DRAFT_CERTAINTY:
            problem = f"Draft overlay record must be DRAFT: {record_id}"
        elif record_id in self._records or record_id in self._overlay:
            problem = f"Draft overlay id collides with a loaded record: {record_id}"
        if problem:
            raise CanonRecResolutionError(problem)
        source = {
            "origin": "cloudbank_draft_overlay",
            "path": repo_relative(path),
            "sha256": hashlib.sha256(raw).hexdigest(),
        }
        return record_id, {"record": dict(record), "source": source}

    def is_draft(self, class_id: str) -> bool:
        return class_id in self._overlay

    def class_record(self, class_id: str) -> tuple[Dict[str, Any], str]:
        """Return a ship-class record and its certainty label: DRAFT for overlay records."""
        if class_id in self._overlay:
            return dict(self._overlay[class_id]["record"]), DRAFT_CERTAINTY
        record = self._record(class_id)["record"]
        return dict(record), self._status(record) or "UNSTATED"

    def resolve_class(self, class_id: str, authority_id: str) -> Dict[str, Any]:
        if class_id not in self._overlay:
            return super().resolve_class(class_id, authority_id)
        if not self.allow_draft:
            raise CanonRecResolutionError(
                f"Ship class {class_id} is DRAFT; DRAFT classes resolve only in exploratory mode"
            )
        holder = self._overlay[class_id]
        authority_holder = self._record(authority_id)
        record = holder["record"]
        authority = authority_holder["record"]
        if not self._binding_matches(record, authority):
            raise CanonRecResolutionError(
                f"Ship class {class_id} is not bound to authority {authority_id}"
            )
        doctrine_refs, doctrine_text = self._scoped_doctrine(record, authority)
        capability = derive_capability(record, doctrine_text)
        capability["provenance"] = DRAFT_CAPABILITY_PROVENANCE
        payload = {
            "class_id": class_id,
            "name": record.get("name"),
            "role": record.get("role"),
            "division": record.get("division"),
            "faction_bindings": sorted(str(value) for value in record.get("faction_bindings", [])),
            "canonical_status": DRAFT_CERTAINTY,
            "source": dict(holder["source"]),
            "authority_source": dict(authority_holder["source"]),
            "identity_provenance": DRAFT_IDENTITY_PROVENANCE,
            "capability_vector": capability,
            "scoped_doctrine_sources": doctrine_refs,
            "scoped_doctrine_provenance": "CANON_SCOPED_DOCTRINE" if doctrine_refs else None,
        }
        payload["resolution_sha256"] = sha256_json(payload)
        return payload

    def resolve_roster(
        self,
        authority_id: str,
        roster: Iterable[Mapping[str, Any]],
        vessel_bindings: Sequence[Mapping[str, Any]] | None = None,
    ) -> Dict[str, Any]:
        entries = [dict(item) for item in roster]
        manifest = super().resolve_roster(authority_id, entries, vessel_bindings)
        drafts = sorted({str(item["class_id"]) for item in entries if self.is_draft(str(item["class_id"]))})
        if not drafts:
            return manifest
        manifest = copy.deepcopy(manifest)
        manifest.pop("manifest_sha256", None)
        manifest["draft_overlay"] = {
            "draft_class_ids": drafts,
            "sources": [dict(self._overlay[class_id]["source"]) for class_id in drafts],
            "evidence_grade": False,
        }
        manifest["aggregate_capability_vector"]["provenance"] = "DERIVED_FROM_CANON_AND_DRAFT"
        manifest["manifest_sha256"] = sha256_json(manifest)
        return manifest
