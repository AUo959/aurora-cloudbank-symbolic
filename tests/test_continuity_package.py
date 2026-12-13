"""Tests for the continuity package manifest validator and CLI (issue #1374, phase 1)."""

import copy
import hashlib
import json
from pathlib import Path

import jsonschema
import pytest

from src.collab.continuity.package_cli import main as cli_main
from src.collab.capsule_schema import MultiRepoCapsule
from src.collab.continuity.ids import new_object_id
from src.collab.continuity.package import (
    artifact_from_capsule,
    artifact_from_snapshot,
    canonical_digest,
    validate_manifest,
    validation_receipt,
)
from tools.snapshot.snapshot import SnapshotSealer

SCHEMA = Path(__file__).resolve().parents[1] / "schemas/continuity/continuity_package_manifest.v0.1.schema.json"
NOW = "2026-12-13T12:00:00+00:00"
STATE_BYTES = b'{"station": "Orion"}\n'


def _manifest():
    """Return a valid manifest with one included file and one unavailable reference."""
    return {
        "manifest_version": "aurora.continuity_package/0.1",
        "export_id": new_object_id(),
        "object_id": new_object_id(),
        "namespace": "aurora-project",
        "created_by": "olivia.nguyen",
        "created_at": NOW,
        "policy_version": {"document": "AURORA_CONTINUITY_PACKAGE_POLICY_v1", "revision": "0763707"},
        "classification": {"canon_status": "proposed_design", "layer": "L3"},
        "canonical_snapshot_refs": ["state"],
        "artifacts": [
            {
                "artifact_id": "state",
                "role": "canonical_snapshot",
                "path": "state.json",
                "inclusion_state": "included",
                "sha256": hashlib.sha256(STATE_BYTES).hexdigest(),
                "provenance": {"source": "tools/snapshot", "captured_at": NOW},
            },
            {
                "artifact_id": "chat-export",
                "role": "interpretive_record",
                "inclusion_state": "unavailable",
                "unavailable_reason": "source conversation export was never retained",
                "depends_on": ["state"],
                "provenance": {"source": "ChatGPT project space", "captured_at": NOW},
            },
        ],
        "restore_order": ["state"],
        "policy_dimensions": {
            "integrity_status": {"status": "unverified"},
            "signature_status": {"status": "unsigned"},
            "authorization_status": {"status": "absent"},
        },
    }


def _codes(manifest, root=None):
    """Return the set of finding codes."""
    return {f.code for f in validate_manifest(manifest, root).findings}


@pytest.mark.unit
def test_valid_manifest_passes_schema_and_validator(tmp_path):
    """Accept a well-formed manifest and verify its included file checksum."""
    manifest = _manifest()
    jsonschema.validate(manifest, json.loads(SCHEMA.read_text(encoding="utf-8")))
    (tmp_path / "state.json").write_bytes(STATE_BYTES)
    report = validate_manifest(manifest, tmp_path)
    assert report.passed, [f.to_dict() for f in report.findings]
    assert report.checksums_verified == 1


@pytest.mark.unit
@pytest.mark.parametrize(
    "mutate, code",
    [
        (lambda m: m.pop("object_id"), "PKG-S001"),
        (lambda m: m.update(manifest_version="aurora.continuity_package/9"), "PKG-S002"),
        (lambda m: m.update(export_id="EXPORT-1"), "PKG-I001"),
        (lambda m: m.update(created_at="2026-12-13T12:00:00"), "PKG-S003"),
        (lambda m: m["artifacts"].append(copy.deepcopy(m["artifacts"][0])), "PKG-I002"),
        (lambda m: m["artifacts"][0].pop("sha256"), "PKG-C002"),
        (lambda m: m["artifacts"][1].pop("unavailable_reason"), "PKG-C003"),
        (lambda m: m["artifacts"][0].update(inclusion_state="stashed"), "PKG-S005"),
        (lambda m: m["artifacts"][1].pop("provenance"), "PKG-V001"),
        (lambda m: m["canonical_snapshot_refs"].append("ghost"), "PKG-R001"),
        (lambda m: m["artifacts"][1]["depends_on"].append("ghost"), "PKG-R002"),
        (lambda m: m.update(restore_order=[]), "PKG-R003"),
        (lambda m: m.update(classification={"canon_status": "canon"}), "PKG-P004"),
        (lambda m: m["artifacts"][0].update(executable=True, activation="enabled"), "PKG-P005"),
    ],
)
def test_validator_detects_each_defect(mutate, code):
    """Report schema, identifier, duplicate, checksum, provenance, reference and policy defects."""
    manifest = _manifest()
    mutate(manifest)
    assert code in _codes(manifest)


@pytest.mark.unit
def test_restore_order_respects_dependencies():
    """Refuse restoring an artifact before an included dependency."""
    manifest = _manifest()
    extra = copy.deepcopy(manifest["artifacts"][0])
    extra.update(artifact_id="overlay", path="overlay.json", depends_on=["state"])
    manifest["artifacts"].append(extra)
    manifest["restore_order"] = ["overlay", "state"]
    assert "PKG-R005" in _codes(manifest)


@pytest.mark.unit
def test_status_claims_need_their_own_evidence():
    """Refuse verified integrity without a digest check and a digest presented as a signature."""
    manifest = _manifest()
    manifest["policy_dimensions"]["integrity_status"] = {"status": "verified"}
    manifest["policy_dimensions"]["signature_status"] = {
        "status": "verified",
        "evidence": {"key_id": "k1", "algorithm": "sha256", "verified_at": NOW, "revocation_checked_at": NOW},
    }
    codes = _codes(manifest)
    assert "PKG-P003" in codes
    assert "PKG-P007" in codes


@pytest.mark.unit
def test_plaintext_secrets_are_rejected():
    """Refuse a manifest carrying a secret value rather than a reference."""
    manifest = _manifest()
    manifest["artifacts"][0]["provenance"]["api_key"] = "sk-not-a-real-key"
    assert "PKG-P008" in _codes(manifest)


@pytest.mark.unit
def test_file_checks_catch_tampering_and_escape(tmp_path):
    """Detect changed bytes, missing files, and paths outside the package root."""
    manifest = _manifest()
    (tmp_path / "state.json").write_bytes(b"tampered")
    assert "PKG-C006" in _codes(manifest, tmp_path)
    (tmp_path / "state.json").unlink()
    assert "PKG-C005" in _codes(manifest, tmp_path)
    manifest["artifacts"][0]["path"] = "../outside.json"
    assert "PKG-C004" in _codes(manifest, tmp_path)


@pytest.mark.unit
def test_receipt_is_stable_and_records_no_mutation():
    """Bind the receipt to the canonical manifest digest and record zero mutations."""
    manifest = _manifest()
    receipt = validation_receipt(manifest, validate_manifest(manifest))
    assert receipt["manifest_sha256"] == canonical_digest(manifest)
    assert receipt["mutations_performed"] == 0
    assert receipt["result"] == "pass"


@pytest.mark.unit
def test_existing_formats_map_into_artifacts():
    """Describe current capsules and sealed snapshots as manifest artifacts."""
    capsule = MultiRepoCapsule(capsule_id="capsule_legacy_001").to_dict()
    snapshot = SnapshotSealer().seal_snapshot(
        {"module": "orion", "anchor_seed": "EOS_SEED_ORION", "version": "0.1", "team": "t", "dlp_tags": []},
        {"station": "Orion"},
    )
    manifest = _manifest()
    manifest["artifacts"] = [
        artifact_from_capsule(capsule, "capsule.json", NOW),
        artifact_from_snapshot(snapshot, "snapshot.json", NOW),
    ]
    manifest["canonical_snapshot_refs"] = []
    manifest["restore_order"] = [a["artifact_id"] for a in manifest["artifacts"]]
    report = validate_manifest(manifest)
    assert report.passed, [f.to_dict() for f in report.findings]
    assert snapshot["metadata"]["sealed_at"].endswith("Z")


@pytest.mark.unit
def test_cli_is_read_only_and_reports(tmp_path, capsys):
    """Exit 0 on a valid package, 1 on an invalid one, and leave package files untouched."""
    (tmp_path / "state.json").write_bytes(STATE_BYTES)
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(_manifest()), encoding="utf-8")
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    receipt_path = tmp_path.parent / f"{tmp_path.name}-receipt.json"
    assert cli_main([str(path), "--root", str(tmp_path), "--receipt", str(receipt_path)]) == 0
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before
    assert json.loads(receipt_path.read_text(encoding="utf-8"))["checksums_verified"] == 1
    bad = _manifest()
    bad.pop("artifacts")
    path.write_text(json.dumps(bad), encoding="utf-8")
    assert cli_main([str(path)]) == 1
    assert str(tmp_path) not in capsys.readouterr().out
