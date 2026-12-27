"""API routes need a real login, except the ones listed here as open on purpose."""

import subprocess
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from api import aurora_api
from src.aurora.ethics import EthicsVerdict
from src.middleware.fastapi_security import generate_csrf_token
from src.security.oauth2 import OAuth2Handler, get_current_user

pytestmark = [pytest.mark.security, pytest.mark.api]

SESSION = "tester-session"
NODE = {"hostname": "node-1", "port": 8080, "region": "us-east-1", "capacity": 10, "version": "2.0.0"}
WRITES = [
    ("POST", "/geometric/vector"),
    ("POST", "/geometric/mult"),
    ("POST", "/sonnet4/enable"),
    ("POST", "/agent/execute"),
    ("POST", "/agent/session"),
    ("POST", "/agent/gemini/execute"),
    ("POST", "/api/thread-bridge/handshake"),
    ("POST", "/api/thread-bridge/validate"),
    ("POST", "/api/thread-bridge/transfer"),
    ("POST", "/api/v2/nodes/register"),
    ("DELETE", "/api/v2/nodes/{node_id}"),
    ("POST", "/api/v2/consensus/elect"),
    ("POST", "/api/v2/repos/register"),
    ("POST", "/api/v2/repos/{repo_id}/sync"),
    ("POST", "/api/v2/bridges/cross-repo"),
    ("POST", "/api/v2/bridges/{bridge_id}/handshake"),
    ("POST", "/api/v2/drift/predict"),
    ("POST", "/api/v2/drift/observe"),
    ("POST", "/api/v2/corrections/apply"),
    ("POST", "/api/v2/layers/bridge"),
    ("POST", "/api/v2/layers/{bridge_id}/handshake"),
    ("POST", "/api/v2/layers/validate"),
    ("POST", "/api/v2/layers/cascade-validate"),
]
ADMIN_WRITES = [("POST", "/admin/patchweaver/apply"), ("POST", "/admin/patchweaver/verify")]
ADMIN_READS = [("GET", "/admin/patchweaver/history")]
PROTECTED_PREFIXES = ("/geometric/", "/sonnet4/", "/agent/", "/api/thread-bridge/", "/api/v2/", "/admin/")
BAD_LOGINS = ["nothing", "csrf only", "csrf as bearer", "garbage", "expired", "refresh token"]


@pytest.fixture(name="api")
def _api(monkeypatch):
    monkeypatch.setattr(aurora_api.limiter, "enabled", False, raising=False)
    return TestClient(aurora_api.app)


def _headers(role="relay_operator", csrf=True, session=SESSION, **token_options):
    token = OAuth2Handler.create_access_token({"sub": "tester", "role": role}, **token_options)
    headers = {"Authorization": f"Bearer {token}"}
    if csrf:
        headers["X-CSRF-Token"] = generate_csrf_token(session)
    return headers


def _bad_headers(case):
    csrf = generate_csrf_token(SESSION)
    refresh = OAuth2Handler.create_refresh_token({"sub": "tester", "role": "admin"})
    return {
        "nothing": {},
        "csrf only": {"X-CSRF-Token": csrf},
        "csrf as bearer": {"Authorization": f"Bearer {csrf}", "X-CSRF-Token": csrf},
        "garbage": {"Authorization": "Bearer not-a-token", "X-CSRF-Token": csrf},
        "expired": _headers(expires_delta=timedelta(minutes=-1)),
        "refresh token": {"Authorization": f"Bearer {refresh}", "X-CSRF-Token": csrf},
    }[case]


def _url(path):
    return path.replace("{", "").replace("}", "")


def test_every_route_in_these_groups_is_covered():
    """A new state-changing route under these prefixes must be added to the lists here."""
    found = {
        (method, route.path)
        for route in aurora_api.app.routes
        for method in getattr(route, "methods", None) or ()
        if route.path.startswith(PROTECTED_PREFIXES)
        and (method in {"POST", "PUT", "PATCH", "DELETE"} or route.path.startswith("/admin/"))
    }
    assert found == set(WRITES + ADMIN_WRITES + ADMIN_READS)


@pytest.mark.parametrize("case", BAD_LOGINS)
def test_no_valid_login_is_refused_everywhere(api, case):
    """Refuse the call before the route runs."""
    for method, path in WRITES + ADMIN_WRITES + ADMIN_READS:
        response = api.request(method, _url(path), headers=_bad_headers(case))
        assert response.status_code in ((401, 403) if case == "nothing" else (401,)), (method, path)


@pytest.mark.parametrize("method,path", WRITES)
def test_state_changes_need_csrf_and_a_writing_role(api, method, path):
    """Refuse observers and requests without a CSRF token."""
    assert api.request(method, _url(path), headers=_headers(csrf=False)).status_code == 403
    assert api.request(method, _url(path), headers=_headers(role="observer")).status_code == 403


@pytest.mark.parametrize("method,path", ADMIN_WRITES + ADMIN_READS)
def test_admin_routes_refuse_other_roles(api, method, path):
    """An operator may write elsewhere but not here."""
    for role in ("observer", "relay_operator"):
        assert api.request(method, path, headers=_headers(role=role)).status_code == 403


def _register_node(api):
    created = api.post("/api/v2/nodes/register", json=NODE, headers=_headers())
    assert created.status_code == 200, created.text
    return created.json()["node"]["node_id"]


def _gate(monkeypatch, allowed):
    verdict = EthicsVerdict(allowed=allowed, score=float(allowed), reason="test", engine="test")
    gate = SimpleNamespace(evaluate=AsyncMock(return_value=verdict))
    monkeypatch.setattr(aurora_api, "ETHICS_GATE_AVAILABLE", True)
    monkeypatch.setattr(aurora_api, "ethics_gate", gate)
    return gate


def test_an_operator_can_register_and_remove_a_node(api, monkeypatch):
    """The documented call works, and the ethics gate is told who asked."""
    gate = _gate(monkeypatch, allowed=True)
    node_id = _register_node(api)
    assert api.delete(f"/api/v2/nodes/{node_id}", headers=_headers()).status_code == 200
    assert gate.evaluate.await_args.args[1]["agent_id"] == "tester"


def test_a_node_stays_when_the_ethics_gate_refuses(api, monkeypatch):
    """A refusal stops the deletion instead of being logged and ignored."""
    _gate(monkeypatch, allowed=False)
    node_id = _register_node(api)
    assert api.delete(f"/api/v2/nodes/{node_id}", headers=_headers()).status_code == 403
    assert api.get(f"/api/v2/nodes/{node_id}/health", headers=_headers()).status_code == 200


def test_every_route_accepts_an_operator(api, monkeypatch):
    """No route refuses a valid login; an empty body may still be rejected as invalid."""
    _gate(monkeypatch, allowed=True)
    for method, path in WRITES:
        status = api.request(method, _url(path), headers=_headers()).status_code
        assert status not in (401, 403), (method, path)


def test_agent_calls_keep_the_csrf_token_bound_to_the_session(api):
    """A CSRF token issued for one session cannot act on another."""
    body = {"tool_name": "system_status", "parameters": {}, "session_id": "session-a"}
    assert api.post("/agent/execute", json=body, headers=_headers(session="session-b")).status_code == 403
    assert api.post("/agent/execute", json=body, headers=_headers(session="session-a")).status_code == 200


def test_registering_a_repository_answers_with_its_status(api, tmp_path):
    """The route read a field that does not exist and answered 500."""
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "start"], check=True)
    body = {"repo_id": "example", "repo_path": str(tmp_path), "branch": "main"}
    response = api.post("/api/v2/repos/register", json=body, headers=_headers())
    assert response.status_code == 200, response.text
    assert response.json()["repository"]["status"] == "synced"


OPEN_ON_PURPOSE = {
    ("POST", "/api/auth/token"),  # the login itself
    ("POST", "/api/auth/refresh"),  # renews a login with a refresh token
    ("POST", "/subroutines/register"),  # these three check their own API key
    ("POST", "/subroutines/execute"),
    ("PUT", "/subroutines/status/{subroutine_id}"),
}


def _all_routes():
    """List every HTTP route, including those of included routers."""
    for route in aurora_api.app.routes:
        nested = getattr(route, "effective_route_contexts", None)
        yield from nested() if nested else [route]


def _depends_on_a_login(dependant):
    return dependant.call is get_current_user or any(map(_depends_on_a_login, dependant.dependencies))


def _routes_without_a_login(methods):
    """Return how many routes take these methods, and which of them need no login."""
    found = [
        (method, route.path, route.dependant)
        for route in _all_routes()
        if getattr(route, "dependant", None)
        for method in methods & set(getattr(route, "methods", None) or ())
    ]
    return len(found), {(method, path) for method, path, dependant in found if not _depends_on_a_login(dependant)}


def test_every_state_changing_route_in_the_app_needs_a_login():
    """A new route that takes POST, PUT, PATCH or DELETE needs a login or a reason in the list above."""
    total, without = _routes_without_a_login({"POST", "PUT", "PATCH", "DELETE"})
    assert total > 100
    assert without <= OPEN_ON_PURPOSE


OPEN_READS = {
    # Probes: load balancers, containers and uptime checks have no login. They return a status and counts.
    "/live",
    "/ready",
    "/health",
    "/api/health",
    "/api/aurora/health/l1",
    "/api/drift/health",
    "/api/l1-relay-agents/health",
    "/api/l2-agents/health",
    "/api/sensors/health/status",
    "/api/sensors/health/performance",
    "/api/synergy/health",
    "/checkpoint/health",
    "/data/health",
    "/gumas/health",
    "/hr_system/health",
    "/ledger/health",
    "/memory/health",
    "/playground/health",
    "/qgia/health",
    "/rd/health",
    "/sentinel/health",
    "/simulate/health",
    "/subroutines/health",
    "/synergy/health",
    # Prometheus scrapes these without a login.
    "/metrics",
    "/api/drift/metrics",
    "/playground/metrics",
    # Needed before a login exists.
    "/api/csrf-token",
    # Fixed descriptions of the API that hold no stored data.
    "/agent/tools",
    "/agent/gemini/tools",
    "/api/ai/models",
    "/api/cask/specs/risk",
    "/api/cask/specs/technical",
    "/api/cask/specs/vs-sota",
    "/api/cask/topology",
    "/api/coordination/event-types",
    "/api/performance-budgets",
    "/data/pii-types",
    "/data/regions",
    "/data/strategies",
    "/gumas/categories",
    "/gumas/severities",
    "/qgia/scenarios/examples",
    "/simulate/backends",
    # The web pages load these without a sign-in: the frontend's front page, the Synergy Dashboard and the console.
    "/api/system/metrics",
    "/api/synergy/components",
    "/api/synergy/interactions",
    "/api/synergy/metrics",
    "/api/synergy/synergy-scores",
    "/api/synergy/topology",
    # The unguessable code in a share link is the permission.
    "/playground/share/{short_code}",
}


def test_every_read_only_route_in_the_app_needs_a_login():
    """A new GET route needs a login or a reason in the list above, and the list holds no stale entry."""
    total, without = _routes_without_a_login({"GET"})
    assert total > 150
    assert {path for _, path in without} == OPEN_READS


@pytest.mark.parametrize("case", BAD_LOGINS)
def test_reading_stored_data_without_a_valid_login_is_refused(api, case):
    """Refuse the read before the route runs; one route from each kind of change."""
    for path in ("/checkpoint", "/sentinel/alerts", "/api/sensors/internal/biometrics", "/api/v2/nodes"):
        assert api.get(path, headers=_bad_headers(case)).status_code in ((401, 403) if case == "nothing" else (401,))


def test_an_observer_can_read_stored_data_without_a_csrf_token(api):
    """Reading needs only the login."""
    for path in ("/checkpoint", "/sentinel/alerts", "/api/sensors/fusion/resonance", "/api/v2/nodes"):
        assert api.get(path, headers=_headers(role="observer", csrf=False)).status_code == 200, path
