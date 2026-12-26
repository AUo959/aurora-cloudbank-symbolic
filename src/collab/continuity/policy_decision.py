"""Consent, authorization and confirmation checks for one continuity operation (issue #1380, phase 1).

Maps the "Consent and scope" and "Execution and high-impact confirmation" sections of
ORIONCORE ``docs/AURORA_CONTINUITY_PACKAGE_POLICY_v1.md``. Every check fails closed:
missing, expired, revoked, out-of-scope or simulated authority denies the operation.
Signature status and organizational trust are never read here, because neither
grants an operation. Execution is always denied in this phase: a declaration cannot
activate it and no enforcement decision path exists yet.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, FrozenSet, List, Mapping, Optional, Tuple

from .ids import require_aware
from .policy import IntegrityStatus, PackageLifecycle, PolicyState, Problem


class Operation(str, Enum):
    """Operations a consent record or grant can name."""

    REFERENCE = "reference"
    COPY = "copy"
    REPLAY = "replay"
    INHERITANCE = "inheritance"
    RELAY = "relay"
    PUBLICATION = "publication"
    EXECUTION = "execution"


class ContentClass(str, Enum):
    """Content classes the policy names; the consent-requiring ones are listed below."""

    PERSONAL_DATA = "personal_data"
    PRIVATE_COMMUNICATIONS = "private_communications"
    IDENTITY_LINKED_MEMORY = "identity_linked_memory"
    CONFIDENTIAL_WORK = "confidential_work"
    CROSS_USER_CONTEXT = "cross_user_context"
    RESTRICTED_IP = "restricted_ip"
    SENSITIVE_OPERATIONAL = "sensitive_operational"
    PUBLIC = "public"
    SIMULATION_OUTPUT = "simulation_output"


class AuthorityMode(str, Enum):
    """Whether an authority is real or exists only inside a simulation or symbolic record."""

    REAL = "real"
    SIMULATED = "simulated"
    FICTIONAL_ROLE = "fictional_role"
    SYMBOLIC = "symbolic"


CONSENT_CLASSES: FrozenSet[ContentClass] = frozenset(
    {
        ContentClass.PERSONAL_DATA,
        ContentClass.PRIVATE_COMMUNICATIONS,
        ContentClass.IDENTITY_LINKED_MEMORY,
        ContentClass.CONFIDENTIAL_WORK,
        ContentClass.CROSS_USER_CONTEXT,
        ContentClass.RESTRICTED_IP,
        ContentClass.SENSITIVE_OPERATIONAL,
    }
)
NEEDS_INTEGRITY: FrozenSet[Operation] = frozenset(set(Operation) - {Operation.REFERENCE})
ARCHIVED_BLOCKS: FrozenSet[Operation] = frozenset(
    {Operation.INHERITANCE, Operation.RELAY, Operation.PUBLICATION, Operation.EXECUTION}
)
ALWAYS_CONFIRM: FrozenSet[Operation] = frozenset({Operation.RELAY, Operation.PUBLICATION, Operation.EXECUTION})


@dataclass(frozen=True)
class OperationRequest:
    """One requested operation on one package revision."""

    operation: Operation
    actor: str
    tenant: str
    resource: str
    revision: str
    purpose: str
    at: datetime
    content_classes: FrozenSet[ContentClass] = frozenset()
    user: Optional[str] = None
    repository: Optional[str] = None


@dataclass(frozen=True)
class ConsentRecord:
    """A scoped consent grant (policy: consent record fields)."""

    consent_id: str
    consenting_party: str
    authority_basis: str
    authority_mode: AuthorityMode
    purpose: str
    permitted_operations: FrozenSet[Operation]
    covered_classes: FrozenSet[ContentClass]
    issued_at: datetime
    expires_at: datetime
    tenant: str
    resource: str
    revocation_method: str
    excluded_classes: FrozenSet[ContentClass] = frozenset()
    prohibited_uses: Tuple[str, ...] = ()
    user: Optional[str] = None
    repository: Optional[str] = None
    revoked_at: Optional[datetime] = None
    revocation_evidence: Optional[str] = None


@dataclass(frozen=True)
class AuthorizationGrant:
    """A grant for one actor, operation set, resource and tenant."""

    grant_id: str
    actor: str
    operations: FrozenSet[Operation]
    resource: str
    tenant: str
    valid_from: datetime
    valid_until: datetime
    authority_mode: AuthorityMode = AuthorityMode.REAL
    revoked_at: Optional[datetime] = None


@dataclass(frozen=True)
class Confirmation:
    """An explicit high-impact confirmation naming actor, action, target revision, scope and expiry."""

    confirmed_by: str
    actor: str
    operation: Operation
    revision: str
    scope: str
    expires_at: datetime


@dataclass(frozen=True)
class Decision:
    """The outcome of one evaluation. Denied unless every check passed."""

    allowed: bool
    problems: Tuple[Problem, ...] = field(default_factory=tuple)

    def to_dict(self) -> Mapping[str, Any]:
        """Serialize the decision."""
        return {"allowed": self.allowed, "problems": [p.to_dict() for p in self.problems]}


def _live(at: datetime, start: datetime, end: datetime, revoked: Optional[datetime]) -> Optional[str]:
    """Return why an interval does not cover at, or None when it does."""
    at, start, end = require_aware(at), require_aware(start), require_aware(end)
    if revoked is not None and require_aware(revoked) <= at:
        return "revoked"
    if at < start:
        return "not yet valid"
    if at >= end:
        return "expired"
    return None


def _scope_mismatch(request: OperationRequest, tenant: str, resource: str) -> bool:
    """Return True when a grant or consent names another tenant or resource."""
    return request.tenant != tenant or request.resource != resource


def state_problems(request: OperationRequest, state: PolicyState) -> List[Problem]:
    """Check integrity and lifecycle for the request."""
    problems = []
    if request.operation in NEEDS_INTEGRITY and state.integrity_status is not IntegrityStatus.VERIFIED:
        problems.append(Problem("POL-D001", f"{request.operation.value} needs verified integrity"))
    if state.package_lifecycle is PackageLifecycle.WITHDRAWN and request.operation is not Operation.REFERENCE:
        problems.append(Problem("POL-D002", "withdrawn revisions allow reference only"))
    if state.package_lifecycle is PackageLifecycle.ARCHIVED and request.operation in ARCHIVED_BLOCKS:
        problems.append(Problem("POL-D003", "archived revisions need restore validation first"))
    return problems


def authorization_problems(request: OperationRequest, grant: Optional[AuthorizationGrant]) -> List[Problem]:
    """Check that an active, real, in-scope grant covers the operation."""
    if grant is None:
        return [Problem("POL-D010", "no authorization grant; signatures and trust grant nothing")]
    problems = []
    if grant.authority_mode is not AuthorityMode.REAL:
        problems.append(Problem("POL-D011", f"{grant.authority_mode.value} authority gives zero real-world authority"))
    reason = _live(request.at, grant.valid_from, grant.valid_until, grant.revoked_at)
    if reason:
        problems.append(Problem("POL-D012", f"authorization {reason}"))
    if grant.actor != request.actor or request.operation not in grant.operations:
        problems.append(Problem("POL-D013", "authorization does not name this actor and operation"))
    if _scope_mismatch(request, grant.tenant, grant.resource):
        problems.append(Problem("POL-D014", "authorization is for another tenant or resource"))
    return problems


def _optional_match(expected: Optional[str], actual: Optional[str]) -> bool:
    """Return True when expected is unset or equals actual."""
    return expected is None or expected == actual


def _normal(use: str) -> str:
    """Return a use or purpose with case and spacing differences removed, so neither hides a prohibition."""
    return " ".join(use.split()).casefold()


def _covers_classes(request: OperationRequest, consent: ConsentRecord) -> bool:
    """Return True when consent covers every sensitive class and excludes none requested."""
    sensitive = request.content_classes & CONSENT_CLASSES
    return sensitive <= consent.covered_classes and not request.content_classes & consent.excluded_classes


def _consent_in_scope(request: OperationRequest, consent: ConsentRecord) -> bool:
    """Return True when consent names this tenant and resource, and this user and repository when it names any."""
    scoped = _optional_match(consent.user, request.user) and _optional_match(consent.repository, request.repository)
    return scoped and not _scope_mismatch(request, consent.tenant, consent.resource)


def _consent_scope_problems(request: OperationRequest, consent: ConsentRecord) -> List[Problem]:
    """Check operation, purpose, classes and scope of a consent record."""
    problems = []
    if request.operation not in consent.permitted_operations or request.purpose != consent.purpose:
        problems.append(Problem("POL-D023", "consent does not cover this operation and purpose"))
    if not _covers_classes(request, consent):
        problems.append(Problem("POL-D024", "consent does not cover every content class"))
    if not _consent_in_scope(request, consent):
        problems.append(Problem("POL-D025", "consent is for another tenant, user, repository or resource"))
    if _normal(request.purpose) in {_normal(use) for use in consent.prohibited_uses}:
        problems.append(Problem("POL-D026", "consent prohibits this use"))
    return problems


def consent_problems(request: OperationRequest, consent: Optional[ConsentRecord]) -> List[Problem]:
    """Check consent when the request touches a consent-requiring class."""
    if not request.content_classes & CONSENT_CLASSES:
        return []
    if consent is None:
        return [Problem("POL-D020", "consent required and absent")]
    problems = []
    if consent.authority_mode is not AuthorityMode.REAL:
        problems.append(Problem("POL-D021", f"{consent.authority_mode.value} consent gives zero real-world authority"))
    reason = _live(request.at, consent.issued_at, consent.expires_at, consent.revoked_at)
    if reason:
        problems.append(Problem("POL-D022", f"consent {reason}"))
    return problems + _consent_scope_problems(request, consent)


def needs_confirmation(request: OperationRequest) -> bool:
    """Return True for the policy's high-impact actions."""
    sensitive = bool(request.content_classes & CONSENT_CLASSES)
    identity_linked = ContentClass.IDENTITY_LINKED_MEMORY in request.content_classes
    if request.operation in ALWAYS_CONFIRM:
        return True
    return (request.operation is Operation.COPY and sensitive) or (
        request.operation is Operation.INHERITANCE and identity_linked
    )


def _confirmation_covers(request: OperationRequest, confirmation: Confirmation) -> bool:
    """Return True when the scope names this resource, alone or as ``tenant/resource``.

    The API stores the bare checkpoint ID, because it looks confirmations up within one tenant.
    """
    return confirmation.scope in (request.resource, f"{request.tenant}/{request.resource}")


def confirmation_problems(request: OperationRequest, confirmation: Optional[Confirmation]) -> List[Problem]:
    """Check that a high-impact action carries a matching, unexpired confirmation."""
    if not needs_confirmation(request):
        return []
    if confirmation is None:
        return [Problem("POL-D030", f"{request.operation.value} is high-impact and needs explicit confirmation")]
    matches = (confirmation.actor, confirmation.operation, confirmation.revision) == (
        request.actor,
        request.operation,
        request.revision,
    )
    problems = [] if matches else [Problem("POL-D031", "confirmation names another actor, action or revision")]
    if require_aware(request.at) >= require_aware(confirmation.expires_at):
        problems.append(Problem("POL-D032", "confirmation expired"))
    if not _confirmation_covers(request, confirmation):
        problems.append(Problem("POL-D033", "confirmation is for another tenant or resource"))
    return problems


def evaluate(
    request: OperationRequest,
    state: PolicyState,
    grant: Optional[AuthorizationGrant] = None,
    consent: Optional[ConsentRecord] = None,
    confirmation: Optional[Confirmation] = None,
) -> Decision:
    """Decide one operation. Every check runs so the caller sees every reason for a denial."""
    problems = state_problems(request, state)
    problems += authorization_problems(request, grant)
    problems += consent_problems(request, consent)
    problems += confirmation_problems(request, confirmation)
    if request.operation is Operation.EXECUTION:
        problems.append(Problem("POL-E001", "executable content is disabled; no enforcement path activates it"))
    return Decision(allowed=not problems, problems=tuple(problems))
