"""Authenticated consent, grant, confirmation and decision routes (issue #1380, phase 2).

Maps the "Consent and scope" and "Execution and high-impact confirmation" sections of
ORIONCORE ``docs/AURORA_CONTINUITY_PACKAGE_POLICY_v1.md`` onto ``/v1/continuity/policy``.
Nothing a caller declares sets authority:

- A consent record always names the authenticated caller as the consenting party.
- Only an admin can issue an authorization grant or a high-impact confirmation, and a
  confirmation must come from someone other than the actor it confirms.
- A decision reads integrity and lifecycle from the stored checkpoint (its files are re-hashed), takes
  the actor from the token, and appends a receipt whatever the outcome. Content classes come
  from the checkpoint manifest; a caller can add classes but never narrow them, and a
  checkpoint that declares none is treated as holding every consent-requiring class.

Every record is real authority by construction: simulated or symbolic authority cannot be
created through this surface. Revocation appends a row; records are never edited.
"""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import datetime
from typing import Any, Dict, FrozenSet, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from src.middleware.fastapi_security import limiter
from src.security.oauth2 import User, get_current_active_user
from src.security.roles import Role

from .api import NAMESPACE_PATTERN, READ_RATE_LIMIT, WRITE_RATE_LIMIT, require_write, tenant_for
from .checkpoint import MANIFEST_FILE, read_checkpoint
from .ids import is_object_id, new_object_id, require_aware, utc_now
from .package import canonical_digest
from .policy import IntegrityStatus, PackageLifecycle, PolicyState
from .policy_decision import (
    CONSENT_CLASSES,
    AuthorityMode,
    AuthorizationGrant,
    Confirmation,
    ConsentRecord,
    ContentClass,
    Operation,
    OperationRequest,
    evaluate,
)
from .policy_store import PolicyStore, PolicyStoreError, RecordKind
from .restore_api import checkpoint_dir

logger = logging.getLogger(__name__)

policy_router = APIRouter(prefix="/policy")
POLICY_DB_ENV = "AURORA_CONTINUITY_POLICY_DB"
POLICY_LEDGER_DIR = "continuity_policy"
NOT_FOUND = "Not found"
ERROR_RESPONSES: Dict[int | str, Dict[str, Any]] = {
    403: {"description": "Caller may not issue or revoke this record"},
    404: {"description": "Unknown record or checkpoint for this tenant"},
    409: {"description": "Record already revoked"},
    422: {"description": "Invalid identifier or interval"},
}


class _Store:
    """Lazily created process-wide store; tests may replace it."""

    store: Optional[PolicyStore] = None
    ledger: Any = None


def get_policy_store() -> PolicyStore:
    """Return the shared store (AURORA_CONTINUITY_POLICY_DB, default in memory), mirrored to the Insight Ledger."""
    if _Store.store is None:
        from modules.insight_ledger.ledger_core import InsightLedger

        from .policy_ledger import ledger_sink

        _Store.ledger = InsightLedger(storage_path=POLICY_LEDGER_DIR)
        _Store.store = PolicyStore(os.environ.get(POLICY_DB_ENV, ":memory:"), audit=ledger_sink(_Store.ledger))
    return _Store.store


def get_policy_ledger() -> Any:
    """Return the Insight Ledger the default store publishes to, or None when a store was installed without one."""
    get_policy_store()
    return _Store.ledger


def set_policy_store(store: PolicyStore, ledger: Any = None) -> None:
    """Install a store and the ledger its audit sink writes to, if any (for tests and embedding applications)."""
    _Store.store = store
    _Store.ledger = ledger


def require_admin(user: User = Depends(require_write)) -> User:
    """Require a write-capable caller with the admin role (the issuing authority)."""
    if user.role != Role.ADMIN:
        raise HTTPException(status_code=403, detail="Only an admin can issue this record")
    return user


def _future(value: datetime, name: str) -> datetime:
    """Return an aware timestamp that is still in the future."""
    try:
        aware = require_aware(value, name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"{name} needs a timezone") from exc
    if aware <= utc_now():
        raise HTTPException(status_code=422, detail=f"{name} must be in the future")
    return aware


def _record_id(record_id: str) -> str:
    """Validate a record ID taken from the path."""
    if not is_object_id(record_id):
        raise HTTPException(status_code=422, detail="record_id must be a UUIDv7")
    return record_id


# -- request models ----------------------------------------------------------------


class _Scoped(BaseModel):
    """Fields every policy request carries."""

    namespace: str = Field(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)


class ConsentCreate(_Scoped):
    """Consent from the authenticated caller for operations on one of their checkpoints."""

    checkpoint_id: str = Field(min_length=36, max_length=36)
    purpose: str = Field(min_length=1, max_length=200)
    permitted_operations: List[Operation] = Field(min_length=1, max_length=7)
    covered_classes: List[ContentClass] = Field(default_factory=list, max_length=9)
    excluded_classes: List[ContentClass] = Field(default_factory=list, max_length=9)
    prohibited_uses: List[str] = Field(default_factory=list, max_length=20)
    authority_basis: str = Field(min_length=1, max_length=200)
    revocation_method: str = Field(default="POST /v1/continuity/policy/consent/{id}/revoke", max_length=200)
    expires_at: datetime


class GrantCreate(_Scoped):
    """An admin grant for one actor, operation set and checkpoint."""

    actor: str = Field(min_length=1, max_length=100)
    checkpoint_id: str = Field(min_length=36, max_length=36)
    operations: List[Operation] = Field(min_length=1, max_length=7)
    valid_until: datetime


class ConfirmationCreate(_Scoped):
    """An admin confirmation for one actor, action and target revision."""

    actor: str = Field(min_length=1, max_length=100)
    checkpoint_id: str = Field(min_length=36, max_length=36)
    operation: Operation
    revision: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    expires_at: datetime


class RevokeRequest(_Scoped):
    """Revoke a record; grants and confirmations name the actor they were issued for."""

    actor: Optional[str] = Field(default=None, max_length=100)
    evidence: str = Field(min_length=1, max_length=2000)


class DecisionRequest(_Scoped):
    """Ask whether the caller may perform an operation on one of their checkpoints."""

    checkpoint_id: str = Field(min_length=36, max_length=36)
    operation: Operation
    purpose: str = Field(min_length=1, max_length=200)
    content_classes: List[ContentClass] = Field(default_factory=list, max_length=9)
    grant_id: Optional[str] = Field(default=None, min_length=36, max_length=36)
    consent_id: Optional[str] = Field(default=None, min_length=36, max_length=36)
    confirmation_id: Optional[str] = Field(default=None, min_length=36, max_length=36)


# -- helpers -----------------------------------------------------------------------


def _declared_classes(manifest: Any) -> Optional[FrozenSet[ContentClass]]:
    """Return the content classes a manifest declares, or None when it declares none or any unknown class."""
    declared = manifest.get("content_classes") if isinstance(manifest, dict) else None
    if not isinstance(declared, list) or not declared:
        return None
    try:
        return frozenset(ContentClass(c) for c in declared)
    except ValueError:
        return None


def _declared_lifecycle(manifest: Any) -> Optional[PackageLifecycle]:
    """Return the lifecycle a manifest declares, active when it declares none, or None when it is unreadable."""
    dimensions = manifest.get("policy_dimensions", {}) if isinstance(manifest, dict) else None
    if not isinstance(dimensions, dict):
        return None
    if "package_lifecycle" not in dimensions:
        return PackageLifecycle.ACTIVE
    entry = dimensions["package_lifecycle"]
    try:
        return PackageLifecycle(entry.get("status") if isinstance(entry, dict) else None)
    except ValueError:
        return None


def _checkpoint_state(tenant: str, checkpoint_id: str) -> tuple:
    """Return (revision, integrity, declared classes, lifecycle) for a stored checkpoint, re-hashing its files.

    An unreadable manifest is a failed integrity check, not a server error, so the decision is still recorded.
    """
    directory = checkpoint_dir(tenant, checkpoint_id)
    manifest_path = directory / MANIFEST_FILE
    if not manifest_path.is_file():
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    try:
        loaded = read_checkpoint(directory)
    except (ValueError, OSError):
        raw = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        return raw, IntegrityStatus.FAILED, None, None
    status = IntegrityStatus.VERIFIED if loaded["report"].passed else IntegrityStatus.FAILED
    manifest = loaded["manifest"]
    return canonical_digest(manifest), status, _declared_classes(manifest), _declared_lifecycle(manifest)


def effective_classes(requested: FrozenSet[ContentClass], declared: Optional[FrozenSet[ContentClass]]) -> FrozenSet:
    """Return the classes to evaluate: the caller cannot narrow them, and undeclared content counts as sensitive."""
    trusted = CONSENT_CLASSES if declared is None else declared
    return frozenset(requested) | trusted


def _lookup(kind: RecordKind, tenant: str, record_id: Optional[str]):
    """Return a tenant's record by ID, or None when no ID was given or it is unknown."""
    if record_id is None:
        return None
    found = get_policy_store().get(kind, tenant, record_id)
    return None if found is None else found[1]


def _revoke_tenant(kind: RecordKind, payload: RevokeRequest, user: User) -> str:
    """Return the tenant a revocation targets, enforcing who may revoke what."""
    if kind is RecordKind.CONSENT:
        return tenant_for(user.username, payload.namespace)
    if user.role != Role.ADMIN:
        raise HTTPException(status_code=403, detail="Only an admin can revoke grants and confirmations")
    if not payload.actor:
        raise HTTPException(status_code=422, detail="actor is required to revoke a grant or confirmation")
    return tenant_for(payload.actor, payload.namespace)


# -- routes ------------------------------------------------------------------------


@policy_router.post("/consents", status_code=201, responses=ERROR_RESPONSES)
@limiter.limit(WRITE_RATE_LIMIT)
async def create_consent(payload: ConsentCreate, request: Request, user: User = Depends(require_write)):
    """Record the caller's own consent; the caller is always the consenting party."""
    tenant = tenant_for(user.username, payload.namespace)
    record = ConsentRecord(
        consent_id=new_object_id(),
        consenting_party=user.username,
        authority_basis=payload.authority_basis,
        authority_mode=AuthorityMode.REAL,
        purpose=payload.purpose,
        permitted_operations=frozenset(payload.permitted_operations),
        covered_classes=frozenset(payload.covered_classes),
        excluded_classes=frozenset(payload.excluded_classes),
        prohibited_uses=tuple(payload.prohibited_uses),
        issued_at=utc_now(),
        expires_at=_future(payload.expires_at, "expires_at"),
        tenant=tenant,
        resource=payload.checkpoint_id,
        user=user.username,
        revocation_method=payload.revocation_method,
    )
    consent_id = get_policy_store().add(RecordKind.CONSENT, tenant, user.username, record)
    logger.info("continuity consent recorded")
    return {"consent_id": consent_id}


@policy_router.post("/grants", status_code=201, responses=ERROR_RESPONSES)
@limiter.limit(WRITE_RATE_LIMIT)
async def create_grant(payload: GrantCreate, request: Request, user: User = Depends(require_admin)):
    """Issue an authorization grant (admin only)."""
    tenant = tenant_for(payload.actor, payload.namespace)
    record = AuthorizationGrant(
        grant_id=new_object_id(),
        actor=payload.actor,
        operations=frozenset(payload.operations),
        resource=payload.checkpoint_id,
        tenant=tenant,
        valid_from=utc_now(),
        valid_until=_future(payload.valid_until, "valid_until"),
    )
    grant_id = get_policy_store().add(RecordKind.GRANT, tenant, user.username, record)
    logger.info("continuity grant issued")
    return {"grant_id": grant_id}


@policy_router.post("/confirmations", status_code=201, responses=ERROR_RESPONSES)
@limiter.limit(WRITE_RATE_LIMIT)
async def create_confirmation(payload: ConfirmationCreate, request: Request, user: User = Depends(require_admin)):
    """Issue a high-impact confirmation (admin only, and never for the confirming admin's own action)."""
    if payload.actor == user.username:
        raise HTTPException(status_code=403, detail="A confirmation must come from someone other than the actor")
    tenant = tenant_for(payload.actor, payload.namespace)
    record = Confirmation(
        confirmed_by=user.username,
        actor=payload.actor,
        operation=payload.operation,
        revision=payload.revision,
        scope=payload.checkpoint_id,
        expires_at=_future(payload.expires_at, "expires_at"),
    )
    confirmation_id = get_policy_store().add(RecordKind.CONFIRMATION, tenant, user.username, record)
    logger.info("continuity confirmation issued")
    return {"confirmation_id": confirmation_id}


@policy_router.post("/{kind}/{record_id}/revoke", responses=ERROR_RESPONSES)
@limiter.limit(WRITE_RATE_LIMIT)
async def revoke_record(
    kind: RecordKind, record_id: str, payload: RevokeRequest, request: Request, user: User = Depends(require_write)
):
    """Append a revocation; consents are revoked by their consenting party, the rest by an admin."""
    tenant = _revoke_tenant(kind, payload, user)
    try:
        at = get_policy_store().revoke(kind, tenant, _record_id(record_id), user.username, payload.evidence)
    except PolicyStoreError as exc:
        status = 404 if str(exc) == "unknown record" else 409
        raise HTTPException(status_code=status, detail=NOT_FOUND if status == 404 else "Already revoked") from exc
    logger.info("continuity policy record revoked")
    return {"record_id": record_id, "revoked_at": at.isoformat()}


def evaluate_and_record(tenant: str, actor: str, payload: DecisionRequest, extra: Optional[Dict[str, Any]] = None):
    """Evaluate one operation from server-derived state, append the receipt, and return (decision_id, body)."""
    revision, integrity, declared, lifecycle = _checkpoint_state(tenant, payload.checkpoint_id)
    classes = effective_classes(frozenset(payload.content_classes), declared)
    op = OperationRequest(
        operation=payload.operation,
        actor=actor,
        tenant=tenant,
        resource=payload.checkpoint_id,
        revision=revision,
        purpose=payload.purpose,
        at=utc_now(),
        content_classes=classes,
        user=actor,
    )
    decision = evaluate(
        op,
        # An unreadable lifecycle is treated as withdrawn, the most restrictive one.
        PolicyState(integrity_status=integrity, package_lifecycle=lifecycle or PackageLifecycle.WITHDRAWN),
        grant=_lookup(RecordKind.GRANT, tenant, payload.grant_id),
        consent=_lookup(RecordKind.CONSENT, tenant, payload.consent_id),
        confirmation=_lookup(RecordKind.CONFIRMATION, tenant, payload.confirmation_id),
    )
    body = {
        "operation": payload.operation.value,
        "checkpoint_id": payload.checkpoint_id,
        "revision": revision,
        "integrity_status": integrity.value,
        "package_lifecycle": lifecycle.value if lifecycle else "unknown",
        "purpose": payload.purpose,
        "content_classes": sorted(c.value for c in classes),
        "classification_source": "caller_and_unclassified_default" if declared is None else "checkpoint_manifest",
        "evaluated_at": op.at.isoformat(),
        "records": {"grant": payload.grant_id, "consent": payload.consent_id, "confirmation": payload.confirmation_id},
        **(extra or {}),
        **decision.to_dict(),
    }
    return get_policy_store().record_decision(tenant, actor, body), body


def require_allowed(tenant: str, actor: str, namespace: str, decision_id: str, operation: Operation, resource: str):
    """Re-evaluate a stored decision now; raise 403 unless it still allows this operation. Return (id, revision).

    The stored decision names the records and scope; everything is checked again now (policy: "Revalidate consent,
    layer, and other permissions when the action runs"), and the re-evaluation is itself recorded.
    """
    stored = get_policy_store().decision(tenant, _record_id(decision_id))
    if stored is None or stored.get("operation") != operation.value or stored.get("checkpoint_id") != resource:
        raise HTTPException(status_code=403, detail="No policy decision for this operation and checkpoint")
    records = stored.get("records") or {}
    request = DecisionRequest(
        namespace=namespace,
        checkpoint_id=resource,
        operation=operation,
        purpose=stored["purpose"],
        content_classes=[ContentClass(c) for c in stored.get("content_classes", [])],
        grant_id=records.get("grant"),
        consent_id=records.get("consent"),
        confirmation_id=records.get("confirmation"),
    )
    new_id, body = evaluate_and_record(tenant, actor, request, {"reevaluates": decision_id})
    if not body["allowed"]:
        codes = sorted({p["code"] for p in body["problems"]})
        raise HTTPException(status_code=403, detail={"decision_id": new_id, "problems": codes})
    return new_id, body["revision"]


@policy_router.post("/decisions", status_code=201, responses=ERROR_RESPONSES)
@limiter.limit(WRITE_RATE_LIMIT)
async def decide(payload: DecisionRequest, request: Request, user: User = Depends(require_write)):
    """Decide one operation for the caller and append the decision receipt."""
    decision_id, body = evaluate_and_record(tenant_for(user.username, payload.namespace), user.username, payload)
    logger.info("continuity policy decision recorded")
    return {"decision_id": decision_id, **body}


@policy_router.get("/decisions/{decision_id}", responses=ERROR_RESPONSES)
@limiter.limit(READ_RATE_LIMIT)
async def get_decision(
    decision_id: str, namespace: str, request: Request, user: User = Depends(get_current_active_user)
):
    """Return one of the caller's decision receipts."""
    body = get_policy_store().decision(tenant_for(user.username, namespace), _record_id(decision_id))
    if body is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return {"decision_id": decision_id, **body}
