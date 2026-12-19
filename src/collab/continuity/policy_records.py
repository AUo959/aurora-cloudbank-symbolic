"""Secret references, executable-content declarations and deletion evidence (issue #1380, phase 1).

Maps the secret, execution and "Retention and deletion" parts of ORIONCORE
``docs/AURORA_CONTINUITY_PACKAGE_POLICY_v1.md``. Validators here only read: they
never resolve a secret reference, never run declared content and never delete.
Findings name a path, never the value found there.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Any, Dict, FrozenSet, Iterator, List, Mapping, Optional, Tuple

from .policy import Problem

SECRET_REF_PATTERN = re.compile(r"^(vault|env|kms|ssm|keychain)://[A-Za-z0-9_.\-/]{1,200}$")
SECRET_KEY_NAMES = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "api_key",
        "apikey",
        "access_token",
        "refresh_token",
        "private_key",
        "client_secret",
        "token",
        "credential",
        "credentials",
    }
)
SECRET_VALUE_PATTERNS: Tuple[re.Pattern, ...] = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_\-]{20,}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}\b"),
)
REFERENCE_KEY_SUFFIXES = ("_ref", "_reference")


class RetentionAction(str, Enum):
    """The seven distinct custody actions."""

    RETAIN = "retain"
    ARCHIVE = "archive"
    REDACT = "redact"
    REVOKE = "revoke"
    SUPERSEDE = "supersede"
    DESTROY = "destroy"
    PURGE = "purge"


class StoreOutcome(str, Enum):
    """What happened to one store or copy class during a deletion."""

    REMOVED = "removed"
    RETAINED = "retained"
    UNRESOLVED = "unresolved"
    NOT_APPLICABLE = "not_applicable"


DELETION_ACTIONS: FrozenSet[RetentionAction] = frozenset({RetentionAction.DESTROY, RetentionAction.PURGE})
STORE_CLASSES = ("primary", "replicas", "backups", "registries", "projections", "indexes", "caches")
DELETION_FIELDS = ("scope", "authority", "timestamp", "reason", "verification_method")
EXECUTABLE_FIELDS = (
    "content_id",
    "digest",
    "runtime",
    "dependencies",
    "filesystem",
    "network",
    "models",
    "secret_refs",
    "permissions",
    "expected_effects",
    "sandbox",
    "approval",
    "rollback",
)
ACTIVATION_KEYS = frozenset({"enabled", "auto_run", "autorun", "execute_on_import", "run_on_load", "activate"})


def is_secret_reference(value: Any) -> bool:
    """Return True when value is a secret reference rather than a value."""
    return isinstance(value, str) and bool(SECRET_REF_PATTERN.match(value))


def _walk(node: Any, path: str = "") -> Iterator[Tuple[str, str, Any]]:
    """Yield (path, key, value) for every mapping entry and list item under node."""
    if isinstance(node, Mapping):
        for key, value in node.items():
            sub = f"{path}.{key}" if path else str(key)
            yield sub, str(key), value
            yield from _walk(value, sub)
    elif isinstance(node, list):
        for index, item in enumerate(node):
            sub = f"{path}[{index}]"
            yield sub, "", item
            yield from _walk(item, sub)


def _secret_at(key: str, value: Any) -> bool:
    """Return True when a key/value pair holds a plaintext secret."""
    if not isinstance(value, str) or not value or is_secret_reference(value):
        return False
    lowered = key.lower()
    named = lowered in SECRET_KEY_NAMES and not lowered.endswith(REFERENCE_KEY_SUFFIXES)
    return named or any(p.search(value) for p in SECRET_VALUE_PATTERNS)


def find_plaintext_secrets(record: Any) -> List[Problem]:
    """Return one problem per path that holds a plaintext secret. Values are never echoed."""
    return [
        Problem("POL-K001", f"plaintext secret at {path}; store a secret reference instead")
        for path, key, value in _walk(record)
        if _secret_at(key, value)
    ]


def secret_reference_problems(refs: Any) -> List[Problem]:
    """Check a list of secret references; resolution is never attempted."""
    if not isinstance(refs, list):
        return [Problem("POL-K002", "secret_refs must be a list of references")]
    return [
        Problem("POL-K003", f"secret_refs[{i}] is not a secret reference")
        for i, ref in enumerate(refs)
        if not is_secret_reference(ref)
    ]


def _activation_problems(declaration: Mapping[str, Any]) -> List[Problem]:
    """Refuse any field that would switch execution on from the declaration."""
    return [
        Problem("POL-E002", f"{path} would activate execution; a declaration cannot")
        for path, key, value in _walk(declaration)
        if key.lower() in ACTIVATION_KEYS and value not in (False, None, "false", "disabled")
    ]


def executable_content_problems(declaration: Mapping[str, Any]) -> List[Problem]:
    """Validate an executable-content declaration. Passing it does not enable anything."""
    missing = [f for f in EXECUTABLE_FIELDS if f not in declaration]
    problems = [Problem("POL-E003", f"missing declaration fields: {', '.join(missing)}")] if missing else []
    problems += _activation_problems(declaration)
    problems += secret_reference_problems(declaration.get("secret_refs", []))
    problems += find_plaintext_secrets(declaration)
    return problems


def _store_problems(stores: Any) -> Tuple[List[Problem], List[str]]:
    """Check every store class has a recorded outcome; return unresolved classes too."""
    if not isinstance(stores, Mapping):
        return [Problem("POL-R003", "stores must map each store class to an outcome")], []
    problems, unresolved = [], []
    for store in STORE_CLASSES:
        try:
            outcome = StoreOutcome(stores.get(store))
        except ValueError:
            problems.append(Problem("POL-R003", f"stores.{store} needs an outcome"))
            continue
        if outcome is StoreOutcome.UNRESOLVED:
            unresolved.append(store)
    return problems, unresolved


def _deletion_action(evidence: Mapping[str, Any]) -> Tuple[Optional[RetentionAction], List[Problem]]:
    """Return the deletion action, or the problem that makes it unusable."""
    try:
        action = RetentionAction(evidence.get("action"))
    except ValueError:
        return None, [Problem("POL-R001", "unknown retention action")]
    if action not in DELETION_ACTIONS:
        return None, [Problem("POL-R002", f"{action.value} is not deletion and needs no deletion evidence")]
    return action, []


def _external_problems(action: RetentionAction, external: Any, unresolved: List[str]) -> List[Problem]:
    """Check the external-copy list and refuse a purge with anything unresolved."""
    problems = []
    if not isinstance(external, list):
        problems.append(Problem("POL-R005", "external_copies must list provider or third-party copies, even if empty"))
    if action is RetentionAction.PURGE and (unresolved or _unresolved_external(external)):
        problems.append(Problem("POL-R006", "purge cannot be claimed while any store or external copy is unresolved"))
    return problems


def deletion_evidence_problems(evidence: Mapping[str, Any]) -> List[Problem]:
    """Validate destroy or purge evidence against the policy's required fields."""
    action, problems = _deletion_action(evidence)
    if action is None:
        return problems
    missing = [f for f in DELETION_FIELDS if not evidence.get(f)]
    if missing:
        problems.append(Problem("POL-R004", f"missing deletion evidence: {', '.join(missing)}"))
    store_problems, unresolved = _store_problems(evidence.get("stores"))
    return problems + store_problems + _external_problems(action, evidence.get("external_copies"), unresolved)


def _unresolved_external(external: Any) -> bool:
    """Return True when any listed external copy lacks custodian evidence."""
    if not isinstance(external, list):
        return False
    return any(not (isinstance(c, Mapping) and c.get("custodian_evidence")) for c in external)


def deletion_summary(evidence: Mapping[str, Any]) -> Dict[str, Any]:
    """Summarize what a deletion record supports, without upgrading it."""
    stores = evidence.get("stores") if isinstance(evidence.get("stores"), Mapping) else {}
    return {
        "action": evidence.get("action"),
        "removed": sorted(k for k, v in stores.items() if v == StoreOutcome.REMOVED.value),
        "unresolved": sorted(k for k, v in stores.items() if v == StoreOutcome.UNRESOLVED.value),
        "external_unresolved": _unresolved_external(evidence.get("external_copies")),
        "valid": not deletion_evidence_problems(evidence),
    }
