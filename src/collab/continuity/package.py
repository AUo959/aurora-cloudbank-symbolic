"""Continuity package manifest: schema, validation, and compatibility mappings (issue #1374, phase 1).

This module is validation-only. It never restores, merges, or mutates state.
It checks a package manifest against the contract in
``schemas/continuity/continuity_package_manifest.v0.1.schema.json`` and the
ORIONCORE Continuity Package Policy v1.0 (independent status dimensions:
a digest is not a signature, and no declaration supplies missing evidence).
Each run produces a validation receipt.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set

from .classification import ClassificationError, StateClassification
from .ids import IdentifierError, is_object_id, new_object_id, parse_timestamp, utc_now

MANIFEST_VERSION = "aurora.continuity_package/0.1"
VALIDATOR_VERSION = "0.1.0"
POLICY_DOCUMENT = "AUo959/Aurora_ORIONCORE_Directory_Main:docs/AURORA_CONTINUITY_PACKAGE_POLICY_v1.md"

INCLUSION_STATES = frozenset(
    {"included", "externally_referenced", "summarized", "redacted", "unavailable", "intentionally_omitted"}
)
CHECKSUM_REQUIRED = frozenset({"included", "summarized", "redacted"})
ARTIFACT_ROLES = frozenset(
    {
        "canonical_snapshot",
        "interpretive_record",
        "capsule",
        "snapshot",
        "asset_ledger_extract",
        "presentation",
        "other",
    }
)
POLICY_VALUES: Dict[str, frozenset] = {
    "integrity_status": frozenset({"unverified", "verified", "failed"}),
    "signature_status": frozenset({"unsigned", "unverified", "verified", "revoked"}),
    "organizational_trust": frozenset({"none", "pending", "trusted", "suspended", "revoked"}),
    "authorization_status": frozenset({"absent", "active", "expired", "revoked"}),
    "consent_status": frozenset({"not_required", "absent", "active", "expired", "revoked"}),
    "package_lifecycle": frozenset({"active", "superseded", "archived", "withdrawn"}),
}
POLICY_EVIDENCE: Dict[tuple, tuple] = {
    ("integrity_status", "verified"): ("digest_algorithm", "digest", "checked_at"),
    ("signature_status", "verified"): ("key_id", "algorithm", "verified_at", "revocation_checked_at"),
    ("organizational_trust", "trusted"): ("decision_ref", "authority", "scope"),
    ("authorization_status", "active"): ("actor", "operation", "scope", "expires_at"),
    ("consent_status", "active"): ("consent_ref", "purpose", "scope", "expires_at"),
    ("consent_status", "not_required"): ("exemption_ref",),
}
REQUIRED_TOP = ("manifest_version", "export_id", "object_id", "namespace", "created_by", "created_at", "artifacts")
SECRET_KEYS = frozenset({"password", "secret", "api_key", "access_token", "private_key", "client_secret"})
_HEX64 = frozenset("0123456789abcdef")


@dataclass(frozen=True)
class Finding:
    """One validation finding."""

    code: str
    severity: str
    path: str
    message: str

    def to_dict(self) -> Dict[str, str]:
        """Serialize to a JSON-ready mapping."""
        return {"code": self.code, "severity": self.severity, "path": self.path, "message": self.message}


@dataclass
class ValidationReport:
    """Findings for one manifest plus counts used by the receipt."""

    findings: List[Finding] = field(default_factory=list)
    checksums_verified: int = 0

    def add(self, code: str, path: str, message: str, severity: str = "error") -> None:
        """Record a finding."""
        self.findings.append(Finding(code, severity, path, message))

    @property
    def passed(self) -> bool:
        """Return True when there are no error findings."""
        return not any(f.severity == "error" for f in self.findings)


def canonical_digest(data: Any) -> str:
    """Return the SHA-256 of canonical JSON (sorted keys, compact separators)."""
    blob = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def is_sha256(value: object) -> bool:
    """Return True for a lower-case 64-character hex string."""
    return isinstance(value, str) and len(value) == 64 and set(value) <= _HEX64


# -- checks ------------------------------------------------------------------------


def _check_header(m: Mapping[str, Any], r: ValidationReport) -> None:
    """Check required top-level fields, version, identifiers, and timestamps."""
    for key in REQUIRED_TOP:
        if key not in m:
            r.add("PKG-S001", key, "required field missing")
    if m.get("manifest_version") not in (None, MANIFEST_VERSION):
        r.add("PKG-S002", "manifest_version", f"unsupported version; expected {MANIFEST_VERSION}")
    for key in ("export_id", "object_id"):
        if key in m and not is_object_id(m[key]):
            r.add("PKG-I001", key, "not a UUIDv7 machine identifier")
    _check_time(m.get("created_at"), "created_at", r)


def _check_time(value: Any, path: str, r: ValidationReport) -> None:
    """Record a finding if value is present and not a timezone-aware ISO timestamp."""
    if value is None:
        return
    try:
        parse_timestamp(value, path)
    except IdentifierError:
        r.add("PKG-S003", path, "timestamp must be ISO-8601 with a timezone")


def _check_classification(m: Mapping[str, Any], r: ValidationReport) -> None:
    """Check package and artifact classification blocks against the governance vocabulary."""
    blocks = [("classification", m.get("classification"))]
    blocks += [(f"artifacts[{i}].classification", a.get("classification")) for i, a in enumerate(_artifacts(m))]
    for path, block in blocks:
        if block is None:
            continue
        try:
            StateClassification.from_dict(block)
        except (ClassificationError, AttributeError, TypeError):
            r.add("PKG-P004", path, "classification uses values outside the State Classification Model")


def _artifacts(m: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    """Return the artifact list, or an empty list if malformed."""
    arts = m.get("artifacts")
    return [a for a in arts if isinstance(a, Mapping)] if isinstance(arts, list) else []


def _check_artifact(i: int, a: Mapping[str, Any], r: ValidationReport) -> None:
    """Check one artifact's role, inclusion state, checksum, and provenance."""
    path = f"artifacts[{i}]"
    if not a.get("artifact_id"):
        r.add("PKG-S001", f"{path}.artifact_id", "required field missing")
    if a.get("role") not in ARTIFACT_ROLES:
        r.add("PKG-S004", f"{path}.role", "unknown artifact role")
    state = a.get("inclusion_state")
    if state not in INCLUSION_STATES:
        r.add("PKG-S005", f"{path}.inclusion_state", "unknown or missing inclusion state")
    _check_checksum(path, a, state, r)
    _check_provenance(path, a, r)
    if a.get("executable") and a.get("activation", "disabled") != "disabled":
        r.add("PKG-P005", f"{path}.activation", "executable content must be declared disabled")


def _checksum_problem(a: Mapping[str, Any], state: Any) -> Optional[tuple]:
    """Return (code, field, message) for the first checksum rule the artifact breaks, or None."""
    digest = a.get("sha256")
    rules = (
        (digest is not None and not is_sha256(digest), "PKG-C001", "sha256", "checksum is not a SHA-256 hex digest"),
        (state in CHECKSUM_REQUIRED and digest is None, "PKG-C002", "sha256", f"{state} artifacts need a checksum"),
        (
            digest is None and state not in CHECKSUM_REQUIRED and not a.get("unavailable_reason"),
            "PKG-C003",
            "unavailable_reason",
            "an artifact without a checksum needs a stated reason",
        ),
    )
    return next(((code, fld, msg) for hit, code, fld, msg in rules if hit), None)


def _check_checksum(path: str, a: Mapping[str, Any], state: Any, r: ValidationReport) -> None:
    """Require a SHA-256 for held content, or an explicit reason when there is none."""
    problem = _checksum_problem(a, state)
    if problem:
        r.add(problem[0], f"{path}.{problem[1]}", problem[2])
    if state == "included" and not (a.get("path") or a.get("uri")):
        r.add("PKG-S006", f"{path}.path", "included artifacts need a path or uri")


def _check_provenance(path: str, a: Mapping[str, Any], r: ValidationReport) -> None:
    """Require a source and capture time for each artifact."""
    prov = a.get("provenance")
    if not isinstance(prov, Mapping) or not prov.get("source"):
        r.add("PKG-V001", f"{path}.provenance", "provenance source missing")
        return
    if not prov.get("captured_at"):
        r.add("PKG-V002", f"{path}.provenance.captured_at", "provenance capture time missing", "warning")
    _check_time(prov.get("captured_at"), f"{path}.provenance.captured_at", r)


def _check_artifacts(m: Mapping[str, Any], r: ValidationReport) -> None:
    """Check every artifact and reject duplicate artifact IDs."""
    if not isinstance(m.get("artifacts"), list) or not m.get("artifacts"):
        r.add("PKG-S007", "artifacts", "artifacts must be a non-empty list")
    seen: Set[str] = set()
    for i, a in enumerate(_artifacts(m)):
        _check_artifact(i, a, r)
        aid = a.get("artifact_id")
        if aid in seen:
            r.add("PKG-I002", f"artifacts[{i}].artifact_id", f"duplicate artifact id {aid}")
        seen.add(aid)


def _unknown(values: List[Any], ids: Set[Any]) -> List[tuple]:
    """Return (position, value) pairs for values not in ids."""
    return [(i, v) for i, v in enumerate(values) if v not in ids]


def _dependency_map(m: Mapping[str, Any]) -> Dict[Any, List[Any]]:
    """Return each artifact's declared dependencies."""
    return {a.get("artifact_id"): list(a.get("depends_on") or []) for a in _artifacts(m)}


def _check_references(m: Mapping[str, Any], r: ValidationReport) -> None:
    """Check snapshot refs, dependencies, and restore order against declared artifacts."""
    ids = {a.get("artifact_id") for a in _artifacts(m)}
    for i, ref in _unknown(list(m.get("canonical_snapshot_refs") or []), ids):
        r.add("PKG-R001", f"canonical_snapshot_refs[{i}]", f"unknown artifact {ref}")
    deps = _dependency_map(m)
    for aid, needs in deps.items():
        for _, dep in _unknown(needs, ids):
            r.add("PKG-R002", f"artifact {aid}.depends_on", f"unknown dependency {dep}")
    _check_restore_order(m, deps, ids, r)


def _check_restore_order(m: Mapping[str, Any], deps: Dict[Any, List[Any]], ids: Set[Any], r: ValidationReport) -> None:
    """Require restore_order to list each included artifact once, after its dependencies."""
    order = list(m.get("restore_order") or [])
    included = {a.get("artifact_id") for a in _artifacts(m) if a.get("inclusion_state") == "included"}
    missing = included - set(order)
    if missing:
        r.add("PKG-R003", "restore_order", f"included artifacts not in restore order: {sorted(map(str, missing))}")
    placed: Set[Any] = set()
    for pos, aid in enumerate(order):
        _check_order_step(pos, aid, deps.get(aid, []), ids, included, placed, r)
        placed.add(aid)


def _check_order_step(
    pos: int, aid: Any, needs: List[Any], ids: Set[Any], included: Set[Any], placed: Set[Any], r: ValidationReport
) -> None:
    """Check one restore_order entry: known, not repeated, and after its included dependencies."""
    if aid not in ids or aid in placed:
        r.add("PKG-R004", f"restore_order[{pos}]", f"unknown or repeated artifact {aid}")
    late = [d for d in needs if d in included and d not in placed]
    if late:
        r.add("PKG-R005", f"restore_order[{pos}]", f"{aid} is restored before its dependencies {late}")


def _check_policy(m: Mapping[str, Any], r: ValidationReport) -> None:
    """Check status dimensions independently; each claimed state needs its own evidence."""
    dims = m.get("policy_dimensions") or {}
    for name, entry in dims.items():
        if name not in POLICY_VALUES:
            r.add("PKG-P001", f"policy_dimensions.{name}", "unknown policy dimension")
            continue
        status = entry.get("status") if isinstance(entry, Mapping) else None
        if status not in POLICY_VALUES[name]:
            r.add("PKG-P002", f"policy_dimensions.{name}.status", "value outside the Continuity Package Policy")
            continue
        _check_policy_evidence(name, status, entry.get("evidence") or {}, r)
    if "policy_version" not in m:
        r.add("PKG-P006", "policy_version", "policy revision pin missing", "warning")


def _check_policy_evidence(name: str, status: str, evidence: Mapping[str, Any], r: ValidationReport) -> None:
    """Reject a claimed status that lacks its evidence fields, including digest-as-signature."""
    needed = POLICY_EVIDENCE.get((name, status), ())
    gaps = [k for k in needed if not evidence.get(k)]
    if gaps:
        r.add("PKG-P003", f"policy_dimensions.{name}.evidence", f"{status} needs evidence: {', '.join(gaps)}")
    if name == "signature_status" and status == "verified" and evidence.get("algorithm", "").startswith("sha"):
        r.add("PKG-P007", f"policy_dimensions.{name}.evidence.algorithm", "a digest is not a signature")


def _check_secrets(node: Any, path: str, r: ValidationReport) -> None:
    """Reject plaintext secret-looking values anywhere in the manifest."""
    if isinstance(node, Mapping):
        _check_secret_mapping(node, path, r)
    elif isinstance(node, list):
        for i, item in enumerate(node):
            _check_secrets(item, f"{path}[{i}]", r)


def _check_secret_mapping(node: Mapping[str, Any], path: str, r: ValidationReport) -> None:
    """Check one mapping's keys for secret values, then recurse."""
    for key, value in node.items():
        sub = f"{path}.{key}" if path else str(key)
        if str(key).lower() in SECRET_KEYS and isinstance(value, str) and value:
            r.add("PKG-P008", sub, "manifests may hold secret references, never secret values")
        _check_secrets(value, sub, r)


CHECKS: tuple = (
    _check_header,
    _check_classification,
    _check_artifacts,
    _check_references,
    _check_policy,
    lambda m, r: _check_secrets(m, "", r),
)


def validate_manifest(manifest: Any, root: Optional[Path] = None) -> ValidationReport:
    """Validate a manifest; when root is given, also verify included artifact checksums on disk."""
    report = ValidationReport()
    if not isinstance(manifest, Mapping):
        report.add("PKG-S000", "", "manifest must be a JSON object")
        return report
    for check in CHECKS:
        check(manifest, report)
    if root is not None:
        verify_artifact_files(manifest, root, report)
    return report


def _safe_child(root: Path, relative: str) -> Optional[Path]:
    """Resolve a relative artifact path inside root, or return None if it escapes."""
    candidate = (root / relative).resolve()
    base = root.resolve()
    return candidate if candidate == base or base in candidate.parents else None


safe_child = _safe_child


def verify_artifact_files(manifest: Mapping[str, Any], root: Path, report: ValidationReport) -> None:
    """Hash each included artifact under root and compare with its declared checksum."""
    for i, a in enumerate(_artifacts(manifest)):
        if a.get("inclusion_state") != "included" or not a.get("path") or not is_sha256(a.get("sha256")):
            continue
        target = _safe_child(root, str(a["path"]))
        if target is None:
            report.add("PKG-C004", f"artifacts[{i}].path", "path escapes the package root")
        elif not target.is_file():
            report.add("PKG-C005", f"artifacts[{i}].path", "included artifact file is missing")
        elif hashlib.sha256(target.read_bytes()).hexdigest() != a["sha256"]:
            report.add("PKG-C006", f"artifacts[{i}].sha256", "checksum does not match file content")
        else:
            report.checksums_verified += 1


def validation_receipt(manifest: Any, report: ValidationReport) -> Dict[str, Any]:
    """Return an audit receipt for one validation run (no file system paths are recorded)."""
    return {
        "receipt_type": "aurora.continuity_package.validation_receipt/0.1",
        "receipt_id": new_object_id(),
        "validated_at": utc_now().isoformat(),
        "validator_version": VALIDATOR_VERSION,
        "policy_document": POLICY_DOCUMENT,
        "manifest_sha256": canonical_digest(manifest),
        "export_id": manifest.get("export_id") if isinstance(manifest, Mapping) else None,
        "result": "pass" if report.passed else "fail",
        "checksums_verified": report.checksums_verified,
        "mutations_performed": 0,
        "findings": [f.to_dict() for f in report.findings],
    }


# -- compatibility mappings ----------------------------------------------------------


def artifact_from_capsule(capsule: Mapping[str, Any], path: str, captured_at: str) -> Dict[str, Any]:
    """Describe an existing MultiRepoCapsule (v1.0 to v2.1) or export_capsule.py payload as an artifact."""
    body = capsule.get("capsule", capsule)
    return {
        "artifact_id": f"capsule:{body.get('capsule_id', 'unknown')}",
        "role": "capsule",
        "path": path,
        "media_type": "application/json",
        "inclusion_state": "included",
        "sha256": canonical_digest(capsule),
        "provenance": {
            "source": "src/collab/capsule_schema.py",
            "format_version": body.get("capsule_version", "1.0"),
            "captured_at": captured_at,
        },
        "notes": "capsule 'signature' is an unkeyed SHA-256 over four fields; treated as a digest, not a signature",
    }


def artifact_from_snapshot(snapshot: Mapping[str, Any], path: str, captured_at: str) -> Dict[str, Any]:
    """Describe an existing tools/snapshot sealed snapshot as an artifact."""
    manifest = snapshot.get("manifest") or {}
    return {
        "artifact_id": f"snapshot:{manifest.get('module', 'unknown')}:{snapshot.get('state_hash', '')[:12]}",
        "role": "snapshot",
        "path": path,
        "media_type": "application/json",
        "inclusion_state": "included",
        "sha256": canonical_digest(snapshot),
        "provenance": {
            "source": "tools/snapshot/snapshot.py",
            "format_version": manifest.get("version", "unknown"),
            "captured_at": captured_at,
        },
    }


def summarize(report: ValidationReport) -> Dict[str, int]:
    """Count findings by severity."""
    counts: Dict[str, int] = {}
    for f in report.findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
    return counts


__all__ = [
    "MANIFEST_VERSION",
    "Finding",
    "ValidationReport",
    "artifact_from_capsule",
    "artifact_from_snapshot",
    "canonical_digest",
    "summarize",
    "validate_manifest",
    "validation_receipt",
    "verify_artifact_files",
]
