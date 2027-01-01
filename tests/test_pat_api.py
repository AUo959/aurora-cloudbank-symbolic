"""Personal Access Terminal routes: who may call them, and what they show."""

import json
import unittest

import pytest
from fastapi.testclient import TestClient

from src.servers import l2_integration_server as server
from tests._mesh_login import login_headers, pilot_headers
from tests.test_mesh_runtime_api_surface import copy_mesh_project

CHECK = unittest.TestCase()
pytestmark = [pytest.mark.api, pytest.mark.security]


@pytest.fixture(name="app")
def _app(tmp_path, monkeypatch):
    bindings = {
        "olivia": "l1_olivia_nguyen_terminal",
        "archy": "l2_archy_terminal",
        "oppy": "l2_oppy_terminal",
    }
    monkeypatch.setenv("AURORA_PAT_BINDINGS", json.dumps(bindings))
    return server.create_app(copy_mesh_project(tmp_path))


@pytest.fixture(name="pilot")
def _pilot(app):
    return TestClient(app, headers=pilot_headers())


@pytest.fixture(name="crew")
def _crew(app):
    return TestClient(app, headers=login_headers("olivia", "relay_operator"))


def routes(app, prefix):
    """Return every method and path under a prefix."""
    return [
        (method, path)
        for path, operations in app.openapi()["paths"].items() if path.startswith(prefix)
        for method in operations
    ]


def test_every_terminal_route_needs_a_login(app):
    """No route answers an anonymous caller, and no write accepts a missing CSRF token."""
    anonymous = TestClient(app)
    no_csrf = TestClient(app, headers={"Authorization": pilot_headers()["Authorization"]})
    found = routes(app, "/api/pat")
    CHECK.assertGreaterEqual(len(found), 18)
    for method, path in found:
        CHECK.assertEqual(anonymous.request(method, path).status_code, 401, path)
        if method != "get":
            CHECK.assertEqual(no_csrf.request(method, path).status_code, 403, path)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/mesh/messages"),
        ("POST", "/api/mesh/agents/alex_thorne/activate"),
        ("POST", "/api/bridge/gpt/connect/alex_thorne"),
        ("GET", "/api/mesh/events"),
        ("GET", "/api/mesh/channels/x/history"),
    ],
)
def test_the_mesh_itself_needs_a_login(app, method, path):
    """The older routes no longer accept or show traffic without one."""
    CHECK.assertEqual(TestClient(app).request(method, path, json={}).status_code, 401)


def test_the_launched_server_has_the_mesh():
    """The app the launcher serves carries the same routes as create_app()."""
    paths = set(server.app.openapi()["paths"])
    CHECK.assertTrue({"/api/mesh/status", "/api/mesh/messages", "/api/pat/messages", "/api/auth/token"} <= paths)
    client = TestClient(server.app)
    for page in ("/pat", "/chamber", "/assets/pat.js", "/assets/pat.css", "/assets/mesh-login.js"):
        CHECK.assertEqual(client.get(page).status_code, 200, page)


def test_a_message_crosses_between_two_logins(pilot, crew):
    """The Pilot writes to Olivia, who reads and answers it."""
    sent = pilot.post("/api/pat/messages", json={"text": "{{@Olivia Nguyen ::: Audit ready?}}"})
    CHECK.assertEqual(sent.status_code, 200, sent.text)
    [item] = crew.get("/api/pat/inbox").json()["items"]
    CHECK.assertEqual(item["message"]["content"], "Audit ready?")
    answer = crew.post(f"/api/pat/messages/{item['message']['message_id']}/reply", json={"text": "Tomorrow"})
    CHECK.assertEqual(answer.status_code, 200, answer.text)
    received = pilot.get("/api/pat/inbox").json()["items"]
    CHECK.assertIn("Tomorrow", [entry["message"]["content"] for entry in received])
    CHECK.assertNotIn("test-admin", crew.get("/api/pat/inbox").text)


def test_a_sender_cannot_be_named(pilot, crew):
    """The terminal routes refuse a sender field, and the older route ignores one."""
    refused = crew.post("/api/pat/messages", json={"text": "Hi", "sender_id": "pilot"})
    CHECK.assertEqual(refused.status_code, 422)
    crew.post("/api/mesh/messages", json={"to": "archy", "content": "Hi", "sender_id": "pilot", "sender_name": "Pilot"})
    accepted = [
        event for event in pilot.get("/api/mesh/events").json()["events"] if event["event_type"] == "message_accepted"
    ]
    CHECK.assertEqual([event["payload"]["sender_id"] for event in accepted], ["olivia_nguyen"])


def test_private_mesh_lines_are_for_the_administrator(pilot, crew):
    """A crew login sees group channels only."""
    pilot.post("/api/mesh/messages", json={"to": "archy", "content": "Quiet word"})
    CHECK.assertEqual(crew.get("/api/mesh/events").json()["events"], [])
    CHECK.assertEqual(crew.get("/api/mesh/channels/private:captain:alex/history").status_code, 403)
    CHECK.assertEqual(crew.get("/api/mesh/channels/%23crew_lounge/history").status_code, 200)


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"text": "{{@Nobody Known ::: Hi}}"}, 404),
        ({"text": "{{@Carmen-Rivas:::Flow nominal}}"}, 400),
        ({"text": "outside {{inside}}"}, 422),
        ({"text": "Hi", "channel": "#no_such_channel"}, 404),
        ({"text": "Hi", "request_class": "containment"}, 422),
        ({"text": "Hi", "ttl_seconds": 0}, 422),
        ({"text": "Hi", "to": "Pilot"}, 422),
    ],
)
def test_refusals_say_why(pilot, body, status):
    """Each refusal carries a reason and its own status."""
    response = pilot.post("/api/pat/messages", json=body)
    CHECK.assertEqual(response.status_code, status, response.text)
    CHECK.assertTrue(response.json()["detail"])


def test_only_an_administrator_controls_the_mesh(pilot, crew):
    """Crew cannot cut, release, resolve or audit. A cutoff answers 423 on both routes."""
    for path in ("cutoff", "cutoff/release", "arbitration/1/resolve"):
        CHECK.assertEqual(crew.post(f"/api/pat/control/{path}", json={"reason": "testing"}).status_code, 403)
    CHECK.assertEqual(crew.get("/api/pat/audit").status_code, 403)
    CHECK.assertEqual(pilot.post("/api/pat/control/cutoff", json={"reason": "drill"}).status_code, 200)
    CHECK.assertEqual(crew.post("/api/pat/messages", json={"text": "Hi"}).status_code, 423)
    CHECK.assertEqual(pilot.post("/api/mesh/messages", json={"to": "archy", "content": "Hi"}).status_code, 423)
    CHECK.assertEqual(crew.get("/api/pat/me").json()["controls"]["cutoff"]["reason"], "drill")
    CHECK.assertEqual(pilot.post("/api/pat/control/cutoff/release", json={"reason": "drill over"}).status_code, 200)
    actions = [item["action"] for item in pilot.get("/api/pat/audit").json()["records"]]
    CHECK.assertEqual(actions[:2], ["cutoff_released", "cutoff_engaged"])


def test_owner_settings(crew):
    """Availability and design are saved for the caller's own terminal and are validated."""
    CHECK.assertEqual(crew.put("/api/pat/me/availability", json={"availability": "DND"}).status_code, 200)
    CHECK.assertEqual(crew.put("/api/pat/me/availability", json={"availability": "Away"}).status_code, 422)
    CHECK.assertEqual(crew.put("/api/pat/me/preferences", json={"theme": "celestial"}).status_code, 200)
    CHECK.assertEqual(crew.put("/api/pat/me/preferences", json={"theme": "url(x)"}).status_code, 422)
    me = crew.get("/api/pat/me").json()
    CHECK.assertEqual((me["display_name"], me["availability"]), ("Olivia Nguyen", "DND"))
    CHECK.assertEqual(me["preferences"]["theme"], "celestial")
    CHECK.assertFalse(me["can_control"])


def test_a_login_without_a_terminal_is_refused(app):
    """A role alone does not give anyone a terminal."""
    stranger = TestClient(app, headers=login_headers("stranger", "relay_operator"))
    CHECK.assertEqual(stranger.get("/api/pat/me").status_code, 403)


def test_the_socket_sends_events_only_after_a_login(app, pilot):
    """A bad login closes the socket, and a good one starts the feed."""
    with pilot.websocket_connect("/ws/mesh") as socket:
        socket.receive_json()
        socket.send_text(json.dumps({"login": "nonsense"}))
        CHECK.assertEqual(socket.receive()["type"], "websocket.close")
    with pilot.websocket_connect("/ws/mesh") as socket:
        socket.receive_json()
        socket.send_text(json.dumps({"login": pilot_headers()["Authorization"].removeprefix("Bearer ")}))
        CHECK.assertEqual(socket.receive_json()["payload"]["phase"], "logged_in")


def test_pages_never_build_markup_from_messages():
    """Message text reaches the page as text, so it cannot run."""
    folder = server.PROJECT_ROOT / "src" / "interfaces"
    for name in ("aurora_collaboration_chamber.html", "personal_access_terminal.html", "pat.js", "mesh-login.js"):
        source = (folder / name).read_text(encoding="utf-8")
        for sink in ("innerHTML", "insertAdjacentHTML", "document.write", "onclick="):
            CHECK.assertNotIn(sink, source, name)


def test_private_group_is_member_scoped_even_for_an_uninvited_admin(app, pilot, crew):
    archy = TestClient(app, headers=login_headers("archy", "relay_operator"))
    oppy = TestClient(app, headers=login_headers("oppy", "relay_operator"))
    roster = {"name": "Night Watch", "members": ["l2_archy_terminal", "l2_oppy_terminal"]}
    created = crew.post("/api/pat/private-groups", json=roster)
    CHECK.assertEqual(created.status_code, 200, created.text)
    group = created.json()
    channel = group["channel"]
    CHECK.assertEqual(crew.post("/api/pat/private-groups", json=roster).json(), group)
    CHECK.assertEqual(archy.get("/api/pat/me").json()["private_groups"], [group])
    CHECK.assertEqual(pilot.get("/api/pat/me").json()["private_groups"], [])
    CHECK.assertNotIn(channel, pilot.get("/api/pat/directory").text)

    message = {"text": "Night Watch passage", "channel": channel, "request_id": "watch-01"}
    sent = crew.post("/api/pat/messages", json=message)
    CHECK.assertEqual(sent.status_code, 200, sent.text)
    [record] = sent.json()["messages"]
    message_id = record["message_id"]
    CHECK.assertEqual(crew.post("/api/pat/messages", json=message).json(), sent.json())
    CHECK.assertEqual({item["recipient_terminal"] for item in record["deliveries"]}, set(roster["members"]))
    CHECK.assertEqual(pilot.get("/api/pat/channel", params={"name": channel}).status_code, 403)
    CHECK.assertEqual(pilot.post("/api/pat/messages", json=message).status_code, 403)
    for action in ("acknowledge", "defer", "reply"):
        body = {"defer": {"reason": "later"}, "reply": {"text": "outside the group"}}.get(action)
        CHECK.assertEqual(pilot.post(f"/api/pat/messages/{message_id}/{action}", json=body).status_code, 404)
    for route in ("inbox", "outbox", "digest", "memory-preview", "audit"):
        CHECK.assertNotIn(message_id, pilot.get(f"/api/pat/{route}").text)
        CHECK.assertNotIn(channel, pilot.get(f"/api/pat/{route}").text)
    CHECK.assertEqual(pilot.get("/api/pat/health").json()["deliveries_by_state"], {})
    CHECK.assertEqual(archy.get("/api/pat/channel", params={"name": channel}).json()["messages"][0]["content"],
                      message["text"])

    response = archy.post(f"/api/pat/messages/{message_id}/reply", json={"text": "Watch acknowledged"})
    CHECK.assertEqual(response.status_code, 200, response.text)
    CHECK.assertEqual(response.json()["channel"], channel)
    CHECK.assertEqual(oppy.get("/api/pat/inbox").json()["items"][0]["message"]["content"], "Watch acknowledged")
    CHECK.assertEqual(pilot.get("/api/pat/inbox").json()["items"], [])
    CHECK.assertEqual(pilot.get("/api/mesh/events").json()["events"], [])


def test_private_group_creation_rejects_unreachable_and_changed_rosters(pilot):
    create = "/api/pat/private-groups"
    CHECK.assertEqual(pilot.post(create, json={"name": "Watch", "members": ["missing", "l2_archy_terminal"]}).status_code,
                      404)
    CHECK.assertEqual(
        pilot.post(create, json={"name": "Watch", "members": ["l2_archy_terminal", "l2_archy_terminal"]}).status_code,
        422,
    )
    initial = {"name": "Watch", "members": ["l2_archy_terminal", "l2_oppy_terminal"]}
    CHECK.assertEqual(pilot.post(create, json=initial).status_code, 200)
    rotated = {"name": "Watch", "members": ["l2_archy_terminal", "l1_olivia_nguyen_terminal"]}
    CHECK.assertEqual(pilot.post(create, json=rotated).status_code, 409)
