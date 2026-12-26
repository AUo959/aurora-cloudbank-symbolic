"""Tests for relay declarations, offline transfer planning and registry discovery (issue #1379, phase 1)."""

import copy
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jsonschema
import pytest

from src.collab.capsule_schema import LinkedRepository
from src.collab.continuity.ids import new_object_id
from src.collab.continuity.package import canonical_digest
from src.collab.continuity.relay import RELAY_FIELDS, relay_from_linked_repository, validate_relay
from src.collab.continuity.relay_transfer import (
    discovery_projection,
    plan_offline_transfer,
    validate_registry_entry,
)

SCHEMA = Path(__file__).resolve().parents[1] / "schemas/continuity/continuity_relay.v0.1.schema.json"
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
LATER = (NOW + timedelta(days=1)).isoformat()
EARLIER = (NOW - timedelta(days=1)).isoformat()
STATE_BYTES = b'{"station": "Orion"}\n'
NOTES_BYTES = b"handoff notes\n"


def _artifact(aid, scope, data, **kw):
    """Return one included artifact with a checksum over data."""
    art = {
        "artifact_id": aid,
        "role": "snapshot",
        "path": f"{aid}.json",
        "inclusion_state": "included",
        "sha256": hashlib.sha256(data).hexdigest(),
        "scope": scope,
        "provenance": {"source": "tools/snapshot", "captured_at": NOW.isoformat()},
    }
    art.update(kw)
    return art


def _manifest(*extra):
    """Return a valid continuity package with two in-scope artifacts plus any extras."""
    artifacts = [
        _artifact("state", "continuity_state", STATE_BYTES),
        _artifact("notes", "handoff_notes", NOTES_BYTES),
        *extra,
    ]
    return {
        "manifest_version": "aurora.continuity_package/0.1",
        "export_id": new_object_id(),
        "object_id": new_object_id(),
        "namespace": "aurora-project",
        "created_by": "olivia.nguyen",
        "created_at": NOW.isoformat(),
        "classification": {"canon_status": "proposed_design", "layer": "L3"},
        "artifacts": artifacts,
        "restore_order": [a["artifact_id"] for a in artifacts],
    }


def _relay(manifest, **kw):
    """Return a conforming manual offline copy relay for manifest."""
    labels = {
        "layer": "L3",
        "execution_mode": "not_applicable",
        "evidence_authority": "reference_evidence",
        "data_treatment": "reference_data",
    }
    base = {
        "relay_id": new_object_id(),
        "relay_version": "aurora.continuity_relay/0.1",
        "source": {"object_id": manifest["object_id"], "package_digest": canonical_digest(manifest)},
        "destinations": ["offline://review-bay/aurora-project"],
        "direction": "push",
        "transport": "offline_transfer",
        "activation": "manual",
        "enabled": False,
        "semantics": "copy",
        "approved_scopes": ["continuity_state", "handoff_notes"],
        "excluded_scopes": ["plaintext_secrets", "credentials"],
        "authentication": {"ref": "policy://auth/operator-session"},
        "encryption": {"ref": "policy://encryption/at-rest-aes256"},
        "trust": {"ref": "decision://trust/olivia-nguyen-2026-12"},
        "consent": {"ref": "consent://not-required/reference-data", "expires_at": LATER},
        "authorization": {"ref": "grant://relay/manual-copy", "expires_at": LATER},
        "conflict_policy": "stage_for_review",
        "lifecycle_state": "proposed",
        "revocation_status": "active",
        "audit_destination": "ledger://insight/continuity-relay",
        "interruption": "abort_without_change",
        "side_effects": [],
        "source_classification": dict(labels),
        "destination_classification": dict(labels),
        "source_tenant": "aurora",
        "destination_tenant": "aurora",
        "source_user": "olivia.nguyen",
        "destination_user": "olivia.nguyen",
    }
    base.update(kw)
    return base


def _codes(decl):
    """Return the set of relay problem codes."""
    return {p.code for p in validate_relay(decl, NOW)}


def _write(root, manifest):
    """Write the included artifact files for manifest under root."""
    payloads = {"state": STATE_BYTES, "notes": NOTES_BYTES}
    for art in manifest["artifacts"]:
        if art["artifact_id"] in payloads:
            (root / art["path"]).write_bytes(payloads[art["artifact_id"]])


@pytest.mark.unit
def test_conforming_relay_passes_schema_and_validator():
    """Accept a manual offline copy relay and match the JSON schema."""
    manifest = _manifest()
    decl = _relay(manifest)
    jsonschema.validate({"relay": decl}, json.loads(SCHEMA.read_text(encoding="utf-8")))
    assert validate_relay(decl, NOW) == []


@pytest.mark.unit
def test_missing_fields_are_named():
    """Report every undeclared field."""
    decl = _relay(_manifest())
    del decl["conflict_policy"]
    assert "RLY-F001" in _codes(decl)


@pytest.mark.unit
@pytest.mark.parametrize("value", ["manual", "offline_transfer", "store_and_forward"])
def test_direction_transport_conflation_rejected(value):
    """Refuse an activation or transport value written as a direction."""
    assert "RLY-D008" in _codes(_relay(_manifest(), direction=value))


@pytest.mark.unit
@pytest.mark.parametrize(
    "field,value,code",
    [
        ("enabled", True, "RLY-X001"),
        ("activation", "scheduled", "RLY-X002"),
        ("activation", "event_requested", "RLY-X002"),
        ("transport", "direct", "RLY-X003"),
        ("webhooks", ["https://example.invalid/hook"], "RLY-X004"),
        ("workflow_triggers", ["repository_dispatch"], "RLY-X004"),
        ("direction", "bidirectional", "RLY-X005"),
        ("semantics", "synchronize", "RLY-X005"),
        ("semantics", "move", "RLY-X006"),
    ],
)
def test_live_activation_refused(field, value, code):
    """No relay goes live from configuration alone in phase 1."""
    assert code in _codes(_relay(_manifest(), **{field: value}))


@pytest.mark.unit
def test_store_and_forward_manual_is_allowed():
    """Store-and-forward does not imply background scheduling and is accepted when manual."""
    assert validate_relay(_relay(_manifest(), transport="store_and_forward"), NOW) == []


@pytest.mark.unit
def test_scope_rules():
    """Require an explicit scope and refuse non-transferable or overlapping scopes."""
    manifest = _manifest()
    assert "RLY-N001" in _codes(_relay(manifest, approved_scopes=[]))
    assert "RLY-N002" in _codes(_relay(manifest, approved_scopes=["l1_operational_authority"]))
    assert "RLY-N003" in _codes(_relay(manifest, excluded_scopes=["handoff_notes"]))


@pytest.mark.unit
@pytest.mark.parametrize("kind", ["linked_repo", "shared_anchor", "alias", "digest", "signature"])
def test_links_and_signatures_are_not_authorization(kind):
    """A linked repo, anchor, alias, digest or signature never stands in for authorization."""
    decl = _relay(_manifest(), authorization={"ref": "x", "kind": kind, "expires_at": LATER})
    assert "RLY-A005" in _codes(decl)


@pytest.mark.unit
def test_missing_reference_fails():
    """Authentication, encryption, trust and authorization are required by reference."""
    assert "RLY-A001" in _codes(_relay(_manifest(), encryption=None))


@pytest.mark.unit
def test_revoked_or_expired_authorization_fails():
    """Authorization must be live."""
    manifest = _manifest()
    revoked = {"ref": "grant://x", "expires_at": LATER, "revoked": True}
    expired = {"ref": "grant://x", "expires_at": EARLIER}
    assert "RLY-A002" in _codes(_relay(manifest, authorization=revoked))
    assert "RLY-A002" in _codes(_relay(manifest, authorization=expired))


@pytest.mark.unit
def test_sensitive_scope_needs_live_consent():
    """Sensitive scopes need consent that is unrevoked and unexpired."""
    decl = _relay(
        _manifest(),
        approved_scopes=["identity_linked_memory"],
        consent={"ref": "consent://x", "expires_at": EARLIER},
    )
    assert "RLY-A003" in _codes(decl)


@pytest.mark.unit
def test_cross_tenant_and_cross_user_fail_closed():
    """Different tenants or users on either side are refused."""
    manifest = _manifest()
    assert "RLY-A004" in _codes(_relay(manifest, destination_tenant="other"))
    assert "RLY-A006" in _codes(_relay(manifest, destination_user="someone.else"))


@pytest.mark.unit
def test_revoked_relay_fails():
    """A revoked relay never conforms."""
    assert "RLY-A007" in _codes(_relay(_manifest(), revocation_status="revoked"))


@pytest.mark.unit
@pytest.mark.parametrize("label", ["layer", "execution_mode", "evidence_authority", "data_treatment"])
def test_classification_labels_are_preserved(label):
    """Transfer cannot change layer, execution mode, evidence authority or data treatment."""
    decl = _relay(_manifest())
    decl["destination_classification"][label] = "L1" if label == "layer" else "first_class_operational_data"
    assert "RLY-L001" in _codes(decl)


@pytest.mark.unit
def test_gumas_state_stays_l2():
    """GUMAS determinism boundary: GUMAS state must be classified L2."""
    assert "RLY-L002" in _codes(_relay(_manifest(), source_system="gumas"))


@pytest.mark.unit
def test_gumas_l2_relay_conforms():
    """An L2 GUMAS relay with unchanged labels conforms."""
    decl = _relay(_manifest(), source_system="gumas")
    decl["source_classification"]["layer"] = "L2"
    decl["destination_classification"]["layer"] = "L2"
    assert validate_relay(decl, NOW) == []


@pytest.mark.unit
def test_canon_promotion_refused():
    """Imported content is never promoted into canon automatically."""
    assert "RLY-L003" in _codes(_relay(_manifest(), promote_to_canon=True))


@pytest.mark.unit
def test_plaintext_secret_in_declaration_refused():
    """A secret value anywhere in the declaration fails without echoing it."""
    value = secrets.token_urlsafe(24)
    problems = validate_relay(_relay(_manifest(), authentication={"ref": "x", "token": value}), NOW)
    assert any(p.code == "POL-K001" for p in problems)
    assert all(value not in p.message for p in problems)


@pytest.mark.unit
def test_naive_time_rejected():
    """The validation time must be timezone-aware."""
    naive = datetime(2026, 12, 19, 12, 0)
    decl = _relay(_manifest())
    with pytest.raises(ValueError):
        validate_relay(decl, naive)


@pytest.mark.unit
def test_offline_transfer_stages_without_writing(tmp_path):
    """Verify integrity first, stage in-scope items for review, and change nothing."""
    manifest = _manifest()
    _write(tmp_path, manifest)
    snapshot = copy.deepcopy(manifest)
    receipt = plan_offline_transfer(_relay(manifest), manifest, NOW, root=tmp_path)
    assert receipt["status"] == "staged_for_review"
    assert receipt["integrity_verified"] is True
    assert [i["artifact_id"] for i in receipt["staged_for_review"]] == ["state", "notes"]
    assert receipt["transfer_performed"] is False
    assert receipt["canon_promoted"] is False
    assert manifest == snapshot
    assert receipt["source_digest_before"] == receipt["source_digest_after"]
    events = [e["event"] for e in receipt["custody_events"]]
    assert events == ["transfer_requested", "integrity_verified", "staged_for_review"]


@pytest.mark.unit
def test_integrity_checked_before_staging(tmp_path):
    """A tampered file refuses the whole transfer and stages nothing."""
    manifest = _manifest()
    _write(tmp_path, manifest)
    (tmp_path / "state.json").write_bytes(b"tampered\n")
    receipt = plan_offline_transfer(_relay(manifest), manifest, NOW, root=tmp_path)
    assert receipt["status"] == "refused_integrity"
    assert receipt["staged_for_review"] == []
    assert any("PKG-C006" in p["message"] for p in receipt["problems"])


@pytest.mark.unit
def test_source_identity_and_digest_must_match():
    """A package that is not the declared source is refused."""
    manifest = _manifest()
    decl = _relay(manifest)
    other = copy.deepcopy(manifest)
    other["object_id"] = new_object_id()
    codes = {p["code"] for p in plan_offline_transfer(decl, other, NOW)["problems"]}
    assert codes >= {"TRF-I001", "TRF-I002"}


@pytest.mark.unit
def test_nonconforming_declaration_refused_before_integrity():
    """An enabled relay is refused before the package is read."""
    manifest = _manifest()
    receipt = plan_offline_transfer(_relay(manifest, enabled=True), manifest, NOW)
    assert receipt["status"] == "refused_declaration"
    assert receipt["integrity_verified"] is False


@pytest.mark.unit
def test_restricted_content_is_excluded():
    """Out-of-scope, non-transferable, revoked, expired, consent-restricted and secret-bearing items stay out."""
    extras = [
        _artifact("other", "unrelated_scope", b"x"),
        _artifact("flagged", "handoff_notes", b"y", transferable=False),
        _artifact("revoked", "handoff_notes", b"z", revoked=True),
        _artifact("old", "handoff_notes", b"w", expires_at=EARLIER),
        _artifact("private", "handoff_notes", b"v", consent_restricted=True),
        _artifact("leaky", "handoff_notes", b"u", notes={"token": secrets.token_urlsafe(24)}),
    ]
    manifest = _manifest(*extras)
    receipt = plan_offline_transfer(_relay(manifest), manifest, NOW)
    reasons = {e["artifact_id"]: e["reason"] for e in receipt["excluded"]}
    assert reasons == {
        "other": "outside_approved_scope",
        "flagged": "non_transferable",
        "revoked": "revoked",
        "old": "expired",
        "private": "consent_restricted",
        "leaky": "secret_bearing",
    }
    assert [i["artifact_id"] for i in receipt["staged_for_review"]] == ["state", "notes"]


@pytest.mark.unit
def test_conflicts_are_staged_for_review():
    """A differing destination copy becomes a conflict for review; an equal one is already present."""
    manifest = _manifest()
    held = {"state": "0" * 64, "notes": hashlib.sha256(NOTES_BYTES).hexdigest()}
    receipt = plan_offline_transfer(_relay(manifest), manifest, NOW, destination_checksums=held)
    assert [c["artifact_id"] for c in receipt["conflicts_for_review"]] == ["state"]
    assert [i["artifact_id"] for i in receipt["already_present"]] == ["notes"]
    assert receipt["staged_for_review"] == []


@pytest.mark.unit
def test_reject_conflict_policy():
    """With the reject policy a conflicting item is rejected, not staged."""
    manifest = _manifest()
    decl = _relay(manifest, conflict_policy="reject")
    receipt = plan_offline_transfer(decl, manifest, NOW, destination_checksums={"state": "0" * 64})
    assert [c["artifact_id"] for c in receipt["rejected_conflicts"]] == ["state"]


@pytest.mark.unit
def test_interruption_discards_partial_plan():
    """An interruption leaves no partial staging and the source unchanged."""
    manifest = _manifest()
    snapshot = copy.deepcopy(manifest)
    receipt = plan_offline_transfer(_relay(manifest), manifest, NOW, interrupt_after=1)
    assert receipt["status"] == "interrupted"
    assert receipt["staged_for_review"] == []
    assert manifest == snapshot
    assert receipt["custody_events"][-1]["event"] == "interrupted"


@pytest.mark.unit
def test_registry_projection_is_minimal():
    """Discovery keeps only minimum metadata and the result validates clean."""
    entry = {
        "object_id": new_object_id(),
        "display_name": "Aurora handoff",
        "version": "1",
        "integrity_ref": "sha256:" + "a" * 64,
        "private_summary": "should not travel",
        "consent_payload": {"purpose": "x"},
    }
    projected = discovery_projection(entry)
    assert set(projected) == {"object_id", "display_name", "version", "integrity_ref"}
    assert validate_registry_entry(projected) == []
    jsonschema.validate({"discovery_entry": projected}, json.loads(SCHEMA.read_text(encoding="utf-8")))
    assert "REG-S001" in {p.code for p in validate_registry_entry(entry)}


@pytest.mark.unit
def test_registry_entry_claims_no_permission():
    """Discovery never implies access, import, relay or execution."""
    entry = {
        "object_id": new_object_id(),
        "display_name": "x",
        "version": "1",
        "integrity_ref": "r",
        "may_import": True,
    }
    assert "REG-P001" in {p.code for p in validate_registry_entry(entry)}


@pytest.mark.unit
def test_registry_entry_with_secret_rejected():
    """A secret in discovery metadata is reported by path only."""
    value = secrets.token_urlsafe(24)
    entry = {"object_id": new_object_id(), "display_name": "x", "version": "1", "integrity_ref": "r"}
    entry["access_posture"] = {"token": value}
    problems = validate_registry_entry(entry)
    assert "REG-S002" in {p.code for p in problems}
    assert all(value not in p.message for p in problems)


@pytest.mark.unit
def test_linked_repository_maps_to_disabled_draft():
    """A LinkedRepository becomes a disabled manual draft; its trust level is not authorization."""
    linked = LinkedRepository(
        repo_url="https://github.com/AUo959/CanonRec",
        owner="AUo959",
        repo_name="CanonRec",
        access_token_name="CANONREC_READ",
        trust_level="trusted",
    ).to_dict()
    mapped = relay_from_linked_repository(linked)
    assert mapped["draft"]["enabled"] is False
    assert mapped["draft"]["activation"] == "manual"
    assert "authorization" in mapped["unmapped"]
    assert set(mapped["unmapped"]) <= set(RELAY_FIELDS)
    assert "RLY-F001" in _codes(mapped["draft"])


@pytest.mark.unit
@pytest.mark.parametrize("state", ["unavailable", "intentionally_omitted", "externally_referenced"])
def test_content_the_package_does_not_hold_is_not_staged(state):
    """An artifact the package only mentions cannot be staged as if it travelled."""
    absent = _artifact("absent", "handoff_notes", b"x", inclusion_state=state, unavailable_reason="not captured")
    manifest = _manifest(absent)
    manifest["restore_order"].remove("absent")
    receipt = plan_offline_transfer(_relay(manifest), manifest, NOW)
    assert receipt["excluded"] == [{"artifact_id": "absent", "reason": "content_not_held"}]
    assert [i["artifact_id"] for i in receipt["staged_for_review"]] == ["state", "notes"]


@pytest.mark.unit
def test_files_that_were_not_hashed_are_not_reported_verified():
    """Without the package folder only the manifest is checked, and the receipt says so."""
    manifest = _manifest()
    receipt = plan_offline_transfer(_relay(manifest), manifest, NOW)
    assert receipt["status"] == "staged_for_review"
    assert receipt["integrity_verified"] is False
    assert receipt["custody_events"][1]["event"] == "manifest_verified_only"


@pytest.mark.unit
@pytest.mark.security
def test_a_relay_cannot_relabel_its_package():
    """A relay whose source labels differ from the package's, or an artifact's, is refused."""
    manifest = _manifest()
    manifest["classification"]["layer"] = "L1"
    receipt = plan_offline_transfer(_relay(manifest), manifest, NOW)
    assert receipt["status"] == "refused_integrity"
    assert [p["code"] for p in receipt["problems"]] == ["TRF-I004"]
    mixed = _manifest(_artifact("sim", "handoff_notes", b"x", classification={"layer": "L2"}))
    codes = [p["code"] for p in plan_offline_transfer(_relay(mixed), mixed, NOW)["problems"]]
    assert codes == ["TRF-I004"]
