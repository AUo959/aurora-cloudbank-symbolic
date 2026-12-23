"""Authenticated HTTP surface for continuity identity and assets (issue #1368, phase 3).

Every route needs a JWT. Mutations also need a separate CSRF token and a role
above observer. The namespace a caller names is always scoped to that caller:
storage uses a tenant prefix derived from the username, so one user can never
resolve another user's aliases or read another user's assets.
"""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field

from src.middleware.fastapi_security import limiter, verify_csrf_token
from src.security.oauth2 import User, get_current_active_user
from src.security.roles import Role

from .assets import (
    AssetChange,
    AssetEvent,
    AssetNotFoundError,
    AssetRegistryError,
    AssetSpec,
    AssetType,
    ConcurrencyError,
    ContinuityAssetRegistry,
    Disposition,
    Evidence,
)
from .classification import ClassificationError, StateClassification
from .identity import AliasConflictError, AliasGeneration, ContinuityIdentityRegistry, NotFoundError, ObjectKind
from .ids import IdentifierError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/continuity", tags=["continuity"])

WRITE_RATE_LIMIT = "30/minute"
READ_RATE_LIMIT = "120/minute"
NAMESPACE_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"
LEDGER_DIR = "continuity_assets"


class _Registries:
    """Lazily created process-wide registries; tests may replace them."""

    identity: Optional[ContinuityIdentityRegistry] = None
    assets: Optional[ContinuityAssetRegistry] = None


def get_identity_registry() -> ContinuityIdentityRegistry:
    """Return the shared identity registry (database from AURORA_CONTINUITY_DB, default in memory)."""
    if _Registries.identity is None:
        _Registries.identity = ContinuityIdentityRegistry(os.environ.get("AURORA_CONTINUITY_DB", ":memory:"))
    return _Registries.identity


def get_asset_registry() -> ContinuityAssetRegistry:
    """Return the shared asset registry over the continuity Insight Ledger."""
    if _Registries.assets is None:
        from modules.insight_ledger.ledger_core import InsightLedger

        _Registries.assets = ContinuityAssetRegistry(InsightLedger(storage_path=LEDGER_DIR))
    return _Registries.assets


def set_registries(identity: ContinuityIdentityRegistry, assets: ContinuityAssetRegistry) -> None:
    """Install registries (for tests and embedding applications)."""
    _Registries.identity = identity
    _Registries.assets = assets


def tenant_for(username: str, namespace: str) -> str:
    """Return the storage namespace a user's namespace maps to."""
    digest = hashlib.sha256(username.encode("utf-8")).hexdigest()[:16]
    return f"t{digest}-{namespace}"


def tenant_namespace(user: User, namespace: str) -> str:
    """Return the storage namespace for a caller's namespace."""
    return tenant_for(user.username, namespace)


def require_write(
    csrf_token: Optional[str] = Header(None, alias="X-CSRF-Token"),
    current_user: User = Depends(get_current_active_user),
) -> User:
    """Require a JWT, a CSRF token, and a role that may write."""
    if not csrf_token:
        raise HTTPException(status_code=403, detail="Missing CSRF token")
    verify_csrf_token(HTTPAuthorizationCredentials(scheme="Bearer", credentials=csrf_token))
    if current_user.role == Role.OBSERVER:
        raise HTTPException(status_code=403, detail="Observers cannot change continuity records")
    return current_user


def _http_error(exc: Exception) -> HTTPException:
    """Map a registry error to an HTTP error without echoing internal detail."""
    if isinstance(exc, (NotFoundError, AssetNotFoundError)):
        return HTTPException(status_code=404, detail="Not found")
    if isinstance(exc, AliasConflictError):
        return HTTPException(status_code=409, detail="Alias already taken or reserved in this namespace")
    if isinstance(exc, ConcurrencyError):
        return HTTPException(status_code=409, detail="Stale expected_revision")
    return HTTPException(status_code=422, detail=type(exc).__name__)


_HANDLED = (IdentifierError, ClassificationError, NotFoundError, AssetRegistryError, AliasConflictError, ValueError)
HANDLED_ERRORS = _HANDLED
http_error = _http_error


# -- request models ----------------------------------------------------------------


class ObjectCreate(BaseModel):
    """Create a continuity object."""

    namespace: str = Field(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)
    object_kind: ObjectKind
    title: str = Field(min_length=1, max_length=256)
    parent_id: Optional[str] = Field(default=None, max_length=36)
    related_ids: List[str] = Field(default_factory=list, max_length=50)
    legacy_capsule_id: Optional[str] = Field(default=None, max_length=256)


class AliasCreate(BaseModel):
    """Register an object's alias."""

    namespace: str = Field(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)
    object_id: str = Field(min_length=36, max_length=36)
    display_alias: str = Field(min_length=1, max_length=64)
    title: str = Field(default="", max_length=256)
    generation_method: AliasGeneration = AliasGeneration.MANUAL


class AliasRename(BaseModel):
    """Rename an active alias."""

    namespace: str = Field(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)
    new_display_alias: str = Field(min_length=1, max_length=64)
    title: Optional[str] = Field(default=None, max_length=256)


class AssetCreate(BaseModel):
    """Register an asset."""

    namespace: str = Field(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)
    asset_type: AssetType
    title: str = Field(min_length=1, max_length=512)
    object_id: Optional[str] = Field(default=None, max_length=36)
    owner: Optional[str] = Field(default=None, max_length=128)
    review_date: Optional[datetime] = None
    classification: Dict[str, Any] = Field(default_factory=dict)


class AssetEventCreate(BaseModel):
    """Append a disposition event."""

    namespace: str = Field(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)
    event: AssetEvent
    expected_revision: int = Field(ge=1)
    evidence: List[Dict[str, Any]] = Field(default_factory=list, max_length=20)
    superseded_by: Optional[str] = Field(default=None, max_length=36)
    review_date: Optional[datetime] = None
    note: str = Field(default="", max_length=2000)


def _public(record: Dict[str, Any], namespace: str) -> Dict[str, Any]:
    """Return a record with the caller's own namespace in place of the storage namespace."""
    out = dict(record)
    out["namespace"] = namespace
    return out


# -- routes ------------------------------------------------------------------------


@router.post("/objects", status_code=201)
@limiter.limit(WRITE_RATE_LIMIT)
async def create_object(payload: ObjectCreate, request: Request, user: User = Depends(require_write)):
    """Create a continuity object with a fresh machine identity."""
    ns = tenant_namespace(user, payload.namespace)
    try:
        obj = get_identity_registry().create_object(
            ns,
            payload.object_kind,
            payload.title,
            parent_id=payload.parent_id,
            related_ids=payload.related_ids,
            legacy_capsule_id=payload.legacy_capsule_id,
        )
    except _HANDLED as exc:
        raise _http_error(exc) from exc
    logger.info("continuity object created (kind=%s)", obj.object_kind.value)
    return _public(obj.to_dict(), payload.namespace)


@router.post("/aliases", status_code=201)
@limiter.limit(WRITE_RATE_LIMIT)
async def create_alias(payload: AliasCreate, request: Request, user: User = Depends(require_write)):
    """Register an object's alias in the caller's namespace."""
    ns = tenant_namespace(user, payload.namespace)
    try:
        rec = get_identity_registry().register_alias(
            ns, payload.object_id, payload.display_alias, payload.title, payload.generation_method
        )
    except _HANDLED as exc:
        raise _http_error(exc) from exc
    return _public(rec.to_dict(), payload.namespace)


@router.patch("/aliases/{alias}")
@limiter.limit(WRITE_RATE_LIMIT)
async def rename_alias(alias: str, payload: AliasRename, request: Request, user: User = Depends(require_write)):
    """Rename an active alias; the old alias keeps resolving."""
    ns = tenant_namespace(user, payload.namespace)
    try:
        rec = get_identity_registry().rename_alias(ns, alias, payload.new_display_alias, payload.title)
    except _HANDLED as exc:
        raise _http_error(exc) from exc
    return _public(rec.to_dict(), payload.namespace)


@router.get("/aliases/resolve/{namespace}/{alias}")
@limiter.limit(READ_RATE_LIMIT)
async def resolve_alias(namespace: str, alias: str, request: Request, user: User = Depends(get_current_active_user)):
    """Resolve a current or retired alias to its object."""
    try:
        res = get_identity_registry().resolve(tenant_namespace(user, namespace), alias)
    except _HANDLED as exc:
        raise _http_error(exc) from exc
    return {
        "object_id": res.object_id,
        "alias": res.record.alias,
        "current_alias": res.current.alias,
        "via_previous_alias": res.via_previous_alias,
    }


@router.post("/assets", status_code=201)
@limiter.limit(WRITE_RATE_LIMIT)
async def create_asset(payload: AssetCreate, request: Request, user: User = Depends(require_write)):
    """Register an asset in the unresolved state."""
    ns = tenant_namespace(user, payload.namespace)
    try:
        spec = AssetSpec(
            asset_type=payload.asset_type,
            title=payload.title,
            object_id=payload.object_id,
            owner=payload.owner,
            review_date=payload.review_date,
            classification=StateClassification.from_dict(payload.classification),
        )
        record = get_asset_registry().create_asset(ns, spec, user.username)
    except _HANDLED as exc:
        raise _http_error(exc) from exc
    return _public(record.to_dict(), payload.namespace)


@router.post("/assets/{asset_id}/events", status_code=201)
@limiter.limit(WRITE_RATE_LIMIT)
async def append_asset_event(
    asset_id: str, payload: AssetEventCreate, request: Request, user: User = Depends(require_write)
):
    """Append a disposition event, subject to transition rules and evidence gates."""
    ns = tenant_namespace(user, payload.namespace)
    try:
        change = AssetChange(
            event=payload.event,
            expected_revision=payload.expected_revision,
            evidence=tuple(Evidence.from_dict(e) for e in payload.evidence),
            superseded_by=payload.superseded_by,
            review_date=payload.review_date,
            note=payload.note,
        )
        record = get_asset_registry().record_event(ns, asset_id, change, user.username)
    except (KeyError, *_HANDLED) as exc:
        raise _http_error(exc) from exc
    logger.info("continuity asset event appended (event=%s)", payload.event.value)
    return _public(record.to_dict(), payload.namespace)


@router.get("/assets")
@limiter.limit(READ_RATE_LIMIT)
async def list_assets(
    namespace: str,
    request: Request,
    object_id: Optional[str] = None,
    disposition: Optional[Disposition] = None,
    user: User = Depends(get_current_active_user),
):
    """List assets in the caller's namespace."""
    try:
        wanted = [disposition] if disposition else None
        records = get_asset_registry().list_assets(tenant_namespace(user, namespace), object_id, wanted)
    except _HANDLED as exc:
        raise _http_error(exc) from exc
    return {"assets": [_public(r.to_dict(), namespace) for r in records], "count": len(records)}


@router.get("/assets/{asset_id}")
@limiter.limit(READ_RATE_LIMIT)
async def get_asset(asset_id: str, namespace: str, request: Request, user: User = Depends(get_current_active_user)):
    """Return one asset from the caller's namespace."""
    try:
        record = get_asset_registry().get(tenant_namespace(user, namespace), asset_id)
    except _HANDLED as exc:
        raise _http_error(exc) from exc
    return _public(record.to_dict(), namespace)


# Checkpoint and restore routes (issue #1374, phase 6) share this router's prefix and guards.
from .commands_api import commands_router  # noqa: E402
from .policy_api import policy_router  # noqa: E402
from .relay_api import relay_router  # noqa: E402
from .restore_api import restore_router  # noqa: E402

router.include_router(restore_router)
router.include_router(policy_router)
router.include_router(commands_router)
router.include_router(relay_router)
