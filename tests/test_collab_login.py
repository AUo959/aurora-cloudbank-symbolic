"""Every /collab route needs a real login."""

from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.collab.api_routes import router
from src.middleware.fastapi_security import generate_csrf_token
from src.security.oauth2 import OAuth2Handler

pytestmark = [pytest.mark.security, pytest.mark.api]

EXPORT = {"repo_url": "https://github.com/example/repo", "agents": ["Aurora"]}
WRITES = [
    ("/collab/context/export", EXPORT, 200),
    ("/collab/context/import", {"capsule_data": {}}, 500),
    ("/collab/workflow/trigger", {"target_repo": "example/repo", "workflow_name": "ci.yml"}, 501),
    ("/collab/invite", EXPORT, 200),
    ("/collab/agents/sync", {}, 200),
]
READS = [
    ("GET", "/collab/status", None),
    ("GET", "/collab/drift/statistics", None),
    ("GET", "/collab/drift/events", None),
    ("POST", "/collab/drift/diff", {"before": {}, "after": {}}),
]


@pytest.fixture(name="api")
def _api():
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def _headers(role="relay_operator", csrf=True, **token_options):
    token = OAuth2Handler.create_access_token({"sub": "tester", "role": role}, **token_options)
    headers = {"Authorization": f"Bearer {token}"}
    if csrf:
        headers["X-CSRF-Token"] = generate_csrf_token("tester-session")
    return headers


def _bad_headers():
    csrf = generate_csrf_token("tester-session")
    refresh = OAuth2Handler.create_refresh_token({"sub": "tester", "role": "admin"})
    return {
        "nothing": {},
        "csrf only": {"X-CSRF-Token": csrf},
        "csrf as bearer": {"Authorization": f"Bearer {csrf}", "X-CSRF-Token": csrf},
        "garbage": {"Authorization": "Bearer not-a-token", "X-CSRF-Token": csrf},
        "expired": _headers(expires_delta=timedelta(minutes=-1)),
        "refresh token": {"Authorization": f"Bearer {refresh}", "X-CSRF-Token": csrf},
    }


def test_every_route_is_covered():
    """A new /collab route must be added to the lists here."""
    listed = {("POST", path) for path, _, _ in WRITES} | {(method, path) for method, path, _ in READS}
    assert {(method, route.path) for route in router.routes for method in route.methods} == listed


@pytest.mark.parametrize("case", ["nothing", "csrf only", "csrf as bearer", "garbage", "expired", "refresh token"])
def test_no_valid_login_is_refused_everywhere(api, case):
    """Answer 401 before the route runs or the body is validated."""
    requests = [("POST", path, body) for path, body, _ in WRITES] + READS
    for method, path, body in requests:
        response = api.request(method, path, json=body, headers=_bad_headers()[case])
        assert response.status_code == 401, (method, path)


@pytest.mark.parametrize("path,body,expected", WRITES)
def test_state_changes_need_csrf_and_a_writing_role(api, path, body, expected):
    """Refuse observers and requests without a CSRF token; let operators through."""
    assert api.post(path, json=body, headers=_headers(csrf=False)).status_code == 403
    assert api.post(path, json=body, headers=_headers(role="observer")).status_code == 403
    assert api.post(path, json=body, headers=_headers()).status_code == expected


@pytest.mark.parametrize("method,path,body", READS)
def test_an_observer_can_read(api, method, path, body):
    """A read needs only a login."""
    assert api.request(method, path, json=body, headers=_headers(role="observer", csrf=False)).status_code == 200
