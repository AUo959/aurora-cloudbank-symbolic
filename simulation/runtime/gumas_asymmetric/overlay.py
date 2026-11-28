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
from typing import Any, Dict, Iterable, List, Mapping

from simulation.runtime.canonrec_tactical.resolver import (
    CanonRecResolutionError,
    CanonRecTacticalResolver,
    canonical_record_id,
    derive_capability,
    sha256_json,
)

ROOT = Path(__file__).resolve().parents[3]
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
        directory = directory if directory.is_absolute() else ROOT / directory
        if not directory.is_dir():
            raise CanonRecResolutionError(f"Draft overlay directory missing: {directory}")
        for path in sorted(directory.glob("*.json")):
            raw = path.read_bytes()
            record = json.loads(raw.decode("utf-8"))
            if not isinstance(record, Mapping):
                raise CanonRecResolutionError(f"Draft record is not an object: {path.name}")
            record_id = canonical_record_id(record)
            if not record_id:
                raise CanonRecResolutionError(f"Draft record has no id: {path.name}")
            if str(record.get("entity_kind")) != "ship_class":
                raise CanonRecResolutionError(f"Draft overlay accepts ship classes only: {record_id}")
            if str(record.get("certainty", "")).upper() != DRAFT_CERTAINTY:
                raise CanonRecResolutionError(f"Draft overlay record must be DRAFT: {record_id}")
            if record_id in self._records or record_id in self._overlay:
                raise CanonRecResolutionError(f"Draft overlay id collides with a loaded record: {record_id}")
            try:
                rel = str(path.resolve().relative_to(ROOT))
            except ValueError:
                rel = path.name
            self._overlay[record_id] = {
                "record": dict(record),
                "source": {
                    "origin": "cloudbank_draft_overlay",
                    "path": rel,
                    "sha256": hashlib.sha256(raw).hexdigest(),
                },
            }

    def is_draft(self, class_id: str) -> bool:
        return class_id in self._overlay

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

    def resolve_roster(self, authority_id: str, roster: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
        entries = [dict(item) for item in roster]
        manifest = super().resolve_roster(authority_id, entries)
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
