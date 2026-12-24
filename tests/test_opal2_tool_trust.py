"""Tests for signed OPAL2 packages: publisher identity, revocation, supply chain and the activation gate."""

import base64
import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from modules.opal2.tool_package import (
    PACKAGE_MANIFEST_PATH,
    SIGNATURE_PATH,
    ToolPackageError,
    build_opaltool_package,
    export_builtin_tool,
    verify_opaltool_package,
)
from modules.opal2.tool_supply_chain import LOCK_PATH, SBOM_PATH, SupplyChainPolicyError, locked_dependencies
from modules.opal2.tool_trust import (
    PackageSigner,
    TrustStore,
    TrustStoreError,
    evaluate_activation,
    key_id_for,
    public_key_text,
    verify_package_trust,
)
from modules.opal2.tools.regex_workshop import REGEX_WORKSHOP_FIXTURES, RegexWorkshopTool

PUBLISHER = "opal2.workshop"
SOURCE = Path("modules/opal2/tools/regex_workshop.py")
DEPENDENCY = {"name": "Example_Lib", "version": "1.2.3", "sha256": "a" * 64}


def _build(path, signer=None, dependencies=None):
    return build_opaltool_package(
        RegexWorkshopTool(),
        path,
        entrypoint="modules.opal2.tools.regex_workshop:RegexWorkshopTool",
        implementation_files={"src/regex_workshop.py": SOURCE.read_bytes()},
        fixture_files=REGEX_WORKSHOP_FIXTURES,
        dependencies=dependencies,
        signer=signer,
    )


def _store(*keys, revocations=()):
    publishers = {}
    for publisher_id, key in keys:
        entry = publishers.setdefault(publisher_id, {"keys": {}})
        entry["keys"][key_id_for(key.public_key())] = public_key_text(key.public_key())
    return TrustStore.from_mapping(
        {"trust_store_version": 1, "publishers": publishers, "revocations": list(revocations)}
    )


def _members(path):
    with ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _rewrite(path, members):
    path.unlink()
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)


def _envelope(members):
    return json.loads(members[SIGNATURE_PATH])


@pytest.fixture
def key():
    """Return a fresh publisher key."""
    return Ed25519PrivateKey.generate()


@pytest.fixture
def signed(tmp_path, key):
    """Return the path of a signed package with one locked dependency."""
    path = tmp_path / "signed.opaltool"
    _build(path, PackageSigner(PUBLISHER, key), [DEPENDENCY])
    return path


@pytest.mark.unit
@pytest.mark.opal2
def test_signed_package_carries_publisher_lock_sbom_and_signature(signed, key):
    """A signed build is spec 0.2 with a publisher block and supply-chain members."""
    receipt = verify_opaltool_package(signed)
    manifest = receipt.package_manifest
    members = _members(signed)
    assert manifest["spec_version"] == "0.2"
    assert manifest["activation"] == "inspect-only"
    assert manifest["publisher"] == {
        "publisher_id": PUBLISHER,
        "key_id": key_id_for(key.public_key()),
        "algorithm": "ed25519",
    }
    assert {LOCK_PATH, SBOM_PATH} <= set(manifest["integrity"]["files"])
    assert SIGNATURE_PATH in members and SIGNATURE_PATH not in manifest["integrity"]["files"]
    lock = json.loads(members[LOCK_PATH])
    assert lock["dependencies"] == [{"name": "example-lib", "version": "1.2.3", "sha256": "a" * 64}]
    sbom = json.loads(members[SBOM_PATH])
    assert sbom["components"][0]["purl"] == "pkg:pypi/example-lib@1.2.3"


@pytest.mark.unit
@pytest.mark.opal2
def test_signed_build_is_reproducible(tmp_path, key):
    """Ed25519 signatures are deterministic, so the same key gives the same archive."""
    first = _build(tmp_path / "a.opaltool", PackageSigner(PUBLISHER, key))
    second = _build(tmp_path / "b.opaltool", PackageSigner(PUBLISHER, key))
    assert first.archive_sha256 == second.archive_sha256


@pytest.mark.unit
@pytest.mark.opal2
def test_trusted_key_verifies(signed, key):
    """A package signed by a trusted, unrevoked key is trusted, with provenance."""
    store = _store((PUBLISHER, key))
    report = verify_package_trust(signed, store)
    assert report.trusted, report.detail
    assert report.code is None
    assert report.trust_store_sha256 == store.sha256
    assert report.key_id == key_id_for(key.public_key())
    assert report.archive_sha256 == verify_opaltool_package(signed).archive_sha256


@pytest.mark.unit
@pytest.mark.opal2
def test_unsigned_package_is_not_trusted(tmp_path, key):
    """A 0.1 package fails with OPT-T001."""
    path = tmp_path / "plain.opaltool"
    export_builtin_tool("opal2.regex.workshop", path)
    assert verify_package_trust(path, _store((PUBLISHER, key))).code == "OPT-T001"


@pytest.mark.unit
@pytest.mark.opal2
def test_unknown_publisher_and_untrusted_key(signed, key):
    """An absent publisher is OPT-T004; a key the publisher does not hold is OPT-T005."""
    other = Ed25519PrivateKey.generate()
    assert verify_package_trust(signed, _store(("someone.else", key))).code == "OPT-T004"
    assert verify_package_trust(signed, _store((PUBLISHER, other))).code == "OPT-T005"


@pytest.mark.unit
@pytest.mark.opal2
def test_revoked_key_is_refused_with_its_provenance(signed, key):
    """A revoked key fails with OPT-T006 and the report names the revocation record."""
    record = {
        "key_id": key_id_for(key.public_key()),
        "publisher_id": PUBLISHER,
        "revoked_at": "2026-12-24T00:00:00Z",
        "reason": "key exposed",
        "recorded_by": "opal2-registry",
    }
    report = verify_package_trust(signed, _store((PUBLISHER, key), revocations=[record]))
    assert report.code == "OPT-T006"
    assert report.revocation == record
    assert "key exposed" in report.detail


@pytest.mark.unit
@pytest.mark.opal2
def test_tampered_signature_fails(signed, key):
    """Changing the signature bytes fails verification with OPT-T008."""
    members = _members(signed)
    envelope = _envelope(members)
    raw = bytearray(base64.b64decode(envelope["signature"]))
    raw[0] ^= 1
    envelope["signature"] = base64.b64encode(bytes(raw)).decode()
    members[SIGNATURE_PATH] = json.dumps(envelope).encode()
    _rewrite(signed, members)
    assert verify_package_trust(signed, _store((PUBLISHER, key))).code == "OPT-T008"


@pytest.mark.unit
@pytest.mark.opal2
def test_envelope_for_another_manifest_fails(signed, key):
    """An envelope whose manifest digest differs is OPT-T007."""
    members = _members(signed)
    envelope = _envelope(members)
    envelope["manifest_sha256"] = "0" * 64
    members[SIGNATURE_PATH] = json.dumps(envelope).encode()
    _rewrite(signed, members)
    assert verify_package_trust(signed, _store((PUBLISHER, key))).code == "OPT-T007"


@pytest.mark.unit
@pytest.mark.opal2
def test_envelope_publisher_must_match_manifest(signed, key):
    """An envelope naming another publisher than the manifest is OPT-T003."""
    members = _members(signed)
    envelope = _envelope(members)
    envelope["publisher_id"] = "someone.else"
    members[SIGNATURE_PATH] = json.dumps(envelope).encode()
    _rewrite(signed, members)
    assert verify_package_trust(signed, _store((PUBLISHER, key))).code == "OPT-T003"


@pytest.mark.unit
@pytest.mark.opal2
@pytest.mark.parametrize("payload", [b"not json", b"{}", b'{"envelope_version": 2}'])
def test_malformed_envelope_fails(signed, key, payload):
    """A missing-field or unreadable envelope is OPT-T002."""
    members = _members(signed)
    members[SIGNATURE_PATH] = payload
    _rewrite(signed, members)
    assert verify_package_trust(signed, _store((PUBLISHER, key))).code == "OPT-T002"


@pytest.mark.unit
@pytest.mark.opal2
def test_resigning_a_modified_package_needs_a_trusted_key(signed, key):
    """An attacker who edits the manifest and re-signs with their own key is OPT-T005."""
    attacker = PackageSigner(PUBLISHER, Ed25519PrivateKey.generate())
    members = _members(signed)
    manifest = json.loads(members[PACKAGE_MANIFEST_PATH])
    manifest["publisher"] = attacker.publisher_block()
    manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    members[PACKAGE_MANIFEST_PATH] = manifest_bytes
    members[SIGNATURE_PATH] = json.dumps(attacker.envelope(manifest_bytes)).encode()
    _rewrite(signed, members)
    assert verify_package_trust(signed, _store((PUBLISHER, key))).code == "OPT-T005"


@pytest.mark.unit
@pytest.mark.opal2
def test_structural_failures_report_t000(signed, key):
    """A signed package without its signature member fails structure (OPT-T000)."""
    members = _members(signed)
    del members[SIGNATURE_PATH]
    _rewrite(signed, members)
    report = verify_package_trust(signed, _store((PUBLISHER, key)))
    assert report.code == "OPT-T000"
    with pytest.raises(ToolPackageError):
        verify_opaltool_package(signed)


@pytest.mark.unit
@pytest.mark.opal2
def test_activation_stays_fail_closed_without_clean_room_evidence(signed, key):
    """Trust and supply chain can pass, but without a clean-room report activation stays off."""
    decision = evaluate_activation(signed, _store((PUBLISHER, key))).to_dict()
    assert decision["allowed"] is False
    gates = decision["gates"]
    assert gates["structure"]["passed"] and gates["signature"]["passed"] and gates["supply_chain"]["passed"]
    assert gates["clean_room_conformance"]["reason"] == "OPA-G005 no clean-room conformance report"


@pytest.mark.unit
@pytest.mark.opal2
@pytest.mark.parametrize(
    ("report", "reason"),
    [
        ({"passed": True, "archive_sha256": "0" * 64}, "OPA-G005 clean-room report is for a different archive"),
        ({"passed": False}, "OPA-G005 clean-room conformance did not pass"),
    ],
)
def test_clean_room_report_must_match_the_archive_and_pass(signed, key, report, reason):
    """A report for another archive, or a failing one, does not open the gate."""
    archive = verify_opaltool_package(signed).archive_sha256
    report = {"archive_sha256": archive, **report}
    gates = evaluate_activation(signed, _store((PUBLISHER, key)), clean_room=report).to_dict()["gates"]
    assert gates["clean_room_conformance"]["reason"] == reason


@pytest.mark.unit
@pytest.mark.opal2
def test_activation_reports_failed_trust_gates(tmp_path, key):
    """An unsigned package fails the signature and supply-chain gates."""
    path = tmp_path / "plain.opaltool"
    export_builtin_tool("opal2.regex.workshop", path)
    gates = evaluate_activation(path, _store((PUBLISHER, key))).to_dict()["gates"]
    assert gates["structure"]["passed"]
    assert gates["signature"]["reason"].startswith("OPA-G002 OPT-T001")
    assert gates["supply_chain"]["reason"].startswith("OPA-G003")


@pytest.mark.unit
@pytest.mark.opal2
def test_dependencies_need_a_signed_package(tmp_path):
    """An unsigned package cannot carry a dependency lock."""
    with pytest.raises(ToolPackageError, match="signed"):
        _build(tmp_path / "x.opaltool", dependencies=[DEPENDENCY])


@pytest.mark.unit
@pytest.mark.opal2
@pytest.mark.parametrize(
    "entry",
    [
        {"name": "lib", "version": ">=1.0", "sha256": "a" * 64},
        {"name": "lib", "version": "1.*", "sha256": "a" * 64},
        {"name": "lib", "version": "1.0", "sha256": "A" * 64},
        {"name": "lib", "version": "1.0"},
        {"name": "bad name", "version": "1.0", "sha256": "a" * 64},
    ],
)
def test_lock_policy_rejects_unpinned_or_malformed_entries(entry):
    """Ranges, wildcards, missing or uppercase digests and bad names are refused."""
    with pytest.raises(SupplyChainPolicyError):
        locked_dependencies([entry])


@pytest.mark.unit
@pytest.mark.opal2
def test_lock_policy_rejects_duplicates_after_normalization():
    """Two spellings of one distribution count as a duplicate."""
    with pytest.raises(SupplyChainPolicyError, match="twice"):
        locked_dependencies([DEPENDENCY, {**DEPENDENCY, "name": "example.lib"}])


@pytest.mark.unit
@pytest.mark.opal2
@pytest.mark.parametrize(
    "change",
    [
        lambda c: c["hashes"][0].update(content="b" * 64),
        lambda c: c.update(name="other-lib"),
        lambda c: c.update(version="9.9.9"),
        lambda c: c.pop("type"),
    ],
    ids=["hash", "name", "version", "missing-type"],
)
def test_sbom_that_disagrees_with_the_lock_fails_structure(tmp_path, key, change):
    """An SBOM component that differs from its lock entry in any field is rejected, even when re-signed."""
    path = tmp_path / "s.opaltool"
    signer = PackageSigner(PUBLISHER, key)
    _build(path, signer, [DEPENDENCY])
    members = _members(path)
    sbom = json.loads(members[SBOM_PATH])
    change(sbom["components"][0])
    sbom_bytes = json.dumps(sbom, sort_keys=True, separators=(",", ":")).encode()
    members[SBOM_PATH] = sbom_bytes
    manifest = json.loads(members[PACKAGE_MANIFEST_PATH])
    manifest["integrity"]["files"][SBOM_PATH] = {
        "sha256": hashlib.sha256(sbom_bytes).hexdigest(),
        "size": len(sbom_bytes),
    }
    manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    members[PACKAGE_MANIFEST_PATH] = manifest_bytes
    members[SIGNATURE_PATH] = json.dumps(signer.envelope(manifest_bytes)).encode()
    _rewrite(path, members)
    with pytest.raises(ToolPackageError, match="SBOM components do not match"):
        verify_opaltool_package(path)


@pytest.mark.unit
@pytest.mark.opal2
@pytest.mark.parametrize("spec_version", [["0.2"], {"v": "0.2"}, 2])
def test_non_string_spec_version_is_a_structural_failure(signed, key, spec_version):
    """A list, object or number spec_version gives OPT-T000, not an uncaught error."""
    members = _members(signed)
    manifest = json.loads(members[PACKAGE_MANIFEST_PATH])
    manifest["spec_version"] = spec_version
    members[PACKAGE_MANIFEST_PATH] = json.dumps(manifest).encode()
    _rewrite(signed, members)
    assert verify_package_trust(signed, _store((PUBLISHER, key))).code == "OPT-T000"
    assert evaluate_activation(signed, _store((PUBLISHER, key))).allowed is False


@pytest.mark.unit
@pytest.mark.opal2
@pytest.mark.parametrize(
    "document",
    [
        {},
        {"trust_store_version": 2, "publishers": {}, "revocations": []},
        {"trust_store_version": 1, "publishers": {"Bad Id": {"keys": {}}}, "revocations": []},
        {"trust_store_version": 1, "publishers": {"p": {"keys": {"ed25519:" + "0" * 64: "AAAA"}}}, "revocations": []},
        {"trust_store_version": 1, "publishers": {}, "revocations": [{"key_id": "x"}]},
    ],
)
def test_malformed_trust_store_is_refused(document):
    """Malformed documents, bad publisher ids, unreadable keys and bad revocations raise TrustStoreError."""
    with pytest.raises(TrustStoreError):
        TrustStore.from_mapping(document)


@pytest.mark.unit
@pytest.mark.opal2
def test_trust_store_key_id_must_match_key(key):
    """A key filed under another key's id is refused."""
    other = Ed25519PrivateKey.generate()
    document = {
        "trust_store_version": 1,
        "publishers": {PUBLISHER: {"keys": {key_id_for(other.public_key()): public_key_text(key.public_key())}}},
        "revocations": [],
    }
    with pytest.raises(TrustStoreError, match="does not match"):
        TrustStore.from_mapping(document)
