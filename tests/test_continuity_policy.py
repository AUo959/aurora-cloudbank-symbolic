"""Tests for trust, consent, lifecycle and preservation-safety policy mapping (issue #1380, phase 1)."""

import json
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jsonschema
import pytest

from src.collab.continuity.policy import (
    IntegrityStatus,
    PackageLifecycle,
    PolicyError,
    PolicyState,
    SignatureStatus,
    Transition,
    apply_transitions,
    capsule_policy_view,
    signature_algorithm_problems,
    validate_transition,
)
from src.collab.continuity.policy_decision import (
    AuthorityMode,
    AuthorizationGrant,
    Confirmation,
    ConsentRecord,
    ContentClass,
    Operation,
    OperationRequest,
    evaluate,
)
from src.collab.continuity.policy_records import (
    deletion_evidence_problems,
    deletion_summary,
    executable_content_problems,
    find_plaintext_secrets,
    secret_reference_problems,
)

REPO = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((REPO / "schemas/continuity/continuity_policy_records.v0.1.schema.json").read_text())
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
DAY = timedelta(days=1)
DIGEST = "a" * 64
VERIFIED = PolicyState(integrity_status=IntegrityStatus.VERIFIED)


def _codes(problems):
    """Return the set of problem codes."""
    return {p.code for p in problems}


def _request(operation=Operation.COPY, classes=frozenset(), **kw):
    """Return a request by olivia in tenant t1 on resource r1."""
    base = dict(
        operation=operation,
        actor="olivia",
        tenant="t1",
        resource="r1",
        revision="rev1",
        purpose="audit",
        at=NOW,
        content_classes=frozenset(classes),
    )
    base.update(kw)
    return OperationRequest(**base)


def _grant(operations=(Operation.COPY,), **kw):
    """Return an active real grant for olivia."""
    base = dict(
        grant_id="g1",
        actor="olivia",
        operations=frozenset(operations),
        resource="r1",
        tenant="t1",
        valid_from=NOW - DAY,
        valid_until=NOW + DAY,
    )
    base.update(kw)
    return AuthorizationGrant(**base)


def _consent(**kw):
    """Return active real consent for copying personal data for audit."""
    base = dict(
        consent_id="c1",
        consenting_party="person:1",
        authority_basis="signed form",
        authority_mode=AuthorityMode.REAL,
        purpose="audit",
        permitted_operations=frozenset({Operation.COPY}),
        covered_classes=frozenset({ContentClass.PERSONAL_DATA}),
        issued_at=NOW - DAY,
        expires_at=NOW + DAY,
        tenant="t1",
        resource="r1",
        revocation_method="email",
    )
    base.update(kw)
    return ConsentRecord(**base)


def _confirm(operation=Operation.COPY, **kw):
    """Return a confirmation for olivia's action on rev1."""
    base = dict(
        confirmed_by="travis", actor="olivia", operation=operation, revision="rev1", scope="t1/r1", expires_at=NOW + DAY
    )
    base.update(kw)
    return Confirmation(**base)


def _transition(dimension, old, new, **evidence):
    """Return a transition by a named actor."""
    return Transition(dimension, old, new, actor="olivia", at=NOW, scope="t1/r1", reason="test", evidence=evidence)


@pytest.mark.unit
def test_default_state_is_most_restrictive_and_independent():
    """Defaults deny, and setting one dimension changes no other."""
    state = PolicyState.from_dict({"signature_status": "verified", "organizational_trust": "trusted"})
    assert state.authorization_status.value == "absent"
    assert state.consent_status.value == "absent"
    assert state.integrity_status is IntegrityStatus.UNVERIFIED
    with pytest.raises(PolicyError):
        PolicyState.from_dict({"trust_level": "high"})


@pytest.mark.unit
def test_signature_and_trust_grant_no_operation():
    """A verified signature and organizational trust with no grant is denied."""
    state = PolicyState.from_dict(
        {"integrity_status": "verified", "signature_status": "verified", "organizational_trust": "trusted"}
    )
    decision = evaluate(_request(Operation.REFERENCE), state)
    assert not decision.allowed
    assert "POL-D010" in _codes(decision.problems)


@pytest.mark.unit
def test_in_scope_operation_is_allowed():
    """An in-scope grant, verified integrity and no sensitive class allow a plain copy."""
    assert evaluate(_request(), VERIFIED, grant=_grant()).allowed


@pytest.mark.unit
@pytest.mark.parametrize(
    "grant,code",
    [
        (_grant(valid_until=NOW - DAY), "POL-D012"),
        (_grant(revoked_at=NOW - timedelta(hours=1)), "POL-D012"),
        (_grant(actor="mallory"), "POL-D013"),
        (_grant(operations=(Operation.REFERENCE,)), "POL-D013"),
        (_grant(tenant="t2"), "POL-D014"),
        (_grant(authority_mode=AuthorityMode.SIMULATED), "POL-D011"),
    ],
)
def test_authorization_fails_closed(grant, code):
    """Expired, revoked, out-of-scope and simulated grants deny."""
    decision = evaluate(_request(), VERIFIED, grant=grant)
    assert not decision.allowed
    assert code in _codes(decision.problems)


@pytest.mark.unit
@pytest.mark.parametrize(
    "consent,code",
    [
        (None, "POL-D020"),
        (_consent(expires_at=NOW - timedelta(hours=1)), "POL-D022"),
        (_consent(revoked_at=NOW - timedelta(hours=1), revocation_evidence="ticket"), "POL-D022"),
        (_consent(authority_mode=AuthorityMode.SIMULATED), "POL-D021"),
        (_consent(authority_mode=AuthorityMode.FICTIONAL_ROLE), "POL-D021"),
        (_consent(purpose="training"), "POL-D023"),
        (_consent(covered_classes=frozenset({ContentClass.PUBLIC})), "POL-D024"),
        (_consent(tenant="t2"), "POL-D025"),
        (_consent(user="someone-else"), "POL-D025"),
    ],
)
def test_sensitive_copy_needs_scoped_unexpired_real_consent(consent, code):
    """Every consent failure mode denies a sensitive copy."""
    decision = evaluate(
        _request(classes={ContentClass.PERSONAL_DATA}),
        VERIFIED,
        grant=_grant(),
        consent=consent,
        confirmation=_confirm(),
    )
    assert not decision.allowed
    assert code in _codes(decision.problems)


@pytest.mark.unit
def test_sensitive_copy_with_consent_and_confirmation_is_allowed():
    """The full chain allows the export and the missing confirmation alone denies it."""
    request = _request(classes={ContentClass.PERSONAL_DATA})
    assert evaluate(request, VERIFIED, grant=_grant(), consent=_consent(), confirmation=_confirm()).allowed
    denied = evaluate(request, VERIFIED, grant=_grant(), consent=_consent())
    assert _codes(denied.problems) == {"POL-D030"}


@pytest.mark.unit
@pytest.mark.parametrize(
    "confirmation,code",
    [
        (_confirm(actor="mallory"), "POL-D031"),
        (_confirm(revision="rev2"), "POL-D031"),
        (_confirm(expires_at=NOW), "POL-D032"),
    ],
)
def test_confirmation_must_match_and_be_current(confirmation, code):
    """A confirmation for another actor or revision, or an expired one, does not count."""
    decision = evaluate(
        _request(Operation.RELAY), VERIFIED, grant=_grant((Operation.RELAY,)), confirmation=confirmation
    )
    assert code in _codes(decision.problems)


@pytest.mark.unit
def test_execution_is_always_disabled():
    """Even a fully granted and confirmed execution request is denied."""
    decision = evaluate(
        _request(Operation.EXECUTION),
        VERIFIED,
        grant=_grant((Operation.EXECUTION,)),
        confirmation=_confirm(Operation.EXECUTION),
    )
    assert _codes(decision.problems) == {"POL-E001"}


@pytest.mark.unit
def test_lifecycle_and_integrity_gate_operations():
    """Unverified integrity, withdrawn and archived revisions restrict operations."""
    assert "POL-D001" in _codes(evaluate(_request(), PolicyState(), grant=_grant()).problems)
    withdrawn = PolicyState(integrity_status=IntegrityStatus.VERIFIED, package_lifecycle=PackageLifecycle.WITHDRAWN)
    assert "POL-D002" in _codes(evaluate(_request(), withdrawn, grant=_grant()).problems)
    archived = PolicyState(integrity_status=IntegrityStatus.VERIFIED, package_lifecycle=PackageLifecycle.ARCHIVED)
    relay = evaluate(
        _request(Operation.RELAY), archived, grant=_grant((Operation.RELAY,)), confirmation=_confirm(Operation.RELAY)
    )
    assert "POL-D003" in _codes(relay.problems)


@pytest.mark.unit
def test_transition_rules_and_evidence():
    """Permitted transitions need their evidence; forbidden ones are refused."""
    ok = _transition(
        "integrity_status",
        "unverified",
        "verified",
        revision="r",
        digest_algorithm="sha256",
        expected_digest=DIGEST,
        observed_digest=DIGEST,
    )
    assert validate_transition(ok) == []
    mismatch = _transition(
        "integrity_status",
        "unverified",
        "verified",
        revision="r",
        digest_algorithm="sha256",
        expected_digest=DIGEST,
        observed_digest="b" * 64,
    )
    assert "POL-T004" in _codes(validate_transition(mismatch))
    assert "POL-T002" in _codes(validate_transition(_transition("signature_status", "revoked", "verified")))
    assert "POL-T003" in _codes(validate_transition(_transition("authorization_status", "absent", "active")))
    assert "POL-T002" in _codes(validate_transition(_transition("authorization_status", "expired", "active")))


@pytest.mark.unit
def test_digest_cannot_be_recorded_as_signature():
    """A sha256 'signature' is refused as digest-as-signature."""
    t = _transition(
        "signature_status",
        "unverified",
        "verified",
        revision="r",
        key_id="k",
        algorithm="sha256",
        signer_ref="s",
        verification_ref="v",
        revocation_checked_at="2026-12-19T00:00:00Z",
    )
    assert "POL-S001" in _codes(validate_transition(t))
    assert signature_algorithm_problems("ed25519") == []


@pytest.mark.unit
def test_apply_transitions_stops_at_first_refusal_and_keeps_history():
    """A refused transition leaves the prior state; revocation does not rewrite integrity."""
    integrity = _transition(
        "integrity_status",
        "unverified",
        "verified",
        revision="r",
        digest_algorithm="sha256",
        expected_digest=DIGEST,
        observed_digest=DIGEST,
    )
    sig = _transition("signature_status", "unsigned", "unverified", revision="r", signature_ref="sig1")
    revoke = _transition("signature_status", "unverified", "revoked", revocation_ref="crl-1")
    bad = _transition("signature_status", "revoked", "verified")
    state, problems = apply_transitions(PolicyState(), [integrity, sig, revoke, bad])
    assert state.signature_status is SignatureStatus.REVOKED
    assert state.integrity_status is IntegrityStatus.VERIFIED
    assert problems
    assert problems[0].message.startswith("transition 3")


@pytest.mark.unit
def test_capsule_digest_maps_to_integrity_not_signature():
    """The existing capsule 'signature' and signed=True do not make a capsule signed."""
    view = capsule_policy_view({"signature": DIGEST, "signed": True})
    assert view["integrity_digest"] == {"algorithm": "sha256", "value": DIGEST}
    assert view["state"]["signature_status"] == "unsigned"
    assert view["state"]["integrity_status"] == "unverified"
    assert view["ignored_labels"] == ["signed"]


@pytest.mark.unit
def test_plaintext_secrets_are_found_without_echoing_values():
    """Named secret fields and token-shaped values are reported by path only."""
    token = "gh" + "p_" + secrets.token_hex(20)
    record = {
        "api_key": secrets.token_urlsafe(16),
        "notes": [f"use {token}"],
        "db_password_ref": "vault://db/pw",
        "password": "vault://svc/pw",
    }
    problems = find_plaintext_secrets(record)
    assert {p.message.split(";")[0] for p in problems} == {
        "plaintext secret at api_key",
        "plaintext secret at notes[0]",
    }
    assert all(token not in p.message for p in problems)
    assert "POL-K003" in _codes(secret_reference_problems(["vault://ok", "plain"]))


def _declaration(**kw):
    """Return a complete executable-content declaration."""
    base = {
        f: "declared"
        for f in (
            "content_id",
            "digest",
            "runtime",
            "filesystem",
            "network",
            "models",
            "permissions",
            "expected_effects",
            "sandbox",
            "approval",
            "rollback",
        )
    }
    base.update({"dependencies": [], "secret_refs": ["vault://exec/token"]})
    base.update(kw)
    return base


@pytest.mark.unit
def test_executable_declaration_cannot_activate_execution():
    """A complete declaration passes but activates nothing; activation fields are refused."""
    assert executable_content_problems(_declaration()) == []
    assert "POL-E002" in _codes(executable_content_problems(_declaration(execute_on_import=True)))
    assert "POL-E002" in _codes(executable_content_problems(_declaration(runtime={"enabled": "yes"})))
    assert "POL-E003" in _codes(executable_content_problems({"content_id": "x"}))


def _deletion(**kw):
    """Return complete purge evidence with every store removed."""
    base = {
        "action": "purge",
        "scope": "pkg rev1",
        "authority": "travis",
        "timestamp": "2026-12-19T12:00:00Z",
        "reason": "request",
        "verification_method": "store listing",
        "stores": {
            s: "removed" for s in ("primary", "replicas", "backups", "registries", "projections", "indexes", "caches")
        },
        "external_copies": [],
    }
    base.update(kw)
    return base


@pytest.mark.unit
def test_deletion_evidence_distinguishes_actions_and_unresolved_copies():
    """Purge needs every store and external copy resolved; archive is not deletion."""
    assert deletion_evidence_problems(_deletion()) == []
    stores = dict(_deletion()["stores"], caches="unresolved")
    assert "POL-R006" in _codes(deletion_evidence_problems(_deletion(stores=stores)))
    assert deletion_evidence_problems(_deletion(action="destroy", stores=stores)) == []
    external = [{"custodian": "provider"}]
    assert "POL-R006" in _codes(deletion_evidence_problems(_deletion(external_copies=external)))
    assert "POL-R002" in _codes(deletion_evidence_problems(_deletion(action="archive")))
    assert "POL-R004" in _codes(deletion_evidence_problems(_deletion(authority="")))
    summary = deletion_summary(_deletion(stores=stores))
    assert summary["unresolved"] == ["caches"]
    assert summary["valid"] is False


@pytest.mark.unit
def test_schema_accepts_records_and_rejects_merged_trust_ladder():
    """The JSON schema accepts the six-dimension state and refuses a single trust level."""
    jsonschema.validate({"policy_state": PolicyState().to_dict()}, SCHEMA)
    merged = {"policy_state": {**PolicyState().to_dict(), "trust_level": "high"}}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(merged, SCHEMA)
    jsonschema.validate({"deletion_evidence": _deletion()}, SCHEMA)


@pytest.mark.unit
@pytest.mark.security
@pytest.mark.parametrize("prohibited", ["audit", " Audit "])
def test_a_prohibited_use_is_denied(prohibited):
    """Consent that prohibits the requested purpose denies it, whatever the case or spacing."""
    decision = evaluate(
        _request(classes={ContentClass.PERSONAL_DATA}),
        VERIFIED,
        grant=_grant(),
        consent=_consent(prohibited_uses=("resale", prohibited)),
        confirmation=_confirm(),
    )
    assert _codes(decision.problems) == {"POL-D026"}


@pytest.mark.unit
@pytest.mark.security
@pytest.mark.parametrize("scope,allowed", [("r1", True), ("t1/r1", True), ("r2", False), ("t2/r1", False), ("", False)])
def test_a_confirmation_covers_only_its_own_scope(scope, allowed):
    """A confirmation issued for another resource or tenant does not count."""
    decision = evaluate(
        _request(Operation.RELAY),
        VERIFIED,
        grant=_grant((Operation.RELAY,)),
        confirmation=_confirm(Operation.RELAY, scope=scope),
    )
    assert _codes(decision.problems) == (set() if allowed else {"POL-D033"})
