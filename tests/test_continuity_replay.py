"""Tests for replay and selective-inheritance declarations (issue #1378, phase 1)."""

import copy
import secrets
from datetime import datetime, timedelta, timezone

import pytest

from src.collab.continuity.ids import new_object_id
from src.collab.continuity.replay import (
    NON_TRANSFERABLE,
    validate_inheritance,
    validate_replay,
    validation_result,
)

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
LATER = (NOW + timedelta(days=1)).isoformat()
EARLIER = (NOW - timedelta(days=1)).isoformat()
DIGEST = "c" * 64


def _replay(**kw):
    """Return a documentary replay declaration from an L3 checkpoint."""
    base = {
        "replay_kind": "documentary",
        "determinism_status": "not_applicable",
        "source_layer": "L3",
        "execution_mode": "not_applicable",
        "evidence_authority": "reference_evidence",
        "entry_checkpoint": {"checkpoint_id": new_object_id(), "manifest_digest": DIGEST},
        "deliverables": ["timeline.md"],
        "dependencies": [],
        "initialization_order": ["load_manifest", "verify_checksums"],
        "validation_steps": ["checksums match"],
        "non_reproducible": [{"item": "model hidden state", "reason": "never captured"}],
        "external_calls": [],
        "requirements": {"filesystem": "read", "network": "none", "model": "none", "credentials": [], "human": "none"},
        "side_effects": [],
        "confirmation_gates": [],
        "limitations": ["reconstruction only"],
        "success_criteria": ["reviewer can inspect every artifact"],
    }
    base.update(kw)
    return base


def _deterministic(kind, layer, mode, system=None, **kw):
    """Return a deterministic simulation replay with full evidence."""
    evidence = {
        "inputs_digest": DIGEST,
        "versions": {"engine": "2.5"},
        "seed": 42,
        "equivalence_contract": "bytes",
        "reproduced_output_digest": DIGEST,
    }
    extra = {"source_system": system} if system else {}
    return _replay(
        replay_kind=kind,
        determinism_status="deterministic",
        source_layer=layer,
        execution_mode=mode,
        evidence_authority="operational_simulation_evidence",
        determinism_evidence=evidence,
        termination="stop at turn boundary; discard outputs",
        **extra,
        **kw,
    )


def _codes(problems):
    """Return problem codes."""
    return {p.code for p in problems}


@pytest.mark.unit
@pytest.mark.parametrize(
    "decl",
    [
        _replay(),
        _replay(replay_kind="contextual", evidence_authority="internal_assessment_evidence"),
        _deterministic("simulation", "L1", "l1_simulated_institutional_rehearsal"),
        _deterministic("simulation", "L2", "not_applicable", system="gumas"),
    ],
    ids=["documentary", "contextual", "l1_rehearsal", "l2_gumas"],
)
def test_positive_replay_fixtures_conform(decl):
    """Documentary, contextual, deterministic L1 rehearsal and deterministic L2 GUMAS replay conform."""
    assert validate_replay(decl) == []


@pytest.mark.unit
@pytest.mark.parametrize(
    "decl,code",
    [
        (_replay(replay_kind="full_runtime", termination="x"), "REP-K001"),
        (_replay(result_layer="L1"), "REP-L001"),
        (_replay(result_execution_mode="real_world_internal_exercise"), "REP-L002"),
        (_deterministic("simulation", "L1", "not_applicable", system="gumas"), "REP-L003"),
        (_deterministic("simulation", "L2", "l1_simulated_institutional_rehearsal"), "REP-L004"),
        (_replay(external_calls=["api.example"]), "REP-S001"),
        (_replay(determinism_status="deterministic"), "REP-T001"),
        (_replay(side_effects=[{"name": "write"}]), "REP-K002"),
        (_replay(replay_kind="contextual", restores_model_state=True), "REP-K003"),
        (_replay(replay_kind="resurrection"), "REP-D001"),
        (_replay(entry_checkpoint={"checkpoint_id": "cp-1"}), "REP-C001"),
    ],
)
def test_negative_replay_fixtures_fail(decl, code):
    """Full runtime, layer mutation, hidden effects and unsupported claims are refused."""
    assert code in _codes(validate_replay(decl))


@pytest.mark.unit
def test_irreversible_effect_needs_gate_and_executing_replay_needs_termination():
    """A simulation with an irreversible effect needs a named gate; without termination it fails."""
    decl = _deterministic(
        "simulation",
        "L2",
        "not_applicable",
        system="gumas",
        external_calls=["sim-store"],
        side_effects=[{"name": "publish", "irreversible": True}],
    )
    assert "REP-S002" in _codes(validate_replay(decl))
    decl["confirmation_gates"] = [{"effect": "publish", "approver": "owner"}]
    assert validate_replay(decl) == []
    del decl["termination"]
    assert "REP-S003" in _codes(validate_replay(decl))


@pytest.mark.unit
def test_dimensions_are_independent_and_required():
    """Simulation and deterministic coexist; a missing field is reported, not defaulted."""
    decl = _replay()
    del decl["side_effects"]
    assert "REP-F001" in _codes(validate_replay(decl))


@pytest.mark.unit
def test_replay_secret_is_refused():
    """A plaintext credential inside a declaration fails."""
    decl = _replay(requirements={"api_key": secrets.token_urlsafe(16)})
    assert "POL-K001" in _codes(validate_replay(decl))


def _inherit(**kw):
    """Return a reference-only inheritance declaration."""
    classification = {"layer": "L3", "execution_mode": "not_applicable"}
    base = {
        "inheritance_mode": "reference_only",
        "parent_object_id": new_object_id(),
        "included_scopes": ["decisions", "summaries"],
        "excluded_scopes": sorted(NON_TRANSFERABLE),
        "conflict_policy": "stage_for_review",
        "revocation_behavior": "withdraw_inherited",
        "tenant": "t1",
        "source_classification": dict(classification),
        "resulting_classification": dict(classification),
    }
    base.update(kw)
    return base


def _live(**kw):
    """Return a live consent or authorization reference."""
    base = {"ref": "grant-1", "expires_at": LATER}
    base.update(kw)
    return base


@pytest.mark.unit
def test_reference_only_inheritance_conforms():
    """Reference-only inheritance of non-sensitive scopes needs no grant."""
    assert validate_inheritance(_inherit(), NOW) == []


@pytest.mark.unit
@pytest.mark.parametrize(
    "decl,code",
    [
        (_inherit(included_scopes=["plaintext_secrets"]), "INH-N001"),
        (_inherit(included_scopes=["decisions"], excluded_scopes=["decisions"]), "INH-N002"),
        (_inherit(inheritance_mode="full_context", excluded_scopes=[], authorization=_live()), "INH-N003"),
        (_inherit(inheritance_mode="selective"), "INH-A001"),
        (_inherit(inheritance_mode="selective", authorization=_live(revoked=True)), "INH-A002"),
        (_inherit(inheritance_mode="selective", authorization=_live(expires_at=EARLIER)), "INH-A002"),
        (_inherit(included_scopes=["personal_data"]), "INH-A001"),
        (_inherit(target_tenant="t2"), "INH-A004"),
        (_inherit(resulting_classification={"layer": "L1", "execution_mode": "not_applicable"}), "INH-L001"),
        (_inherit(parent_object_id="thread-7"), "INH-D004"),
        (_inherit(copies_content=True), "INH-D005"),
        (_inherit(inheritance_mode="checkpoint_based", authorization=_live()), "REP-C001"),
    ],
)
def test_negative_inheritance_fixtures_fail_closed(decl, code):
    """Secrets, revoked or expired rights, missing consent and layer changes fail closed."""
    assert code in _codes(validate_inheritance(decl, NOW))


@pytest.mark.unit
def test_sensitive_selective_inheritance_with_live_refs_conforms():
    """Selective inheritance of personal data needs live consent and authorization, then conforms."""
    decl = _inherit(
        inheritance_mode="selective",
        included_scopes=["personal_data"],
        authorization=_live(),
        consent=_live(ref="consent-1"),
    )
    assert validate_inheritance(decl, NOW) == []


@pytest.mark.unit
def test_parentage_is_not_permission():
    """A valid parent ID alone does not authorize selective inheritance."""
    decl = _inherit(inheritance_mode="selective")
    assert "INH-A001" in _codes(validate_inheritance(decl, NOW))


@pytest.mark.unit
def test_validation_never_reports_replay_or_transfer():
    """A passing result says the declaration conforms, not that anything happened."""
    result = validation_result("replay", validate_replay(_replay()))
    assert result["declaration_conforms"] is True
    assert result["replay_performed"] is False
    assert result["transfer_performed"] is False


@pytest.mark.unit
def test_validators_do_not_mutate_declarations():
    """Validation reads only."""
    decl = _inherit(inheritance_mode="selective", authorization=_live())
    before = copy.deepcopy(decl)
    validate_inheritance(decl, NOW)
    assert decl == before


@pytest.mark.unit
def test_fixtures_match_schema():
    """Positive fixtures validate against the JSON schema."""
    import json
    from pathlib import Path

    import jsonschema

    schema_path = (
        Path(__file__).resolve().parents[1] / "schemas/continuity/continuity_replay_inheritance.v0.1.schema.json"
    )
    schema = json.loads(schema_path.read_text())
    jsonschema.validate({"replay": _replay(), "inheritance": _inherit()}, schema)
    bad = {"replay": _replay(replay_kind="resurrection")}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, schema)


@pytest.mark.unit
@pytest.mark.parametrize("seed,accepted", [(0, True), (None, False), ("", False)])
def test_seed_zero_is_evidence(seed, accepted):
    """A simulation seeded with 0 is reproducible; one with no seed is not."""
    decl = _deterministic("simulation", "L2", "not_applicable", system="gumas")
    decl["determinism_evidence"]["seed"] = seed
    assert ("REP-T001" not in _codes(validate_replay(decl))) is accepted


@pytest.mark.unit
@pytest.mark.security
def test_sensitive_reference_only_inheritance_needs_authorization():
    """Referencing personal data needs live authorization as well as consent."""
    decl = _inherit(included_scopes=["personal_data"], consent=_live(ref="consent-1"))
    assert _codes(validate_inheritance(decl, NOW)) == {"INH-A001"}
    decl["authorization"] = _live()
    assert validate_inheritance(decl, NOW) == []
