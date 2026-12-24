"""Dependency lock and SBOM members for signed (0.2) OPAL2 tool packages.

A 0.2 package carries two declared, digest-covered members:

* ``lock/dependencies.json``: every third-party dependency, pinned to one exact
  version and the SHA-256 of its distribution file;
* ``sbom/bom.cdx.json``: a deterministic CycloneDX 1.5 SBOM listing the tool and
  exactly the locked dependencies.

The policy here is static: it reads JSON and never resolves, downloads or
installs anything.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

LOCK_PATH = "lock/dependencies.json"
SBOM_PATH = "sbom/bom.cdx.json"
LOCK_VERSION = 1
SBOM_FORMAT = "CycloneDX"
SBOM_SPEC_VERSION = "1.5"
MAX_DEPENDENCIES = 64

_NAME_RE = re.compile(r"^[a-z0-9]+(?:[-_.][a-z0-9]+)*$")
_EXACT_VERSION_RE = re.compile(r"^[0-9][0-9A-Za-z.+!]*$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ENTRY_RULES = (
    ("name", _NAME_RE, "is not a valid distribution name"),
    ("version", _EXACT_VERSION_RE, "must be one exact version, not a range"),
    ("sha256", _SHA256_RE, "must be 64 lowercase hex characters"),
)


class SupplyChainPolicyError(ValueError):
    """Raised when a dependency lock or SBOM breaks the 0.2 package policy."""


@dataclass(frozen=True)
class LockedDependency:
    """One dependency pinned to an exact version and distribution digest."""

    name: str
    version: str
    sha256: str

    def to_dict(self) -> dict[str, str]:
        """Return the lock entry as JSON-compatible data."""
        return {"name": self.name, "version": self.version, "sha256": self.sha256}

    @property
    def purl(self) -> str:
        """Return the package URL used in the SBOM."""
        return f"pkg:pypi/{self.name}@{self.version}"


def normalize_name(name: str) -> str:
    """Return the PEP 503 normalized form of a distribution name."""
    return re.sub(r"[-_.]+", "-", name).lower()


def locked_dependencies(entries: Iterable[Mapping[str, Any]] | None) -> tuple[LockedDependency, ...]:
    """Validate builder input and return the sorted, pinned dependency set."""
    pinned = [_locked_entry(entry, f"dependencies[{index}]") for index, entry in enumerate(entries or ())]
    _check_unique_and_bounded(pinned)
    return tuple(sorted(pinned, key=lambda dep: dep.name))


def build_lock(dependencies: Iterable[LockedDependency]) -> dict[str, Any]:
    """Return the lock document for a package."""
    return {"lock_version": LOCK_VERSION, "dependencies": [dep.to_dict() for dep in dependencies]}


def build_sbom(tool_id: str, tool_version: str, dependencies: Iterable[LockedDependency]) -> dict[str, Any]:
    """Return a deterministic CycloneDX SBOM (no timestamp or serial number)."""
    return {
        "bomFormat": SBOM_FORMAT,
        "specVersion": SBOM_SPEC_VERSION,
        "version": 1,
        "metadata": {"component": {"type": "application", "name": tool_id, "version": tool_version}},
        "components": [_sbom_component(dep) for dep in dependencies],
    }


def validate_supply_chain(lock: Any, sbom: Any, *, tool_id: str, tool_version: str) -> tuple[LockedDependency, ...]:
    """Check a packaged lock and SBOM against the 0.2 policy and each other."""
    dependencies = _parse_lock(lock)
    _check_sbom_header(sbom, tool_id, tool_version)
    listed = _sbom_dependencies(sbom)
    if listed != {dep.purl: dep.sha256 for dep in dependencies}:
        raise SupplyChainPolicyError("SBOM components do not match the dependency lock")
    return dependencies


def _locked_entry(entry: Any, where: str) -> LockedDependency:
    if not isinstance(entry, Mapping) or set(entry) != {"name", "version", "sha256"}:
        raise SupplyChainPolicyError(f"{where} must have exactly name, version and sha256")
    for field_name, pattern, message in _ENTRY_RULES:
        value = entry[field_name]
        candidate = normalize_name(value) if field_name == "name" and isinstance(value, str) else value
        if not isinstance(candidate, str) or not pattern.match(candidate):
            raise SupplyChainPolicyError(f"{where}.{field_name} {message}")
    return LockedDependency(normalize_name(entry["name"]), entry["version"], entry["sha256"])


def _check_unique_and_bounded(dependencies: list[LockedDependency]) -> None:
    if len(dependencies) > MAX_DEPENDENCIES:
        raise SupplyChainPolicyError(f"dependency lock exceeds {MAX_DEPENDENCIES} entries")
    names = [dep.name for dep in dependencies]
    if len(names) != len(set(names)):
        raise SupplyChainPolicyError("dependency lock names a distribution twice")


def _parse_lock(lock: Any) -> tuple[LockedDependency, ...]:
    if not isinstance(lock, Mapping) or set(lock) != {"lock_version", "dependencies"}:
        raise SupplyChainPolicyError("dependency lock must have exactly lock_version and dependencies")
    if lock["lock_version"] != LOCK_VERSION or isinstance(lock["lock_version"], bool):
        raise SupplyChainPolicyError(f"unsupported dependency lock version: {lock['lock_version']!r}")
    entries = lock["dependencies"]
    if not isinstance(entries, list):
        raise SupplyChainPolicyError("dependency lock entries must be a list")
    dependencies = locked_dependencies(entries)
    if [dep.to_dict() for dep in dependencies] != entries:
        raise SupplyChainPolicyError("dependency lock must be normalized and sorted by name")
    return dependencies


def _check_sbom_header(sbom: Any, tool_id: str, tool_version: str) -> None:
    if not isinstance(sbom, Mapping):
        raise SupplyChainPolicyError("SBOM must be an object")
    if sbom.get("bomFormat") != SBOM_FORMAT or sbom.get("specVersion") != SBOM_SPEC_VERSION:
        raise SupplyChainPolicyError("SBOM must be CycloneDX 1.5 JSON")
    metadata = sbom.get("metadata")
    component = metadata.get("component") if isinstance(metadata, Mapping) else None
    if not isinstance(component, Mapping) or (component.get("name"), component.get("version")) != (
        tool_id,
        tool_version,
    ):
        raise SupplyChainPolicyError("SBOM metadata component must name this tool and version")


def _sbom_dependencies(sbom: Mapping[str, Any]) -> dict[str, str]:
    components = sbom.get("components")
    if not isinstance(components, list):
        raise SupplyChainPolicyError("SBOM components must be a list")
    listed: dict[str, str] = {}
    for component in components:
        purl, digest = _sbom_component_identity(component)
        if purl in listed:
            raise SupplyChainPolicyError(f"SBOM lists a component twice: {purl}")
        listed[purl] = digest
    return listed


def _sbom_component_identity(component: Any) -> tuple[str, str]:
    if not isinstance(component, Mapping) or not isinstance(component.get("purl"), str):
        raise SupplyChainPolicyError("each SBOM component needs a purl")
    digest = _single_sha256(component.get("hashes"))
    if digest is None:
        raise SupplyChainPolicyError(f"SBOM component needs exactly one SHA-256 hash: {component['purl']}")
    return component["purl"], digest


def _single_sha256(hashes: Any) -> str | None:
    if not isinstance(hashes, list):
        return None
    digests = [item.get("content") for item in hashes if isinstance(item, Mapping) and item.get("alg") == "SHA-256"]
    return digests[0] if len(digests) == 1 and isinstance(digests[0], str) else None


def _sbom_component(dep: LockedDependency) -> dict[str, Any]:
    return {
        "type": "library",
        "name": dep.name,
        "version": dep.version,
        "purl": dep.purl,
        "hashes": [{"alg": "SHA-256", "content": dep.sha256}],
    }
