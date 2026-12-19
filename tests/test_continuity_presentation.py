"""Tests for the replaceable symbolic presentation profile (issue #1372, phase 1)."""

import copy
import json
import sys
from pathlib import Path

import jsonschema
import pytest

from src.collab.continuity.ids import new_object_id
from src.collab.continuity.presentation import (
    PROFILE_VERSION,
    ROLE_KINDS,
    strip_presentation,
    validate_presentation_object,
)

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from aurora.core.command_grammar import AuroraCommandCatalog  # noqa: E402

SCHEMA = Path(__file__).resolve().parents[1] / "schemas/continuity/continuity_presentation_profile.v0.1.schema.json"
RECORD_ID = new_object_id()
NOTE_ID = new_object_id()
KNOWN = {RECORD_ID, NOTE_ID}
COMMANDS = {d.canonical_head for d in AuroraCommandCatalog().definitions}


def _obj(object_type, **kw):
    """Return a conforming presentation object of object_type."""
    base = {
        "object_id": new_object_id(),
        "object_type": object_type,
        "profile_version": PROFILE_VERSION,
        "label": "Example label",
        "references": [{"kind": "canonical", "ref": RECORD_ID}],
        "disclosure": "presentation only; see referenced record",
    }
    base.update(kw)
    return base


def _codes(obj):
    """Return problem codes for obj against the known records and real commands."""
    return {p.code for p in validate_presentation_object(obj, KNOWN, COMMANDS)}


EXAMPLES = [
    _obj("persona", role_kind="software", label="Example steward persona", voice="plain"),
    _obj("glyph", references=[], label="Continuity glyph", category="navigation"),
    _obj("seal", label="Continuity seal", claims_verified=False, branding=True),
    _obj("workflow_role", role_kind="presentation_only", label="Gamma sweep perspective"),
    _obj(
        "ritual_alias",
        label="Hold the thread",
        command_id="LOCKMEM",
        references=[{"kind": "interpretive", "ref": NOTE_ID}],
    ),
]


@pytest.mark.unit
@pytest.mark.parametrize("obj", EXAMPLES, ids=[e["object_type"] for e in EXAMPLES])
def test_migration_examples_conform(obj):
    """Each representative migration example validates clean."""
    jsonschema.validate(obj, json.loads(SCHEMA.read_text(encoding="utf-8")))
    assert validate_presentation_object(obj, KNOWN, COMMANDS) == []


@pytest.mark.unit
def test_six_role_kinds_are_distinct():
    """Human, software, fictional, simulated, presentation-only and unknown are separate kinds."""
    assert ROLE_KINDS == {"human", "software", "fictional", "simulated_role", "presentation_only", "unknown"}
    for kind in ROLE_KINDS:
        assert "PRS-R001" not in _codes(_obj("persona", role_kind=kind))


@pytest.mark.unit
def test_named_role_must_declare_kind():
    """A persona without a role kind is refused."""
    assert "PRS-R001" in _codes(_obj("persona"))


@pytest.mark.unit
@pytest.mark.parametrize("kind", ["fictional", "simulated_role", "presentation_only"])
def test_non_human_roles_never_enter_l1(kind):
    """Fictional, simulated and presentation-only roles cannot be promoted into L1 registries."""
    assert "PRS-R002" in _codes(_obj("workflow_role", role_kind=kind, l1_registry=True))


@pytest.mark.unit
def test_references_required_and_resolved():
    """Non-glyph objects reference real records."""
    assert "PRS-I001" in _codes(_obj("persona", role_kind="software", references=[]))
    assert "PRS-I002" in _codes(_obj("seal", references=[{"kind": "vibe", "ref": RECORD_ID}]))
    assert "PRS-I003" in _codes(_obj("seal", references=[{"kind": "canonical", "ref": new_object_id()}]))


@pytest.mark.unit
def test_seal_claiming_verification_needs_signature_evidence():
    """A seal is branding unless it carries cryptographic verification evidence."""
    assert "PRS-S001" in _codes(_obj("seal", claims_verified=True))
    digest_seal = _obj(
        "seal",
        claims_verified=True,
        signature_evidence={"algorithm": "sha256", "key_id": "k1", "verified_at": "2026-12-19T12:00:00+00:00"},
    )
    assert "PRS-S002" in _codes(digest_seal)
    signed = _obj(
        "seal",
        claims_verified=True,
        signature_evidence={"algorithm": "ed25519", "key_id": "k1", "verified_at": "2026-12-19T12:00:00+00:00"},
    )
    assert validate_presentation_object(signed, KNOWN, COMMANDS) == []


@pytest.mark.unit
@pytest.mark.parametrize("claim", ["executes", "persists", "measures", "authorizes"])
def test_claims_without_evidence_rejected(claim):
    """Execution, persistence, measurement and authority claims need an evidence reference."""
    assert "PRS-C001" in _codes(_obj("seal", claims={claim: True}))
    supported = _obj("seal", claims={claim: True, f"{claim}_evidence_ref": "receipt://x"})
    assert "PRS-C001" not in _codes(supported)


@pytest.mark.unit
def test_glyph_is_not_telemetry():
    """A glyph cannot claim to measure anything, even with an evidence reference."""
    glyph = _obj("glyph", references=[], claims={"measures": True, "measures_evidence_ref": "x"})
    assert "PRS-C002" in _codes(glyph)


@pytest.mark.unit
@pytest.mark.parametrize("key", ["grants", "permissions", "overrides"])
def test_presentation_cannot_carry_authority(key):
    """No presentation object may grant or override permissions."""
    assert "PRS-A002" in _codes(_obj("persona", role_kind="software", **{key: ["admin"]}))


@pytest.mark.unit
def test_symbolic_terms_must_map_or_be_narrative():
    """'Sealed' or 'resonance' must name a machine state with evidence, or be labeled narrative-only."""
    bare = _obj("seal", label="Thread sealed in resonance")
    assert "PRS-T001" in _codes(bare)
    mapped = _obj(
        "seal",
        label="Thread sealed in resonance",
        term_mappings={
            "sealed": {"machine_state": "package_integrity_verified", "evidence_ref": "receipt://validation"},
            "resonance": {"narrative_only": True},
        },
    )
    assert validate_presentation_object(mapped, KNOWN, COMMANDS) == []


@pytest.mark.unit
def test_ritual_alias_must_name_real_command():
    """A ritual alias links to a real catalog command."""
    assert "PRS-A001" in _codes(_obj("ritual_alias", command_id="SUMMONRESONANCE"))
    assert "PRS-A001" in _codes(_obj("ritual_alias"))


@pytest.mark.unit
def test_unknown_type_and_version_rejected():
    """Object type and profile version are checked."""
    assert "PRS-D001" in _codes(_obj("hologram"))
    assert "PRS-D002" in _codes(_obj("glyph", references=[], profile_version="0.0"))


@pytest.mark.unit
def test_missing_fields_reported():
    """Required fields are named."""
    obj = _obj("glyph", references=[])
    del obj["disclosure"]
    assert "PRS-F001" in _codes(obj)


@pytest.mark.unit
def test_presentation_layer_can_be_disabled_without_data_loss():
    """Stripping presentation keeps every canonical and interpretive field."""
    records = [
        {"object_id": RECORD_ID, "kind": "canonical", "body": {"name": "x"}, "presentation": EXAMPLES[0]},
        {"object_id": NOTE_ID, "kind": "interpretive", "body": {"note": "y"}},
    ]
    original = copy.deepcopy(records)
    stripped = strip_presentation(records)
    assert [{k: v for k, v in r.items() if k != "presentation"} for r in original] == stripped
    assert records == original
