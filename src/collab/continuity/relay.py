"""Relay declarations: scoped transfer contracts for continuity packages (issue #1379, phase 1).

Direction, transport, activation and enabled state are four separate fields.
``manual`` is an activation mode and ``offline_transfer`` is a transport, never a
direction. ``scheduled`` and ``event_requested`` can be written down but are
refused in this phase, as are ``enabled: true``, the ``direct`` transport,
bidirectional synchronization, ``move`` semantics and any declared trigger
(workflow, webhook, endpoint, peer or schedule). Linked repositories, shared
anchors, aliases, digests and signatures are never authorization. Trust, consent
and authorization are references to issue #1380 and ORIONCORE
``docs/AURORA_CONTINUITY_PACKAGE_POLICY_v1.md``. A conforming declaration proves
only that the declaration conforms, never that a transfer happened.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Mapping

from .classification import DataTreatment, EvidenceAuthority, ExecutionMode, Layer
from .ids import is_object_id, require_aware
from .package import is_sha256
from .policy import Problem
from .policy_records import find_plaintext_secrets
from .replay import NON_TRANSFERABLE, SENSITIVE_SCOPES, enum_problem, live_ref, missing_fields

RELAY_VERSION = "aurora.continuity_relay/0.1"

DIRECTIONS = frozenset({"push", "pull", "bidirectional"})
TRANSPORTS = frozenset({"direct", "store_and_forward", "offline_transfer"})
ACTIVATIONS = frozenset({"manual", "scheduled", "event_requested"})
SEMANTICS = frozenset({"copy", "reference", "move", "synchronize"})
RELAY_CONFLICT_POLICIES = frozenset({"stage_for_review", "reject"})
RELAY_LIFECYCLE = frozenset({"draft", "proposed", "approved", "suspended", "retired"})
REVOCATION_STATUS = frozenset({"active", "revoked"})
INTERRUPTION = frozenset({"abort_without_change", "resume_from_receipt"})
CLASSIFICATION_LABELS = ("layer", "execution_mode", "evidence_authority", "data_treatment")
NOT_AUTHORIZATION = frozenset({"linked_repo", "shared_anchor", "alias", "digest", "signature", "trust_level"})
TRIGGER_FIELDS = ("workflow_triggers", "webhooks", "network_endpoints", "peers", "background_schedule")
REFERENCE_FIELDS = ("authentication", "encryption", "trust", "authorization")
RELAY_FIELDS = (
    "relay_id",
    "relay_version",
    "source",
    "destinations",
    "direction",
    "transport",
    "activation",
    "enabled",
    "semantics",
    "approved_scopes",
    "excluded_scopes",
    "authentication",
    "encryption",
    "trust",
    "consent",
    "authorization",
    "conflict_policy",
    "lifecycle_state",
    "revocation_status",
    "audit_destination",
    "interruption",
    "side_effects",
    "source_classification",
    "destination_classification",
    "source_tenant",
    "destination_tenant",
    "source_user",
    "destination_user",
)
_CONFLATION = {"manual": "activation", "scheduled": "activation", "event_requested": "activation"}
_CONFLATION.update({t: "transport" for t in TRANSPORTS})


def _dimension_problems(decl: Mapping[str, Any]) -> List[Problem]:
    """Check each independent dimension against its own vocabulary, naming conflation explicitly."""
    direction = decl.get("direction")
    if direction in _CONFLATION:
        problems = [Problem("RLY-D008", f"{direction!r} is a {_CONFLATION[direction]} value, not a direction")]
    else:
        problems = enum_problem("RLY-D001", "direction", direction, DIRECTIONS)
    checks = (
        ("RLY-D002", "transport", TRANSPORTS),
        ("RLY-D003", "activation", ACTIVATIONS),
        ("RLY-D004", "semantics", SEMANTICS),
        ("RLY-D005", "conflict_policy", RELAY_CONFLICT_POLICIES),
        ("RLY-D006", "lifecycle_state", RELAY_LIFECYCLE),
        ("RLY-D007", "revocation_status", REVOCATION_STATUS),
        ("RLY-D009", "interruption", INTERRUPTION),
    )
    for code, name, allowed in checks:
        problems += enum_problem(code, name, decl.get(name), allowed)
    if not isinstance(decl.get("enabled"), bool):
        problems.append(Problem("RLY-D010", "enabled must be a boolean"))
    return problems


def _source_problems(decl: Mapping[str, Any]) -> List[Problem]:
    """Require a #1368 object ID and a package digest for the source, and named destinations."""
    source = _mapping(decl.get("source"))
    problems = []
    if not is_object_id(source.get("object_id")):
        problems.append(Problem("RLY-I001", "source.object_id must be a #1368 UUIDv7 object ID"))
    if not is_sha256(source.get("package_digest")):
        problems.append(Problem("RLY-I002", "source.package_digest must be a SHA-256 manifest digest"))
    destinations = decl.get("destinations")
    if not isinstance(destinations, list) or not destinations or not all(destinations):
        problems.append(Problem("RLY-I003", "destinations must be a non-empty list of references"))
    return problems


_ACTIVATION_RULES = (
    (lambda d: d.get("enabled") is True, "RLY-X001", "relays cannot be enabled in phase 1; transfer is manual"),
    (
        lambda d: d.get("activation") in ("scheduled", "event_requested"),
        "RLY-X002",
        "scheduled and event_requested activation are representable but disabled",
    ),
    (lambda d: d.get("transport") == "direct", "RLY-X003", "direct transport needs a live network adapter"),
    (
        lambda d: any(d.get(f) for f in TRIGGER_FIELDS),
        "RLY-X004",
        "declared workflow, webhook, endpoint, peer or schedule triggers are never activated from a manifest",
    ),
    (
        lambda d: d.get("direction") == "bidirectional" or d.get("semantics") == "synchronize",
        "RLY-X005",
        "bidirectional synchronization stays disabled in phase 1",
    ),
    (lambda d: d.get("semantics") == "move", "RLY-X006", "move semantics would alter the source package"),
)


def _activation_problems(decl: Mapping[str, Any]) -> List[Problem]:
    """Refuse anything that would make a relay live from configuration alone."""
    return [Problem(code, message) for hit, code, message in _ACTIVATION_RULES if hit(decl)]


def _scope_problems(decl: Mapping[str, Any]) -> List[Problem]:
    """Require an explicit scope and fail closed on non-transferable classes and overlaps."""
    approved = set(decl.get("approved_scopes") or [])
    excluded = set(decl.get("excluded_scopes") or [])
    problems = []
    if not approved:
        problems.append(Problem("RLY-N001", "approved_scopes must name at least one content scope"))
    if approved & NON_TRANSFERABLE:
        problems.append(
            Problem("RLY-N002", f"non-transferable scopes cannot be relayed: {sorted(approved & NON_TRANSFERABLE)}")
        )
    if approved & excluded:
        problems.append(Problem("RLY-N003", f"scopes both approved and excluded: {sorted(approved & excluded)}"))
    return problems


def _reference_problems(decl: Mapping[str, Any]) -> List[Problem]:
    """Each requirement is a reference, and none may be a link, anchor, alias, digest or signature."""
    problems = []
    for name in REFERENCE_FIELDS:
        ref = decl.get(name)
        if not isinstance(ref, Mapping) or not ref.get("ref"):
            problems.append(Problem("RLY-A001", f"{name} must be given by reference"))
        elif ref.get("kind") in NOT_AUTHORIZATION:
            problems.append(Problem("RLY-A005", f"{name} cannot rest on a {ref.get('kind')}"))
    return problems


_BOUNDARY_RULES = (
    (lambda d: d.get("source_tenant") != d.get("destination_tenant"), "RLY-A004", "cross-tenant transfer fails closed"),
    (lambda d: d.get("source_user") != d.get("destination_user"), "RLY-A006", "cross-user transfer fails closed"),
    (lambda d: d.get("revocation_status") == "revoked", "RLY-A007", "the relay is revoked"),
)


def _live_authority_problems(decl: Mapping[str, Any], now: datetime) -> List[Problem]:
    """Authorization must be live, and consent too when a sensitive scope is approved."""
    problems = []
    auth = decl.get("authorization")
    if isinstance(auth, Mapping) and auth.get("ref"):
        problems += [Problem("RLY-A002", p.message) for p in live_ref(auth, now, "authorization")]
    if set(decl.get("approved_scopes") or []) & SENSITIVE_SCOPES:
        problems += [Problem("RLY-A003", p.message) for p in live_ref(decl.get("consent"), now, "consent")]
    return problems


def _authority_problems(decl: Mapping[str, Any], now: datetime) -> List[Problem]:
    """Check live authority, then that both sides share one tenant and user and the relay is unrevoked."""
    boundary = [Problem(code, message) for hit, code, message in _BOUNDARY_RULES if hit(decl)]
    return _live_authority_problems(decl, now) + boundary


def _mapping(value: Any) -> Mapping[str, Any]:
    """Return value when it is a mapping, else an empty dict."""
    return value if isinstance(value, Mapping) else {}


def _label_vocabulary_problems(source: Mapping[str, Any]) -> List[Problem]:
    """Check each source classification label against its State Classification vocabulary."""
    vocab = (Layer, ExecutionMode, EvidenceAuthority, DataTreatment)
    problems: List[Problem] = []
    for label, allowed in zip(CLASSIFICATION_LABELS, vocab):
        problems += enum_problem("RLY-L004", f"source_classification.{label}", source.get(label), allowed)
    return problems


def _classification_problems(decl: Mapping[str, Any]) -> List[Problem]:
    """Preserve layer, execution mode, evidence authority and data treatment; keep GUMAS in L2."""
    source = _mapping(decl.get("source_classification"))
    dest = _mapping(decl.get("destination_classification"))
    problems = _label_vocabulary_problems(source)
    changed = [label for label in CLASSIFICATION_LABELS if dest.get(label) != source.get(label)]
    if changed:
        problems.append(Problem("RLY-L001", f"transfer cannot change classification labels: {changed}"))
    if decl.get("source_system") == "gumas" and source.get("layer") != Layer.L2.value:
        problems.append(Problem("RLY-L002", "GUMAS state is L2 and stays L2"))
    if decl.get("promote_to_canon"):
        problems.append(Problem("RLY-L003", "imported content is never promoted into canon automatically"))
    return problems


def validate_relay(decl: Mapping[str, Any], now: datetime) -> List[Problem]:
    """Validate a relay declaration at time now. Nothing is transferred, scheduled or contacted."""
    now = require_aware(now, "now")
    problems = missing_fields(decl, RELAY_FIELDS, "RLY-F001")
    for check in (_dimension_problems, _source_problems, _activation_problems, _scope_problems, _reference_problems):
        problems += check(decl)
    problems += _authority_problems(decl, now) + _classification_problems(decl)
    return problems + find_plaintext_secrets(decl)


def relay_from_linked_repository(linked: Mapping[str, Any]) -> Dict[str, Any]:
    """Map a capsule ``LinkedRepository`` dict to a disabled draft relay plus notes on what it lacks.

    ``trust_level`` and ``access_token_name`` carry over only as notes: neither is
    trust, consent or authorization under the relay contract.
    """
    draft = {
        "relay_version": RELAY_VERSION,
        "destinations": [str(linked.get("repo_url") or "")] if linked.get("repo_url") else [],
        "direction": "pull",
        "transport": "offline_transfer",
        "activation": "manual",
        "enabled": False,
        "semantics": "copy",
        "conflict_policy": "stage_for_review",
        "lifecycle_state": "draft",
        "revocation_status": "active",
        "interruption": "abort_without_change",
    }
    notes = [
        f"trust_level {linked.get('trust_level')!r} is not a trust decision reference",
        "accepted_agents is not authorization",
        "last_sync records history; it never schedules a sync",
    ]
    if linked.get("access_token_name"):
        notes.append("access_token_name is a credential name; map it to authentication by reference")
    return {"draft": draft, "unmapped": [f for f in RELAY_FIELDS if f not in draft], "notes": notes}
