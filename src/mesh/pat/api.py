"""HTTP routes for Personal Access Terminals.

A login decides which terminal is speaking. No request body can name a sender.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from src.middleware.fastapi_security import CSRF_TOKEN_EXPIRY_SECONDS, generate_csrf_token
from src.security.access import require_admin, require_admin_write, require_write
from src.security.oauth2 import User, get_current_active_user
from src.security.roles import Role

from ..terminals import PersonnelAttentionTagError
from .models import (
    MAX_CONTENT,
    Availability,
    MessageKind,
    PatError,
    Priority,
    RequestClass,
    SendRequest,
    Terminal,
    TerminalPreferences,
)
from .service import PatService

NO_TERMINAL = "This login has no terminal"
LOGIN_RESPONSES: Dict[int | str, Dict[str, Any]] = {
    401: {"description": "Login required"},
    403: {"description": NO_TERMINAL + ", or the role or CSRF token is not accepted"},
}
Limit = Annotated[int, Query(ge=1, le=200)]


class ComposerBody(BaseModel):
    """What a terminal sends. There is deliberately no sender field."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_CONTENT)
    to: Optional[str] = Field(default=None, max_length=120)
    channel: Optional[str] = Field(default=None, max_length=120)
    kind: MessageKind = MessageKind.MESSAGE
    priority: Priority = Priority.P2
    request_class: RequestClass = RequestClass.QUESTION
    request_id: str = Field(default="", max_length=64, pattern="^[A-Za-z0-9_-]*$")
    ttl_seconds: Optional[int] = None
    via_aurora: bool = False


class PrivateGroupBody(BaseModel):
    """A named group and its initial terminal roster."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    members: List[str] = Field(min_length=2, max_length=100)


class ReplyBody(BaseModel):
    """An answer to one message."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_CONTENT)
    request_id: str = Field(default="", max_length=64, pattern="^[A-Za-z0-9_-]*$")


class ReasonBody(BaseModel):
    """A stated reason, which the record keeps."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=400)


class AvailabilityBody(BaseModel):
    """The owner's availability."""

    model_config = ConfigDict(extra="forbid")

    availability: Availability


def get_service(request: Request) -> PatService:
    """Return the service the running app was built with."""
    return request.app.state.pat_service


Service = Annotated[PatService, Depends(get_service)]


def terminal_for(service: PatService, user: User) -> Terminal:
    """Return the terminal a login may use, or refuse."""
    terminal = service.directory.for_login(user.username, user.role == Role.ADMIN)
    if terminal is None:
        raise HTTPException(status_code=403, detail=NO_TERMINAL)
    return terminal


def reading_terminal(service: Service, user: Annotated[User, Depends(get_current_active_user)]) -> Terminal:
    """Return the caller's terminal for a read."""
    return terminal_for(service, user)


def writing_terminal(service: Service, user: Annotated[User, Depends(require_write)]) -> Terminal:
    """Return the caller's terminal for a change."""
    return terminal_for(service, user)


Reader = Annotated[Terminal, Depends(reading_terminal)]
Writer = Annotated[Terminal, Depends(writing_terminal)]
Admin = Annotated[User, Depends(require_admin)]
AdminWriter = Annotated[User, Depends(require_admin_write)]

router = APIRouter(prefix="/api/pat", tags=["personal-access-terminals"], responses=LOGIN_RESPONSES)


@router.get("/me")
def my_terminal(
    service: Service, terminal: Reader, user: Annotated[User, Depends(get_current_active_user)]
) -> Dict[str, Any]:
    """Return the caller's terminal, settings, active line and the mesh's current controls."""
    line = service.active_line(terminal)
    return {
        "terminal_id": terminal.terminal_id,
        "display_name": terminal.display_name,
        "segment": terminal.segment,
        "role": terminal.role,
        "channels": service.directory.channels_for(terminal),
        "private_groups": service.store.private_groups_for(terminal.terminal_id),
        "availability": service.availability(terminal),
        "active_line": {"terminal_id": line.terminal_id, "display_name": line.display_name},
        "preferences": service.preferences(terminal).model_dump(),
        "controls": service.controls_view(),
        "can_control": user.role == Role.ADMIN,
    }


@router.get("/directory")
def directory(service: Service, _terminal: Reader) -> Dict[str, Any]:
    """List the terminals that can be reached."""
    return {"terminals": service.directory_view()}


@router.put("/me/availability")
def change_availability(body: AvailabilityBody, service: Service, terminal: Writer) -> Dict[str, str]:
    """Set Available, DND or Invisible."""
    return {"availability": service.set_availability(terminal, body.availability)}


@router.put("/me/preferences")
def change_preferences(body: TerminalPreferences, service: Service, terminal: Writer) -> Dict[str, Any]:
    """Save the owner's terminal design."""
    return service.set_preferences(terminal, body).model_dump()


@router.post("/private-groups")
def create_private_group(body: PrivateGroupBody, service: Service, terminal: Writer) -> Dict[str, Any]:
    """Create a private group with a fixed roster that includes the caller."""
    return service.create_private_group(terminal, body.name, body.members)


@router.post("/messages")
def send_message(body: ComposerBody, service: Service, terminal: Writer) -> Dict[str, Any]:
    """Send composer text. The answer says what is queued and delivered, not that anyone replied."""
    return {"messages": service.send(terminal, SendRequest(**body.model_dump(mode="json")))}


@router.get("/inbox")
def inbox(service: Service, terminal: Reader, after: int = 0, limit: Limit = 100) -> Dict[str, Any]:
    """Return what reached the terminal, newest first."""
    return {"items": service.inbox(terminal, after, limit)}


@router.get("/outbox")
def outbox(service: Service, terminal: Reader, limit: Limit = 50) -> Dict[str, Any]:
    """Return what the terminal sent, with delivery states."""
    return {"items": service.outbox(terminal, limit)}


@router.get("/digest")
def digest(service: Service, terminal: Reader) -> Dict[str, Any]:
    """Return open traffic in the order it needs attention."""
    return service.digest(terminal).to_dict()


@router.get("/channel")
def channel_feed(name: str, service: Service, terminal: Reader, limit: Limit = 100) -> Dict[str, List[Any]]:
    """Return a group channel's messages to a member."""
    return {"messages": service.channel_feed(terminal, name, limit)}


@router.get("/conversation")
def conversation(other: str, service: Service, terminal: Reader, limit: Limit = 100) -> Dict[str, List[Any]]:
    """Return the caller's direct line with one other terminal."""
    return {"messages": service.conversation(terminal, other, limit)}


@router.get("/memory-preview")
def memory_preview(service: Service, terminal: Reader) -> Dict[str, Any]:
    """Preview the caller's own threads."""
    return service.memory_preview(terminal)


@router.post("/messages/{message_id}/acknowledge")
def acknowledge(message_id: str, service: Service, terminal: Writer) -> Dict[str, Any]:
    """Mark a received message as seen."""
    return service.acknowledge(terminal, message_id)


@router.post("/messages/{message_id}/defer")
def defer(message_id: str, body: ReasonBody, service: Service, terminal: Writer) -> Dict[str, Any]:
    """Say a received message will be answered later."""
    return service.defer(terminal, message_id, body.reason)


@router.post("/messages/{message_id}/reply")
def reply(message_id: str, body: ReplyBody, service: Service, terminal: Writer) -> Dict[str, Any]:
    """Answer a received message."""
    return service.reply(terminal, message_id, body.text, body.request_id)


@router.get("/health")
def mesh_health(service: Service, _terminal: Reader) -> Dict[str, Any]:
    """Return measured delivery figures for the mesh."""
    return service.health()


@router.post("/control/cutoff")
def engage_cutoff(body: ReasonBody, service: Service, admin: AdminWriter) -> Dict[str, Any]:
    """Stop all mesh traffic."""
    service.engage_cutoff(admin.username, body.reason)
    return service.controls_view()


@router.post("/control/cutoff/release")
def release_cutoff(body: ReasonBody, service: Service, admin: AdminWriter) -> Dict[str, Any]:
    """Resume traffic and deliver what was held."""
    delivered = service.release_cutoff(admin.username, body.reason)
    return {**service.controls_view(), "delivered": delivered}


@router.post("/control/arbitration/{control_id}/resolve")
def resolve_arbitration(control_id: int, body: ReasonBody, service: Service, admin: AdminWriter) -> Dict[str, Any]:
    """Close an arbitration and lift its stillness."""
    delivered = service.resolve_arbitration(control_id, admin.username, body.reason)
    return {**service.controls_view(), "delivered": delivered}


@router.get("/audit")
def audit(service: Service, admin: Admin, limit: Limit = 100) -> Dict[str, Any]:
    """Return audit metadata, with private group records visible only to participating admins."""
    terminal = service.directory.for_login(admin.username, is_admin=True)
    return {"records": service.store.audit_records(limit, terminal_id=terminal.terminal_id if terminal else "")}


def _page(path: Path, media_type: str) -> Callable[[], FileResponse]:
    def serve() -> FileResponse:
        return FileResponse(path, media_type=media_type, headers={"Cache-Control": "no-cache"})

    return serve


def _refusal(_request: Request, exc: PatError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


def _attention_tag(_request: Request, exc: PersonnelAttentionTagError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


def _csrf_token() -> Dict[str, Any]:
    """Issue a CSRF token. A write also needs a login, so this alone allows nothing."""
    return {
        "csrf_token": generate_csrf_token("pat"),
        "header": "X-CSRF-Token",
        "expires_in_seconds": CSRF_TOKEN_EXPIRY_SECONDS,
    }


def mount_pat(app: FastAPI, service: PatService, interfaces: Path) -> None:
    """Add the terminal routes, its page and the refusal handlers to an app."""
    app.state.pat_service = service
    app.add_exception_handler(PatError, _refusal)  # type: ignore[arg-type]
    app.add_exception_handler(PersonnelAttentionTagError, _attention_tag)  # type: ignore[arg-type]
    app.include_router(router)
    app.get("/api/csrf-token", tags=["authentication"])(_csrf_token)
    app.get("/pat", include_in_schema=False)(_page(interfaces / "personal_access_terminal.html", "text/html"))
    app.get("/assets/pat.js", include_in_schema=False)(_page(interfaces / "pat.js", "text/javascript"))
    app.get("/assets/pat.css", include_in_schema=False)(_page(interfaces / "pat.css", "text/css"))
    app.get("/assets/mesh-login.js", include_in_schema=False)(_page(interfaces / "mesh-login.js", "text/javascript"))
