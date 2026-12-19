"""Trust, consent and lifecycle dimensions with evidence-bearing transitions (issue #1380, phase 1).

Maps ORIONCORE ``docs/AURORA_CONTINUITY_PACKAGE_POLICY_v1.md`` (governance issue #46),
which is the normative source. This module defines no competing semantics: every
value and permitted transition below is taken from that policy. The six dimensions
are independent; none is read to decide another, and none grants an operation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Tuple, Type

from .ids import IdentifierError, require_aware

POLICY_SOURCE = "AUo959/Aurora_ORIONCORE_Directory_Main:docs/AURORA_CONTINUITY_PACKAGE_POLICY_v1.md"
POLICY_VERSION = "1.0"


class IntegrityStatus(str, Enum):
    """Digest comparison outcome for one package revision."""

    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    FAILED = "failed"


class SignatureStatus(str, Enum):
    """Signature verification outcome; a digest is never a signature."""

    UNSIGNED = "unsigned"
    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    REVOKED = "revoked"


class OrganizationalTrust(str, Enum):
    """An accountable organizational trust decision for a subject and scope."""

    NONE = "none"
    PENDING = "pending"
    TRUSTED = "trusted"
    SUSPENDED = "suspended"
    REVOKED = "revoked"


class AuthorizationStatus(str, Enum):
    """A grant tied to an actor, operation, resource, tenant and validity interval."""

    ABSENT = "absent"
    ACTIVE = "active"
    EXPIRED = "expired"
    REVOKED = "revoked"


class ConsentStatus(str, Enum):
    """Scoped consent, or a recorded exemption."""

    NOT_REQUIRED = "not_required"
    ABSENT = "absent"
    ACTIVE = "active"
    EXPIRED = "expired"
    REVOKED = "revoked"


class PackageLifecycle(str, Enum):
    """Custody decision for one package revision."""

    ACTIVE = "active"
    SUPERSEDED = "superseded"
    ARCHIVED = "archived"
    WITHDRAWN = "withdrawn"


DIMENSIONS: Dict[str, Type[Enum]] = {
    "integrity_status": IntegrityStatus,
    "signature_status": SignatureStatus,
    "organizational_trust": OrganizationalTrust,
    "authorization_status": AuthorizationStatus,
    "consent_status": ConsentStatus,
    "package_lifecycle": PackageLifecycle,
}

# Permitted transitions, from the policy's "Transitions and validation" table.
TRANSITIONS: Dict[str, FrozenSet[Tuple[str, str]]] = {
    "integrity_status": frozenset(
        {("unverified", "verified"), ("unverified", "failed"), ("verified", "failed"), ("failed", "verified")}
    ),
    "signature_status": frozenset(
        {("unsigned", "unverified"), ("unverified", "verified"), ("unverified", "revoked"), ("verified", "revoked")}
    ),
    "organizational_trust": frozenset(
        {
            ("none", "pending"),
            ("pending", "trusted"),
            ("pending", "none"),
            ("trusted", "suspended"),
            ("trusted", "revoked"),
            ("suspended", "trusted"),
            ("suspended", "revoked"),
        }
    ),
    "authorization_status": frozenset({("absent", "active"), ("active", "expired"), ("active", "revoked")}),
    "consent_status": frozenset(
        {
            ("absent", "active"),
            ("active", "expired"),
            ("active", "revoked"),
            ("absent", "not_required"),
            ("not_required", "absent"),
        }
    ),
    "package_lifecycle": frozenset(
        {("active", "archived"), ("active", "superseded"), ("active", "withdrawn"), ("archived", "active")}
    ),
}

# Evidence each transition target needs. A missing key fails the transition.
REQUIRED_EVIDENCE: Dict[Tuple[str, str], FrozenSet[str]] = {
    ("integrity_status", "verified"): frozenset({"revision", "digest_algorithm", "expected_digest", "observed_digest"}),
    ("integrity_status", "failed"): frozenset({"revision", "digest_algorithm", "expected_digest", "observed_digest"}),
    ("signature_status", "unverified"): frozenset({"revision", "signature_ref"}),
    ("signature_status", "verified"): frozenset(
        {"revision", "key_id", "algorithm", "signer_ref", "verification_ref", "revocation_checked_at"}
    ),
    ("signature_status", "revoked"): frozenset({"revocation_ref"}),
    ("organizational_trust", "pending"): frozenset({"review_ref", "subject", "scope"}),
    ("organizational_trust", "trusted"): frozenset({"decision_ref", "issuing_authority", "subject", "scope"}),
    ("organizational_trust", "none"): frozenset({"decision_ref", "issuing_authority"}),
    ("organizational_trust", "suspended"): frozenset({"decision_ref", "issuing_authority"}),
    ("organizational_trust", "revoked"): frozenset({"decision_ref", "issuing_authority"}),
    ("authorization_status", "active"): frozenset({"grant_ref", "actor", "operation", "resource", "tenant"}),
    ("authorization_status", "revoked"): frozenset({"revocation_ref"}),
    ("consent_status", "active"): frozenset({"consent_ref"}),
    ("consent_status", "revoked"): frozenset({"revocation_ref"}),
    ("consent_status", "not_required"): frozenset({"exemption_ref", "operation"}),
    ("package_lifecycle", "archived"): frozenset({"custody_decision_ref"}),
    ("package_lifecycle", "superseded"): frozenset({"custody_decision_ref", "replacement_revision"}),
    ("package_lifecycle", "withdrawn"): frozenset({"custody_decision_ref"}),
    ("package_lifecycle", "active"): frozenset({"custody_decision_ref", "scope_validation_ref"}),
}

SIGNATURE_ALGORITHMS = frozenset({"ed25519", "ecdsa-p256-sha256", "rsa-pss-sha256"})
DIGEST_ALGORITHMS = frozenset({"sha256", "sha-256", "sha384", "sha512", "blake2b", "md5", "sha1"})


class PolicyError(ValueError):
    """Raised for an unknown dimension or value."""


@dataclass(frozen=True)
class Problem:
    """One reason a record, transition or operation fails policy."""

    code: str
    message: str

    def to_dict(self) -> Dict[str, str]:
        """Serialize the problem."""
        return {"code": self.code, "message": self.message}


@dataclass(frozen=True)
class PolicyState:
    """The six independent dimensions for one subject and scope. Defaults are the most restrictive."""

    integrity_status: IntegrityStatus = IntegrityStatus.UNVERIFIED
    signature_status: SignatureStatus = SignatureStatus.UNSIGNED
    organizational_trust: OrganizationalTrust = OrganizationalTrust.NONE
    authorization_status: AuthorizationStatus = AuthorizationStatus.ABSENT
    consent_status: ConsentStatus = ConsentStatus.ABSENT
    package_lifecycle: PackageLifecycle = PackageLifecycle.ACTIVE

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "PolicyState":
        """Parse a mapping; unknown dimensions or values raise."""
        unknown = set(data) - set(DIMENSIONS)
        if unknown:
            raise PolicyError(f"unknown policy dimensions: {sorted(unknown)}")
        values = {name: _coerce(name, data[name]) for name in DIMENSIONS if name in data}
        return cls(**values)

    def to_dict(self) -> Dict[str, str]:
        """Serialize every dimension."""
        return {name: getattr(self, name).value for name in DIMENSIONS}


def _coerce(dimension: str, value: Any) -> Enum:
    """Return the enum member of a dimension, or raise."""
    try:
        return DIMENSIONS[dimension](value)
    except (KeyError, ValueError) as exc:
        raise PolicyError(f"unknown {dimension} value: {value!r}") from exc


@dataclass(frozen=True)
class Transition:
    """One recorded change of one dimension; appended, never edited."""

    dimension: str
    old: str
    new: str
    actor: str
    at: datetime
    scope: str
    reason: str
    evidence: Mapping[str, Any] = field(default_factory=dict)


def _missing_evidence(t: Transition) -> List[str]:
    """Return the evidence keys a transition target needs but lacks."""
    required = REQUIRED_EVIDENCE.get((t.dimension, t.new), frozenset())
    return sorted(k for k in required if not t.evidence.get(k))


def _evidence_problems(t: Transition) -> List[Problem]:
    """Return missing or contradictory evidence for a transition."""
    missing = _missing_evidence(t)
    if missing:
        return [Problem("POL-T003", f"missing evidence: {', '.join(missing)}")]
    if t.dimension == "integrity_status":
        return _digest_problems(t)
    if (t.dimension, t.new) == ("signature_status", "verified"):
        return signature_algorithm_problems(str(t.evidence["algorithm"]))
    return []


def _digest_problems(t: Transition) -> List[Problem]:
    """Check that the digest comparison supports the claimed outcome."""
    match = t.evidence["expected_digest"] == t.evidence["observed_digest"]
    if t.new == "verified" and not match:
        return [Problem("POL-T004", "verified integrity needs matching digests")]
    if t.new == "failed" and match:
        return [Problem("POL-T004", "failed integrity needs differing digests")]
    return []


def signature_algorithm_problems(algorithm: str) -> List[Problem]:
    """Refuse a digest presented as a signature and any unsupported algorithm."""
    name = algorithm.strip().lower()
    if name in DIGEST_ALGORITHMS:
        return [Problem("POL-S001", "a content digest is not an authenticated signature")]
    if name not in SIGNATURE_ALGORITHMS:
        return [Problem("POL-S002", f"unsupported signature algorithm: {algorithm!r}")]
    return []


def validate_transition(t: Transition) -> List[Problem]:
    """Return every reason a transition is not permitted. An empty list means it may be appended."""
    if t.dimension not in DIMENSIONS:
        return [Problem("POL-T000", f"unknown dimension: {t.dimension!r}")]
    try:
        _coerce(t.dimension, t.old)
        _coerce(t.dimension, t.new)
        require_aware(t.at, "at")
    except (PolicyError, IdentifierError) as exc:
        return [Problem("POL-T001", str(exc))]
    problems = []
    if (t.old, t.new) not in TRANSITIONS[t.dimension]:
        problems.append(Problem("POL-T002", f"{t.dimension} cannot move from {t.old} to {t.new}"))
    if not (t.actor and t.scope and t.reason):
        problems.append(Problem("POL-T005", "a transition names its actor, scope and reason"))
    return problems + _evidence_problems(t)


def apply_transitions(state: PolicyState, transitions: List[Transition]) -> Tuple[PolicyState, List[Problem]]:
    """Replay transitions in order; stop at the first that is refused, which leaves the prior state."""
    current = state.to_dict()
    for index, t in enumerate(transitions):
        problems = validate_transition(t)
        if not problems and current.get(t.dimension) != t.old:
            problems = [Problem("POL-T006", f"{t.dimension} is {current.get(t.dimension)}, not {t.old}")]
        if problems:
            return PolicyState.from_dict(current), [
                Problem(p.code, f"transition {index}: {p.message}") for p in problems
            ]
        current[t.dimension] = t.new
    return PolicyState.from_dict(current), []


def capsule_policy_view(capsule: Mapping[str, Any]) -> Dict[str, Any]:
    """Describe an existing capsule export under this policy without trusting its labels.

    ``MultiRepoCapsule.compute_signature()`` is an unkeyed SHA-256, so it maps to an integrity
    digest. ``signed=True`` on an export response does not make the capsule signed.
    """
    digest = capsule.get("signature")
    return {
        "integrity_digest": {"algorithm": "sha256", "value": digest} if digest else None,
        "state": PolicyState().to_dict(),
        "ignored_labels": sorted(k for k in ("signed", "signatures", "trust_level") if k in capsule),
    }


def policy_pin(values: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Return the policy pin carried by records this module produces."""
    return {"document": POLICY_SOURCE, "version": POLICY_VERSION, **(values or {})}
