"""Publisher identity, Ed25519 signatures, revocation and the activation gate for OPAL2 packages.

A signed (spec 0.2) ``.opaltool`` package names its publisher in ``opaltool.json``
and carries ``signature.json``: an Ed25519 signature over a domain-separated copy
of the exact ``opaltool.json`` bytes. Those bytes hold the SHA-256 of every other
payload member, so one signature covers the whole package.

Trust is never taken from the package. A host passes a :class:`TrustStore` that
says which keys each publisher may sign with and which keys are revoked. A
revoked key is refused for every package, because a package carries no trusted
signing time. The trust report records the digest of the trust store it was
checked against, so the revocation state behind a verdict can be traced.

:func:`evaluate_activation` keeps activation fail-closed: a package may be
activated only when every gate passes, and activation then means running it
through ``modules.opal2.tool_isolation.run_isolated``, never in the host.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from .tool_package import (
    PACKAGE_MANIFEST_PATH,
    SIGNATURE_PATH,
    SIGNED_SPEC_VERSION,
    ToolPackageError,
    read_verified_members,
)

SIGNATURE_ALGORITHM = "ed25519"
ENVELOPE_VERSION = 1
SIGNATURE_DOMAIN = b"opal2.opaltool.signature.v1\n"
TRUST_STORE_VERSION = 1

_KEY_ID_RE = re.compile(r"^ed25519:[0-9a-f]{64}$")
_PUBLISHER_ID_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{0,127}$")
_ENVELOPE_FIELDS = frozenset(
    {"envelope_version", "algorithm", "publisher_id", "key_id", "manifest_sha256", "signature"}
)

TRUST_CODES = {
    "OPT-T000": "package failed structural verification",
    "OPT-T001": "package is unsigned (spec 0.1)",
    "OPT-T002": "signature envelope is malformed",
    "OPT-T003": "signature envelope does not match the manifest publisher",
    "OPT-T004": "publisher is not in the trust store",
    "OPT-T005": "key is not trusted for this publisher",
    "OPT-T006": "key is revoked",
    "OPT-T007": "signature envelope covers a different manifest",
    "OPT-T008": "signature does not verify",
}


class TrustStoreError(ValueError):
    """Raised when a trust store document is malformed."""


def key_id_for(public_key: Ed25519PublicKey) -> str:
    """Return the key id: ``ed25519:`` plus the SHA-256 of the raw public key."""
    raw = public_key.public_bytes(Encoding.Raw, PublicFormat.Raw)
    return f"{SIGNATURE_ALGORITHM}:{hashlib.sha256(raw).hexdigest()}"


def public_key_text(public_key: Ed25519PublicKey) -> str:
    """Return the base64 text form of a raw public key, as a trust store holds it."""
    return base64.b64encode(public_key.public_bytes(Encoding.Raw, PublicFormat.Raw)).decode("ascii")


def signature_message(manifest_bytes: bytes) -> bytes:
    """Return the domain-separated bytes that a package signature covers."""
    return SIGNATURE_DOMAIN + manifest_bytes


@dataclass(frozen=True)
class PackageSigner:
    """A publisher identity and the private key it signs packages with."""

    publisher_id: str
    identity: Ed25519PrivateKey

    def __post_init__(self) -> None:
        """Refuse a publisher id outside the allowed form."""
        if not isinstance(self.publisher_id, str) or not _PUBLISHER_ID_RE.match(self.publisher_id):
            raise ValueError("publisher_id must be lowercase letters, digits, dots and dashes")

    @property
    def key_id(self) -> str:
        """Return the id of the signing key."""
        return key_id_for(self.identity.public_key())

    def publisher_block(self) -> dict[str, str]:
        """Return the publisher identity written into ``opaltool.json``."""
        return {"publisher_id": self.publisher_id, "key_id": self.key_id, "algorithm": SIGNATURE_ALGORITHM}

    def envelope(self, manifest_bytes: bytes) -> dict[str, Any]:
        """Return the signature envelope for the exact manifest bytes."""
        signature = self.identity.sign(signature_message(manifest_bytes))
        return {
            "envelope_version": ENVELOPE_VERSION,
            "algorithm": SIGNATURE_ALGORITHM,
            "publisher_id": self.publisher_id,
            "key_id": self.key_id,
            "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "signature": base64.b64encode(signature).decode("ascii"),
        }


@dataclass(frozen=True)
class Revocation:
    """A revoked key and where the revocation came from."""

    key_id: str
    publisher_id: str
    revoked_at: str
    reason: str
    recorded_by: str

    def to_dict(self) -> dict[str, str]:
        """Return the revocation record as JSON-compatible data."""
        return {
            "key_id": self.key_id,
            "publisher_id": self.publisher_id,
            "revoked_at": self.revoked_at,
            "reason": self.reason,
            "recorded_by": self.recorded_by,
        }


@dataclass(frozen=True)
class TrustStore:
    """Trusted publisher keys and key revocations, with the digest of the source document."""

    publishers: Mapping[str, Mapping[str, Ed25519PublicKey]]
    revocations: Mapping[str, Revocation]
    sha256: str

    @classmethod
    def from_mapping(cls, document: Any) -> "TrustStore":
        """Validate a trust store document and load its keys."""
        if not isinstance(document, Mapping) or set(document) != {"trust_store_version", "publishers", "revocations"}:
            raise TrustStoreError("trust store must have trust_store_version, publishers and revocations")
        if document["trust_store_version"] != TRUST_STORE_VERSION:
            raise TrustStoreError(f"unsupported trust store version: {document['trust_store_version']!r}")
        canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return cls(
            publishers=_load_publishers(document["publishers"]),
            revocations=_load_revocations(document["revocations"]),
            sha256=hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        )


@dataclass(frozen=True)
class TrustReport:
    """The outcome of checking one package's signature against a trust store."""

    trusted: bool
    code: str | None
    detail: str
    trust_store_sha256: str
    archive_sha256: str | None = None
    manifest_sha256: str | None = None
    publisher_id: str | None = None
    key_id: str | None = None
    revocation: Mapping[str, str] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return the report as JSON-compatible data."""
        return {
            "trusted": self.trusted,
            "code": self.code,
            "detail": self.detail,
            "trust_store_sha256": self.trust_store_sha256,
            "archive_sha256": self.archive_sha256,
            "manifest_sha256": self.manifest_sha256,
            "publisher_id": self.publisher_id,
            "key_id": self.key_id,
            "revocation": dict(self.revocation) if self.revocation else None,
        }


@dataclass(frozen=True)
class ActivationDecision:
    """Whether a package may be activated, with the state of every gate."""

    allowed: bool
    gates: Mapping[str, Mapping[str, Any]]
    trust: TrustReport = field(repr=False)

    def to_dict(self) -> dict[str, Any]:
        """Return the decision as JSON-compatible data."""
        return {"allowed": self.allowed, "gates": {name: dict(gate) for name, gate in self.gates.items()}}


def verify_package_trust(path: str | Path, trust_store: TrustStore) -> TrustReport:
    """Check a package's publisher signature against the host's trust store."""
    base = {"trust_store_sha256": trust_store.sha256}
    try:
        verified, members = read_verified_members(path)
    except ToolPackageError as exc:
        return TrustReport(False, "OPT-T000", str(exc), **base)
    base["archive_sha256"] = verified.archive_sha256
    manifest_bytes = members[PACKAGE_MANIFEST_PATH]
    base["manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
    if verified.package_manifest.get("spec_version") != SIGNED_SPEC_VERSION:
        return TrustReport(False, "OPT-T001", TRUST_CODES["OPT-T001"], **base)
    envelope, failure = _parse_envelope(members.get(SIGNATURE_PATH), verified.package_manifest["publisher"])
    if failure:
        return TrustReport(False, failure[0], failure[1], **base)
    base.update(publisher_id=envelope["publisher_id"], key_id=envelope["key_id"])
    return _check_signature(envelope, manifest_bytes, trust_store, base)


def evaluate_activation(
    path: str | Path, trust_store: TrustStore, clean_room: Mapping[str, Any] | None = None
) -> ActivationDecision:
    """Return the fail-closed activation decision for a package.

    ``clean_room`` is a report from ``tool_isolation.clean_room_conformance`` for
    this exact archive; without a passing one the clean-room gate fails.
    """
    from .tool_isolation import isolation_support

    trust = verify_package_trust(path, trust_store)
    structural = trust.code != "OPT-T000"
    gates: dict[str, dict[str, Any]] = {
        "structure": _gate(structural, None if structural else f"OPA-G001 {trust.detail}"),
        "signature": _gate(trust.trusted, None if trust.trusted else f"OPA-G002 {trust.code} {trust.detail}"),
        "supply_chain": _gate(
            trust.code not in {"OPT-T000", "OPT-T001"},
            None if trust.code not in {"OPT-T000", "OPT-T001"} else "OPA-G003 no checked dependency lock and SBOM",
        ),
    }
    isolated, why = isolation_support()
    gates["isolation"] = _gate(isolated, None if isolated else f"OPA-G004 {why}")
    gates["clean_room_conformance"] = _clean_room_gate(clean_room, trust.archive_sha256)
    return ActivationDecision(all(gate["passed"] for gate in gates.values()), gates, trust)


def _clean_room_gate(report: Mapping[str, Any] | None, archive_sha256: str | None) -> dict[str, Any]:
    if not isinstance(report, Mapping):
        return _gate(False, "OPA-G005 no clean-room conformance report")
    if archive_sha256 is None or report.get("archive_sha256") != archive_sha256:
        return _gate(False, "OPA-G005 clean-room report is for a different archive")
    if report.get("passed") is not True:
        return _gate(False, "OPA-G005 clean-room conformance did not pass")
    return _gate(True, None)


def _gate(passed: bool, reason: str | None) -> dict[str, Any]:
    return {"passed": passed, "reason": reason}


def _parse_envelope(raw: bytes | None, publisher: Mapping[str, Any]) -> tuple[dict[str, Any], tuple[str, str] | None]:
    envelope = _load_envelope(raw)
    problem = _envelope_problem(envelope)
    if problem:
        return {}, ("OPT-T002", problem)
    if (envelope["publisher_id"], envelope["key_id"]) != (publisher["publisher_id"], publisher["key_id"]):
        return {}, ("OPT-T003", TRUST_CODES["OPT-T003"])
    return envelope, None


def _load_envelope(raw: bytes | None) -> Any:
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def _envelope_problem(envelope: Any) -> str | None:
    if not isinstance(envelope, dict) or set(envelope) != _ENVELOPE_FIELDS:
        return "signature.json must have exactly the envelope fields"
    if envelope["envelope_version"] != ENVELOPE_VERSION or envelope["algorithm"] != SIGNATURE_ALGORITHM:
        return "unsupported signature envelope version or algorithm"
    if not all(isinstance(envelope[name], str) for name in _ENVELOPE_FIELDS - {"envelope_version"}):
        return "signature envelope fields must be strings"
    return None


def _check_signature(
    envelope: Mapping[str, Any], manifest_bytes: bytes, trust_store: TrustStore, base: dict[str, Any]
) -> TrustReport:
    keys = trust_store.publishers.get(envelope["publisher_id"])
    if keys is None:
        return TrustReport(False, "OPT-T004", TRUST_CODES["OPT-T004"], **base)
    public_key = keys.get(envelope["key_id"])
    if public_key is None:
        return TrustReport(False, "OPT-T005", TRUST_CODES["OPT-T005"], **base)
    revocation = trust_store.revocations.get(envelope["key_id"])
    if revocation is not None:
        detail = f"{TRUST_CODES['OPT-T006']} at {revocation.revoked_at}: {revocation.reason}"
        return TrustReport(False, "OPT-T006", detail, revocation=revocation.to_dict(), **base)
    if envelope["manifest_sha256"] != base["manifest_sha256"]:
        return TrustReport(False, "OPT-T007", TRUST_CODES["OPT-T007"], **base)
    if not _signature_valid(public_key, envelope["signature"], manifest_bytes):
        return TrustReport(False, "OPT-T008", TRUST_CODES["OPT-T008"], **base)
    return TrustReport(True, None, "signature verified against a trusted, unrevoked key", **base)


def _signature_valid(public_key: Ed25519PublicKey, signature_text: str, manifest_bytes: bytes) -> bool:
    try:
        signature = base64.b64decode(signature_text, validate=True)
        public_key.verify(signature, signature_message(manifest_bytes))
    except (binascii.Error, ValueError, InvalidSignature):
        return False
    return True


def _load_publishers(publishers: Any) -> dict[str, dict[str, Ed25519PublicKey]]:
    if not isinstance(publishers, Mapping):
        raise TrustStoreError("trust store publishers must be an object")
    return {publisher_id: _load_publisher_keys(publisher_id, entry) for publisher_id, entry in publishers.items()}


def _load_publisher_keys(publisher_id: Any, entry: Any) -> dict[str, Ed25519PublicKey]:
    if not isinstance(publisher_id, str) or not _PUBLISHER_ID_RE.match(publisher_id):
        raise TrustStoreError(f"invalid publisher id in trust store: {publisher_id!r}")
    if not isinstance(entry, Mapping) or set(entry) != {"keys"} or not isinstance(entry["keys"], Mapping):
        raise TrustStoreError(f"publisher {publisher_id} must have exactly a keys object")
    return {key_id: _load_public_key(publisher_id, key_id, text) for key_id, text in entry["keys"].items()}


def _load_public_key(publisher_id: str, key_id: Any, text: Any) -> Ed25519PublicKey:
    try:
        public_key = Ed25519PublicKey.from_public_bytes(base64.b64decode(text, validate=True))
    except (TypeError, binascii.Error, ValueError) as exc:
        raise TrustStoreError(f"publisher {publisher_id} has an unreadable public key") from exc
    if key_id != key_id_for(public_key):
        raise TrustStoreError(f"publisher {publisher_id} key id does not match its public key")
    return public_key


def _load_revocations(revocations: Any) -> dict[str, Revocation]:
    if not isinstance(revocations, list):
        raise TrustStoreError("trust store revocations must be a list")
    loaded: dict[str, Revocation] = {}
    for index, record in enumerate(revocations):
        revocation = _load_revocation(record, index)
        loaded.setdefault(revocation.key_id, revocation)
    return loaded


def _load_revocation(record: Any, index: int) -> Revocation:
    fields = ("key_id", "publisher_id", "revoked_at", "reason", "recorded_by")
    if not isinstance(record, Mapping) or set(record) != set(fields):
        raise TrustStoreError(f"revocation {index} must have exactly {', '.join(fields)}")
    if not all(isinstance(record[name], str) and record[name] for name in fields):
        raise TrustStoreError(f"revocation {index} fields must be non-empty strings")
    if not _KEY_ID_RE.match(record["key_id"]):
        raise TrustStoreError(f"revocation {index} key_id must be an ed25519 key id")
    return Revocation(**{name: record[name] for name in fields})
