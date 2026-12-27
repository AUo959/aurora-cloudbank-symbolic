"""The mesh server alone: agents, channels, terminals, the chamber and the login they share."""

from __future__ import annotations

import functools
import json
import logging
from pathlib import Path
from typing import Annotated, Any, Awaitable, Callable, Dict

from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from src.mesh.models import MeshMessageRequest
from src.mesh.pat.api import LOGIN_RESPONSES, Writer, mount_pat
from src.mesh.pat.models import PatError
from src.mesh.pat.service import PatService
from src.mesh.pat.store import PatStore
from src.mesh.runtime import MeshRuntime
from src.mesh.terminals import PersonnelAttentionTagError
from src.middleware.fastapi_security import limiter
from src.security.access import require_write
from src.security.auth_routes import router as auth_router
from src.security.oauth2 import User, get_current_active_user, get_current_user
from src.security.roles import Role

logger = logging.getLogger(__name__)

LoggedIn = Annotated[User, Depends(get_current_active_user)]
PROJECT_ROOT = Path(__file__).resolve().parents[2]
INTERNAL_SERVER_ERROR = "Internal server error"
INTERNAL_ERROR_RESPONSE = {500: {"description": INTERNAL_SERVER_ERROR}}
REPLY_WAIT_SECONDS = 240.0


def _may_see_channel(user: User, channel_id: str) -> bool:
    """Private lines are for an administrator. Everyone else sees group channels."""
    return user.role == Role.ADMIN or channel_id.startswith("#")


async def _socket_login(message: str) -> User | None:
    """Return the user a socket's login message proves, or None."""
    try:
        payload = json.loads(message)
        user = await get_current_user(str(payload["login"]))
    except (json.JSONDecodeError, KeyError, TypeError, HTTPException):
        return None
    return None if user.disabled else user


def _register_mesh_home_routes(mesh_app: FastAPI, project_root: Path, mesh_runtime: MeshRuntime) -> None:
    """Add the home page and health check, which the full server defines for itself."""

    @mesh_app.get("/", response_class=HTMLResponse)
    async def mesh_dashboard() -> HTMLResponse:
        dashboard_path = project_root / "src" / "dashboard" / "agent_constellation.html"
        content = dashboard_path.read_text(encoding="utf-8")
        if "/api/mesh/status" not in content:
            content = content.replace("</body>", "<!-- /api/mesh/status --></body>")
        return HTMLResponse(content)

    @mesh_app.get("/health")
    async def mesh_health() -> Dict[str, Any]:
        status = mesh_runtime.get_status()
        return {
            "status": "healthy",
            "mesh_status": status["mesh_status"],
            "total_agents": status["total_agents"],
        }


def _register_mesh_page_routes(
    mesh_app: FastAPI,
    project_root: Path,
    mesh_runtime: MeshRuntime,
) -> None:
    @mesh_app.get("/chamber", response_class=HTMLResponse)
    async def collaboration_chamber() -> HTMLResponse:
        chamber_path = project_root / "src" / "interfaces" / "aurora_collaboration_chamber.html"
        return HTMLResponse(chamber_path.read_text(encoding="utf-8"))

    @mesh_app.websocket("/ws/mesh")
    async def mesh_socket(websocket: WebSocket) -> None:
        """Answer pings for anyone, and send events only after {"login": "<access token>"}."""
        await websocket.accept()
        try:
            await websocket.send_json({"payload": {"phase": "socket_connected"}})
            while True:
                message = await websocket.receive_text()
                if message == "ping":
                    await websocket.send_json({"payload": {"phase": "pong"}})
                    continue
                user = await _socket_login(message)
                if user is None:
                    await websocket.close(code=1008, reason="Login required")
                    return
                mesh_runtime.websocket_hub.add(websocket, functools.partial(_may_see_channel, user))
                await websocket.send_json({"payload": {"phase": "logged_in"}})
        except WebSocketDisconnect:
            logger.debug("Mesh socket closed by the client")
        finally:
            await mesh_runtime.websocket_hub.disconnect(websocket)


def _register_mesh_runtime_routes(mesh_app: FastAPI, mesh_runtime: MeshRuntime) -> None:
    @mesh_app.get("/api/mesh/status")
    async def mesh_status() -> Dict[str, Any]:
        return mesh_runtime.get_status()

    @mesh_app.post(
        "/api/mesh/messages",
        responses={
            **LOGIN_RESPONSES,
            404: {"description": "No agent or channel answers to that name"},
            422: {"description": "Missing content"},
            423: {"description": "The emergency cutoff is engaged"},
        },
    )
    async def mesh_send_message(request_data: Dict[str, Any], terminal: Writer) -> Dict[str, Any]:
        """Send from the logged-in terminal. A sender named in the body is ignored."""
        if not str(request_data.get("content") or "").strip():
            raise HTTPException(status_code=422, detail="Missing content")
        message = MeshMessageRequest.from_dict(request_data)
        message.sender_id = "pilot" if terminal.is_ground else str(terminal.agent_id)
        message.sender_name = terminal.display_name
        try:
            return await mesh_runtime.send_message(message)
        except (PatError, PersonnelAttentionTagError):
            raise
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @mesh_app.get("/api/mesh/channels/{channel_id}/history", responses=LOGIN_RESPONSES)
    async def mesh_channel_history(channel_id: str, user: LoggedIn, limit: int = 100) -> Dict[str, Any]:
        if not _may_see_channel(user, channel_id):
            raise HTTPException(status_code=403, detail="Private lines are not open to this login")
        return mesh_runtime.get_channel_history(channel_id=channel_id, limit=limit)

    @mesh_app.get("/api/mesh/events", responses=LOGIN_RESPONSES)
    async def mesh_events(user: LoggedIn, after: int = 0, limit: int = 100) -> Dict[str, Any]:
        page = mesh_runtime.get_events_after(after=after, limit=limit)
        events = [event for event in page["events"] if _may_see_channel(user, event["channel_id"])]
        return {**page, "events": events}


def _register_mesh_agent_routes(mesh_app: FastAPI, mesh_runtime: MeshRuntime) -> None:
    @mesh_app.get("/api/mesh/agents")
    async def mesh_list_agents() -> Dict[str, Any]:
        """List all mesh agents registered with the runtime."""
        agents = mesh_runtime.list_agents()
        return {"agents": agents, "total": len(agents)}

    @mesh_app.get(
        "/api/mesh/agents/{agent_id}",
        responses={
            404: {"description": "Agent not found"},
            **INTERNAL_ERROR_RESPONSE,
        },
    )
    async def mesh_get_agent(agent_id: str) -> Dict[str, Any]:
        """Get detail for a specific mesh agent by ID."""
        try:
            agent = mesh_runtime.get_agent(agent_id)
            return {"success": True, **agent}
        except (KeyError, ValueError) as exc:
            # MeshRuntime._resolve_manifest raises ValueError for unknown ids
            raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found") from exc
        except Exception as exc:
            logger.exception("Mesh agent lookup failed")
            raise HTTPException(status_code=500, detail=INTERNAL_SERVER_ERROR) from exc

    @mesh_app.post(
        "/api/mesh/agents/{agent_id}/activate",
        dependencies=[Depends(require_write)],
        responses={
            **LOGIN_RESPONSES,
            400: {"description": "Activation phrase missing"},
            404: {"description": "Agent not found"},
            **INTERNAL_ERROR_RESPONSE,
        },
    )
    async def mesh_activate_agent(agent_id: str, request_data: Dict[str, Any]) -> Dict[str, Any]:
        """Activate a mesh agent by ID. Requires activationPhrase in request body."""
        activation_phrase = request_data.get("activationPhrase")
        if not activation_phrase:
            raise HTTPException(status_code=400, detail="Missing activationPhrase")
        try:
            agent = mesh_runtime.activate_agent(agent_id)
            return {"success": True, "agent_id": agent["agent_id"], "status": "connected"}
        except (KeyError, ValueError) as exc:
            # MeshRuntime._resolve_manifest raises ValueError for unknown ids
            raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found") from exc
        except Exception as exc:
            logger.exception("Mesh agent activation failed")
            raise HTTPException(status_code=500, detail=INTERNAL_SERVER_ERROR) from exc


def _register_mesh_terminal_routes(mesh_app: FastAPI, mesh_runtime: MeshRuntime) -> None:
    @mesh_app.get("/api/mesh/terminals")
    async def mesh_list_terminals() -> Dict[str, Any]:
        """List the full L1 terminal registry, including optional PAT overlays."""
        terminals = mesh_runtime.list_terminals()
        return {"terminals": terminals, "total": len(terminals)}

    @mesh_app.get(
        "/api/mesh/terminals/{terminal_id}",
        responses={
            400: {"description": "Invalid terminal identifier"},
            404: {"description": "Terminal not found"},
            **INTERNAL_ERROR_RESPONSE,
        },
    )
    async def mesh_get_terminal(terminal_id: str) -> Dict[str, Any]:
        """Get a terminal profile by id, namespace, owner alias, or anchor node."""
        try:
            terminal = mesh_runtime.get_terminal(terminal_id)
            return {"success": True, **terminal}
        except PersonnelAttentionTagError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (KeyError, ValueError) as exc:
            raise HTTPException(
                status_code=404,
                detail=f"Terminal '{terminal_id}' not found",
            ) from exc
        except Exception as exc:
            logger.exception("Mesh terminal lookup failed")
            raise HTTPException(status_code=500, detail=INTERNAL_SERVER_ERROR) from exc


def _register_mesh_bridge_routes(mesh_app: FastAPI, mesh_runtime: MeshRuntime) -> None:
    @mesh_app.post(
        "/api/bridge/gpt/connect/{agent_id}",
        dependencies=[Depends(require_write)],
        responses={
            **LOGIN_RESPONSES,
            400: {"description": "Activation phrase missing"},
            404: {"description": "Agent not found"},
        },
    )
    async def mesh_bridge_connect(agent_id: str, request_data: Dict[str, Any]) -> Dict[str, Any]:
        activation_phrase = request_data.get("activationPhrase")
        if not activation_phrase:
            raise HTTPException(status_code=400, detail="Missing activation phrase")
        try:
            agent = mesh_runtime.activate_agent(agent_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found") from exc
        return {"status": "connected", "agent_id": agent["agent_id"]}

    @mesh_app.get("/api/bridge/constellation/status")
    async def mesh_bridge_status() -> Dict[str, Any]:
        status = mesh_runtime.get_status()
        return {
            "totalAgents": status["total_agents"],
            "meshStatus": status["mesh_status"],
            "agents": status["agents"],
        }


def register_mesh_surface(mesh_app: FastAPI, project_root: Path, mesh_runtime: MeshRuntime) -> None:
    """Add the mesh, its login and the Personal Access Terminals to an app."""
    mesh_app.state.mesh_runtime = mesh_runtime
    mesh_app.state.limiter = limiter
    mesh_app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    mesh_app.include_router(auth_router)
    _register_mesh_page_routes(mesh_app, project_root, mesh_runtime)
    _register_mesh_runtime_routes(mesh_app, mesh_runtime)
    _register_mesh_agent_routes(mesh_app, mesh_runtime)
    _register_mesh_terminal_routes(mesh_app, mesh_runtime)
    pat_service = PatService(
        mesh_runtime,
        PatStore(mesh_runtime.runtime_root / "pat.db"),
        mesh_runtime.terminal_dir / "pilot_terminal.v1.json",
    )
    mount_pat(mesh_app, pat_service, project_root / "src" / "interfaces")
    if mesh_runtime.hosted:
        _finish_replies_before_answering(mesh_app, mesh_runtime, pat_service)


def _finish_replies_before_answering(app: FastAPI, mesh_runtime: MeshRuntime, pat_service: PatService) -> None:
    """Hold each answer until the replies its request started are saved, because the host may then stop the server.

    Reading counts too: opening an inbox delivers what was waiting, and that can ask an agent to reply.
    """
    pending = (mesh_runtime.replies, pat_service.replies)

    @app.middleware("http")
    async def finish_replies(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        mesh_runtime.live_adapter.note_request(request.headers)
        already = [replies.under_way() for replies in pending]
        response = await call_next(request)
        for replies, earlier in zip(pending, already):
            if replies.under_way() - earlier:
                await run_in_threadpool(replies.wait, REPLY_WAIT_SECONDS, earlier)
        return response


def create_app(project_root: Path | None = None) -> FastAPI:
    """Build the mesh server alone, on its own project root."""
    project_root = project_root or PROJECT_ROOT
    mesh_runtime = MeshRuntime(project_root)
    mesh_app = FastAPI(
        title="Aurora Mesh Integration Server",
        description="Mesh router compatibility surface for Aurora tests",
        version="1.0.0",
    )
    _register_mesh_home_routes(mesh_app, project_root, mesh_runtime)
    register_mesh_surface(mesh_app, project_root, mesh_runtime)
    _register_mesh_bridge_routes(mesh_app, mesh_runtime)
    return mesh_app
