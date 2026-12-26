"""Manual offline transfer planning and minimal registry discovery (issue #1379, phase 1).

``plan_offline_transfer`` reads a relay declaration and a continuity package and
returns a staging receipt. It never writes to the source or the destination: the
caller gets a list of items staged for review, the items excluded and why, the
conflicts held for review, and custody events. The package digest and manifest are
checked before any item is staged; ``integrity_verified`` is True only when every held
artifact's file was hashed as well, which needs the package ``root``. An interruption
discards the partial plan, so the source and destination are exactly as they were.
``transfer_performed`` is always False.

``discovery_projection`` keeps only minimum discovery metadata. Discovery never
grants access, inheritance, relay, execution or publication.
"""

from __future__ import annotations

import copy
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .ids import IdentifierError, new_object_id, parse_timestamp, require_aware
from .package import CHECKSUM_REQUIRED, ValidationReport, canonical_digest, validate_manifest
from .policy import Problem
from .policy_records import find_plaintext_secrets
from .relay import CLASSIFICATION_LABELS, NON_TRANSFERABLE, validate_relay

RECEIPT_TYPE = "aurora.continuity_relay.transfer_receipt/0.1"
DISCOVERY_FIELDS = (
    "object_id",
    "display_name",
    "version",
    "lifecycle_state",
    "steward_ref",
    "package_ref",
    "integrity_ref",
    "compatibility_version",
    "classification",
    "access_posture",
)
PERMISSION_CLAIMS = frozenset({"grants", "access_granted", "authorized", "may_import", "may_relay", "may_execute"})


def discovery_projection(entry: Mapping[str, Any]) -> Dict[str, Any]:
    """Return only the minimum discovery fields of a registry entry."""
    return {k: entry[k] for k in DISCOVERY_FIELDS if k in entry}


def validate_registry_entry(entry: Mapping[str, Any]) -> List[Problem]:
    """Check a discovery entry is minimal, secret-free and claims no permission."""
    problems = []
    absent = [k for k in ("object_id", "display_name", "version", "integrity_ref") if not entry.get(k)]
    if absent:
        problems.append(Problem("REG-F001", f"discovery entry lacks: {absent}"))
    claims = sorted(PERMISSION_CLAIMS & set(entry))
    if claims:
        problems.append(Problem("REG-P001", f"discovery never implies permission: {claims}"))
    extra = sorted(set(entry) - set(DISCOVERY_FIELDS) - PERMISSION_CLAIMS)
    if extra:
        problems.append(Problem("REG-S001", f"fields outside minimum discovery metadata: {extra}"))
    return problems + [Problem("REG-S002", p.message) for p in find_plaintext_secrets(entry)]


def _expired(value: Any, now: datetime) -> bool:
    """Return True when value is a timestamp at or before now; malformed counts as expired."""
    if value is None:
        return False
    try:
        return parse_timestamp(str(value), "expires_at") <= now
    except IdentifierError:
        return True


def _exclusion_reason(art: Mapping[str, Any], relay: Mapping[str, Any], now: datetime) -> Optional[str]:
    """Return why an artifact may not be staged, or None when it is in scope and transferable."""
    scope = art.get("scope")
    rules = (
        (scope not in set(relay.get("approved_scopes") or []), "outside_approved_scope"),
        (scope in set(relay.get("excluded_scopes") or []), "explicitly_excluded"),
        (art.get("inclusion_state") not in CHECKSUM_REQUIRED, "content_not_held"),
        (scope in NON_TRANSFERABLE or art.get("transferable") is False, "non_transferable"),
        (bool(art.get("revoked")), "revoked"),
        (_expired(art.get("expires_at"), now), "expired"),
        (bool(art.get("consent_restricted")), "consent_restricted"),
        (bool(find_plaintext_secrets(art)), "secret_bearing"),
    )
    return next((reason for hit, reason in rules if hit), None)


def _changed_labels(block: Any, declared: Mapping[str, Any]) -> List[str]:
    """Return the labels a classification block sets to something other than the declared value."""
    actual = block if isinstance(block, Mapping) else {}
    return [k for k in CLASSIFICATION_LABELS if actual.get(k) is not None and actual[k] != declared.get(k)]


def _classification_problems(relay: Mapping[str, Any], manifest: Mapping[str, Any]) -> List[Problem]:
    """Refuse a relay that labels the package, or any artifact in it, differently from the package itself."""
    declared = relay.get("source_classification") or {}
    blocks = [("package", manifest.get("classification"))]
    blocks += [(str(a.get("artifact_id")), a.get("classification")) for a in _artifacts(manifest, False)]
    changed = [(name, _changed_labels(block, declared)) for name, block in blocks]
    return [
        Problem("TRF-I004", f"relay source classification differs from {name}: {labels}")
        for name, labels in changed
        if labels
    ]


def _content_verified(manifest: Mapping[str, Any], report: ValidationReport) -> bool:
    """Return True when the file of every artifact the package holds was hashed and matched."""
    held = [a for a in _artifacts(manifest, False) if a.get("inclusion_state") in CHECKSUM_REQUIRED]
    return bool(held) and report.checksums_verified == len(held)


def _integrity_problems(
    relay: Mapping[str, Any], manifest: Mapping[str, Any], report: ValidationReport
) -> List[Problem]:
    """Verify the package matches the relay's source identity and digest, and its own checksums."""
    source = relay.get("source") or {}
    problems = []
    if manifest.get("object_id") != source.get("object_id"):
        problems.append(Problem("TRF-I001", "package object_id does not match the relay source"))
    if canonical_digest(manifest) != source.get("package_digest"):
        problems.append(Problem("TRF-I002", "package digest does not match the relay source digest"))
    problems += _classification_problems(relay, manifest)
    problems += [
        Problem("TRF-I003", f"{f.code} {f.path}: {f.message}") for f in report.findings if f.severity == "error"
    ]
    return problems


def _classify(art: Mapping[str, Any], destination: Mapping[str, str], policy: str) -> Tuple[str, Dict[str, Any]]:
    """Return the outcome for one transferable artifact against the destination's checksums."""
    aid = art.get("artifact_id")
    item = {"artifact_id": aid, "sha256": art.get("sha256"), "scope": art.get("scope")}
    held = destination.get(aid)
    if held is None:
        return "staged", item
    if held == art.get("sha256"):
        return "already_present", item
    item["destination_sha256"] = held
    return ("conflict" if policy == "stage_for_review" else "rejected_conflict"), item


class _Plan:
    """Mutable working state for one planning run."""

    def __init__(self, relay: Mapping[str, Any], now: datetime) -> None:
        """Start an empty plan."""
        self.now = now
        self.relay_id = relay.get("relay_id")
        self.semantics = relay.get("semantics")
        self.outcomes: Dict[str, List[Dict[str, Any]]] = {
            "staged": [],
            "already_present": [],
            "conflict": [],
            "rejected_conflict": [],
        }
        self.excluded: List[Dict[str, Any]] = []
        self.events: List[Dict[str, Any]] = []
        self.content_verified = False

    def event(self, name: str, **detail: Any) -> None:
        """Append a custody event."""
        self.events.append({"event": name, "at": self.now.isoformat(), **detail})


def _receipt(plan: _Plan, status: str, digests: Tuple[str, str], problems: List[Problem]) -> Dict[str, Any]:
    """Assemble the staging receipt."""
    return {
        "receipt_type": RECEIPT_TYPE,
        "receipt_id": new_object_id(),
        "relay_id": plan.relay_id,
        "status": status,
        "semantics": plan.semantics,
        "integrity_verified": plan.content_verified,
        "staged_for_review": plan.outcomes["staged"],
        "already_present": plan.outcomes["already_present"],
        "conflicts_for_review": plan.outcomes["conflict"],
        "rejected_conflicts": plan.outcomes["rejected_conflict"],
        "excluded": plan.excluded,
        "custody_events": plan.events,
        "source_digest_before": digests[0],
        "source_digest_after": digests[1],
        "transfer_performed": False,
        "canon_promoted": False,
        "problems": [p.to_dict() for p in problems],
    }


def _interrupt(plan: _Plan, count: int) -> bool:
    """Discard the partial plan, record the interruption, and return False."""
    for bucket in plan.outcomes.values():
        bucket.clear()
    plan.excluded.clear()
    plan.event("interrupted", after_items=count)
    return False


def _stage_one(plan: _Plan, art: Mapping[str, Any], relay: Mapping[str, Any], destination: Mapping) -> None:
    """Exclude one artifact with a reason, or classify it against the destination."""
    reason = _exclusion_reason(art, relay, plan.now)
    if reason:
        plan.excluded.append({"artifact_id": art.get("artifact_id"), "reason": reason})
        return
    outcome, item = _classify(art, destination, str(relay.get("conflict_policy")))
    plan.outcomes[outcome].append(item)


def _artifacts(manifest: Mapping[str, Any], scope_from_role: bool) -> List[Mapping[str, Any]]:
    """Return the manifest's artifacts, reading a role as the scope when asked and no scope is set."""
    artifacts = [a for a in manifest.get("artifacts") or [] if isinstance(a, Mapping)]
    if not scope_from_role:
        return artifacts
    return [{**a, "scope": a.get("scope") or a.get("role")} for a in artifacts]


def _stage_artifacts(plan: _Plan, manifest: Mapping[str, Any], relay: Mapping[str, Any], options: Mapping) -> bool:
    """Classify every artifact; return False when interrupted (the partial plan is then discarded)."""
    destination = options.get("destination_checksums") or {}
    interrupt_after = options.get("interrupt_after")
    artifacts = _artifacts(manifest, bool(options.get("scope_from_role")))
    for count, art in enumerate(artifacts):
        if interrupt_after is not None and count >= interrupt_after:
            return _interrupt(plan, count)
        _stage_one(plan, art, relay, destination)
    return True


def plan_offline_transfer(
    relay: Mapping[str, Any],
    manifest: Mapping[str, Any],
    now: datetime,
    root: Optional[Path] = None,
    **options: Any,
) -> Dict[str, Any]:
    """Plan a manual offline transfer and return a staging receipt. Nothing is written anywhere.

    Options: ``destination_checksums`` maps artifact_id to the SHA-256 the
    destination already holds; ``interrupt_after`` simulates an interruption
    after that many artifacts; ``scope_from_role`` reads an artifact's ``role`` as its
    content scope when it declares none (checkpoint packages name roles, not scopes).
    """
    now = require_aware(now, "now")
    working = copy.deepcopy(dict(manifest))
    before = canonical_digest(manifest)
    plan = _Plan(relay, now)
    plan.event("transfer_requested", activation="manual", transport=relay.get("transport"))
    problems = validate_relay(relay, now)
    if problems:
        plan.event("refused", stage="declaration")
        return _receipt(plan, "refused_declaration", (before, canonical_digest(manifest)), problems)
    report = validate_manifest(working, root)
    problems = _integrity_problems(relay, working, report)
    if problems:
        plan.event("refused", stage="integrity")
        return _receipt(plan, "refused_integrity", (before, canonical_digest(manifest)), problems)
    plan.content_verified = _content_verified(working, report)
    plan.event("integrity_verified" if plan.content_verified else "manifest_verified_only", package_digest=before)
    complete = _stage_artifacts(plan, working, relay, options)
    status = "staged_for_review" if complete else "interrupted"
    if complete:
        plan.event("staged_for_review", items=len(plan.outcomes["staged"]))
    return _receipt(plan, status, (before, canonical_digest(manifest)), [])
