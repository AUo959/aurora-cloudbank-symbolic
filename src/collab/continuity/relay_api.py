"""HTTP route for manual offline relay plans over stored checkpoints (issue #1379, phase 2).

Phase 1 built the relay declaration validator and ``plan_offline_transfer``, which
writes nothing. This phase lets a caller run that planner against one of their own
stored checkpoints, and makes the plan auditable:

- A relay field of the wrong type is refused with 422 (``RLY-S001``) before the planner runs.
- The caller is both relay parties. A declaration whose source or destination
  tenant is not the caller's namespace, or whose source or destination user is not
  the caller, is refused before anything is read (cross-tenant and cross-user
  transfer fail closed).
- Relay is a policy operation of its own (#1380): the caller's stored ``relay``
  decision for the checkpoint is re-evaluated now with ``require_allowed`` (403
  with the problem codes otherwise). The policy always requires confirmation for
  a relay.
- The planner then validates the declaration, verifies the package against the
  relay source before staging anything, and lists staged, excluded and conflicting
  items with custody events. Checkpoint artifacts name roles, not scopes, so a role
  is read as the artifact's scope.
- Every plan that reaches the planner is stored with its custody events and the
  policy decision, whatever its outcome, and can be read back by the same tenant.
  A plan that is not ``staged_for_review`` is answered with 409 and its problem codes.

Nothing is transferred: ``transfer_performed`` stays False, no network, workflow,
webhook, peer or schedule is touched, and nothing is promoted into canon.
"""

from __future__ import annotations

import logging
import sqlite3
from typing import Annotated, Any, Dict, List, Mapping

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field

from src.middleware.fastapi_security import limiter
from src.security.oauth2 import User, get_current_active_user

from .api import NAMESPACE_PATTERN, READ_RATE_LIMIT, WRITE_RATE_LIMIT, require_write, tenant_for
from .checkpoint import read_checkpoint
from .commands_api import get_command_store
from .ids import utc_now
from .policy_api import require_allowed
from .policy_decision import Operation
from .relay_transfer import plan_offline_transfer
from .restore_api import checkpoint_dir

logger = logging.getLogger(__name__)

relay_router = APIRouter(prefix="/relays")
ID_PATTERN = r"^[0-9a-f-]{36}$"
PLAN_RESPONSES: Dict[int | str, Dict[str, Any]] = {
    403: {"description": "The caller is not both relay parties, or the relay decision does not allow it now"},
    404: {"description": "No such checkpoint (or plan) for this tenant"},
    409: {"description": "The plan was stored but is not staged for review (declaration, integrity or interruption)"},
    422: {"description": "A relay field has the wrong type (RLY-S001); nothing was recorded"},
    503: {"description": "The plan could not be stored; nothing was recorded"},
}
PARTY_FIELDS = (
    ("source_tenant", "namespace", "RLY-A004"),
    ("destination_tenant", "namespace", "RLY-A004"),
    ("source_user", "user", "RLY-A006"),
    ("destination_user", "user", "RLY-A006"),
)

# Declared shapes of the relay fields the validator and planner read. Missing fields are the validator's to report
# (with RLY codes); a field of the wrong type is refused here with 422, before the planner runs.
FIELD_TYPES: Dict[str, Any] = {
    **dict.fromkeys(
        (
            "relay_id",
            "relay_version",
            "direction",
            "transport",
            "activation",
            "semantics",
            "conflict_policy",
            "lifecycle_state",
            "revocation_status",
            "audit_destination",
            "interruption",
            "source_tenant",
            "destination_tenant",
            "source_user",
            "destination_user",
        ),
        str,
    ),
    "enabled": bool,
    **dict.fromkeys(("destinations", "approved_scopes", "excluded_scopes", "side_effects"), list),
    **dict.fromkeys(
        (
            "source",
            "authentication",
            "encryption",
            "trust",
            "consent",
            "authorization",
            "source_classification",
            "destination_classification",
        ),
        dict,
    ),
}
LIST_ITEM_FIELDS = ("destinations", "approved_scopes", "excluded_scopes", "side_effects")
REF_FIELDS = ("authentication", "encryption", "trust", "consent", "authorization")
STRING_VALUED_FIELDS = ("source", "source_classification", "destination_classification")


class OfflinePlanRequest(BaseModel):
    """Plan a manual offline relay of one stored checkpoint."""

    namespace: str = Field(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)
    checkpoint_id: str = Field(pattern=ID_PATTERN)
    decision_id: str = Field(pattern=ID_PATTERN)
    relay: Dict[str, Any] = Field(max_length=40)
    destination_checksums: Dict[str, str] = Field(default_factory=dict, max_length=64)


def _check_parties(relay: Mapping[str, Any], namespace: str, username: str) -> None:
    """Refuse a declaration unless the caller's namespace and user are both its source and its destination."""
    expected = {"namespace": namespace, "user": username}
    wrong = [(name, code) for name, kind, code in PARTY_FIELDS if relay.get(name) != expected[kind]]
    if wrong:
        detail = {"problems": sorted({code for _, code in wrong}), "fields": [name for name, _ in wrong]}
        raise HTTPException(status_code=403, detail=detail)


def _all_strings(values) -> bool:
    """Return True when every value is a string."""
    return all(isinstance(value, str) for value in values)


def _wrong_top_level(relay: Mapping[str, Any]) -> List[str]:
    """Return the fields present with a type other than the declared one."""
    return [name for name, kind in FIELD_TYPES.items() if name in relay and not isinstance(relay[name], kind)]


def _ref_values(ref: Mapping[str, Any]) -> List[Any]:
    """Return a reference's ref and expiry values, where present."""
    return [ref[key] for key in ("ref", "expires_at") if key in ref]


def _wrong_contents(present: Mapping[str, Any]) -> List[str]:
    """Return the list and mapping fields whose items or values are not strings."""
    checks = [(LIST_ITEM_FIELDS, list), (STRING_VALUED_FIELDS, lambda v: list(v.values())), (REF_FIELDS, _ref_values)]
    return [
        name
        for names, values in checks
        for name in names
        if name in present and not _all_strings(values(present[name]))
    ]


def _malformed(relay: Mapping[str, Any]) -> List[str]:
    """Return the relay fields whose type, or whose items' or values' type, is not the declared one."""
    wrong = _wrong_top_level(relay)
    present = {
        name: relay[name] for name in FIELD_TYPES if name not in wrong and isinstance(relay.get(name), (list, dict))
    }
    return sorted(set(wrong + _wrong_contents(present)))


def _check_shape(relay: Mapping[str, Any]) -> None:
    """Refuse a declaration with a field of the wrong type before the planner reads it."""
    wrong = _malformed(relay)
    if wrong:
        raise HTTPException(status_code=422, detail={"problems": ["RLY-S001"], "fields": wrong})


def _plan(relay: Mapping[str, Any], manifest: Mapping[str, Any], directory, checksums: Mapping[str, str]):
    """Run the offline planner; a malformed nested value is refused with 422 and nothing is stored."""
    try:
        return plan_offline_transfer(
            relay, manifest, utc_now(), root=directory, destination_checksums=checksums, scope_from_role=True
        )
    except (TypeError, AttributeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail={"problems": ["RLY-S001"]}) from exc


def _load(tenant: str, checkpoint_id: str):
    """Return the stored checkpoint's directory and manifest, or raise 404/409."""
    directory = checkpoint_dir(tenant, checkpoint_id)
    try:
        loaded = read_checkpoint(directory)
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=409, detail="Checkpoint cannot be read") from exc
    if loaded is None:
        raise HTTPException(status_code=404, detail="Checkpoint not found")
    return directory, loaded["manifest"]


def _store(tenant: str, actor: str, plan: Dict[str, Any]) -> None:
    """Record the plan with its custody events; a storage failure records nothing and is retryable."""
    try:
        get_command_store().record_relay_plan(tenant, actor, plan)
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail="Relay plan could not be stored") from exc


@relay_router.post("/offline-plans", status_code=201, responses=PLAN_RESPONSES)
@limiter.limit(WRITE_RATE_LIMIT)
async def plan_offline_relay(payload: OfflinePlanRequest, request: Request, user: User = Depends(require_write)):
    """Plan a manual offline relay of one of the caller's checkpoints under a current relay decision."""
    tenant = tenant_for(user.username, payload.namespace)
    _check_shape(payload.relay)
    _check_parties(payload.relay, payload.namespace, user.username)
    directory, manifest = _load(tenant, payload.checkpoint_id)
    decision_id, _ = require_allowed(
        tenant, user.username, payload.namespace, payload.decision_id, Operation.RELAY, payload.checkpoint_id
    )
    receipt = _plan(payload.relay, manifest, directory, payload.destination_checksums)
    plan = {
        **receipt,
        "plan_id": receipt["receipt_id"],
        "checkpoint_id": payload.checkpoint_id,
        "policy_decision_id": decision_id,
        "namespace": payload.namespace,
    }
    _store(tenant, user.username, plan)
    logger.info("continuity offline relay plan %s status %s", plan["plan_id"], plan["status"])
    if plan["status"] != "staged_for_review":
        codes = sorted({p["code"] for p in plan["problems"]})
        raise HTTPException(
            status_code=409, detail={"plan_id": plan["plan_id"], "status": plan["status"], "problems": codes}
        )
    return plan


@relay_router.get("/offline-plans/{plan_id}", responses=PLAN_RESPONSES)
@limiter.limit(READ_RATE_LIMIT)
async def get_offline_plan(
    plan_id: Annotated[str, Path(pattern=ID_PATTERN)],
    namespace: Annotated[str, Query(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)],
    request: Request,
    user: User = Depends(get_current_active_user),
):
    """Return one of the caller's stored relay plans."""
    plan = get_command_store().relay_plan(tenant_for(user.username, namespace), plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Relay plan not found")
    return plan
