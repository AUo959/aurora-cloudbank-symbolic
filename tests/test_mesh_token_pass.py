"""The crew may answer on Token Pass credit, never on anything that costs more, and never on Aurora's share of it."""

import asyncio
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.core.token_pass import pass_credit_left, shared_credit_left
from src.mesh import live_agents
from src.mesh.replies import PendingReplies
from src.servers.mesh_server import _finish_replies_before_answering

CHECK = unittest.TestCase()
pytestmark = [pytest.mark.unit, pytest.mark.ai]
MODEL = "zai/glm-5.3"
PLENTY = {"balance": "95.50", "token_pass": {"remaining": "12", "window": {"limit": "4", "used": "0"}}}
ANSWER = {
    "id": "r", "object": "response", "created_at": 0, "model": MODEL, "status": "completed", "tool_choice": "auto",
    "tools": [], "parallel_tool_calls": False,
    "output": [{"id": "m", "type": "message", "role": "assistant", "status": "completed",
                "content": [{"type": "output_text", "text": "Received.", "annotations": []}]}],
}


class Gateway(ThreadingHTTPServer):
    """Vercel AI Gateway, as far as the crew can tell."""

    def __init__(self):
        """Start with credit left and a model that answers."""
        super().__init__(("127.0.0.1", 0), GatewayHandler)
        self.credits, self.credit_status, self.status, self.asked = PLENTY, 200, 200, []


class GatewayHandler(BaseHTTPRequestHandler):
    """Answers the two addresses the crew use."""

    def _send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        """Report the credit."""
        self.server.asked.append((self.path, self.headers["Authorization"], None))
        self._send(self.server.credit_status, self.server.credits)

    def do_POST(self):  # noqa: N802
        """Answer as the model."""
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.asked.append((self.path, self.headers["Authorization"], body))
        self._send(self.server.status, ANSWER if self.server.status == 200 else {"error": {"message": "no"}})

    def log_message(self, *_args):
        """Stay quiet."""


@pytest.fixture(name="gateway")
def _gateway(monkeypatch):
    server = Gateway()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_port}/v1"
    monkeypatch.setattr(live_agents, "GATEWAY_URL", address)
    monkeypatch.setattr(live_agents, "CREDITS", f"{address}/credits")
    monkeypatch.setenv("OPENAI_API_KEY", "an-openai-key-that-must-not-be-used")
    monkeypatch.setenv(live_agents.CREW_MODEL_SETTING, MODEL)
    yield server
    server.shutdown()
    server.server_close()


def ask(adapter):
    """Ask one agent for an answer."""
    profile = {"model": "gpt-6-luna", "max_output_tokens": 220, "reasoning_effort": "none"}
    agent = SimpleNamespace(display_name="Test", execution_mode="live_llm", model_profile=profile)
    return asyncio.run(adapter.generate_reply(agent, "hello", "", []))


def signed_in():
    """Return the chosen adapter after a request has brought Vercel's identity."""
    adapter = live_agents.open_adapter()
    adapter.note_request({live_agents.IDENTITY_HEADER: "vercel-identity"})
    return adapter


def test_only_token_pass_may_answer(gateway):
    """The credit is read first, and the request names the pass as the only provider."""
    adapter = signed_in()
    CHECK.assertEqual(ask(adapter), "Received.")
    (credits_path, credits_login, _), (path, login, body) = gateway.asked
    CHECK.assertEqual((credits_path, path), ("/v1/credits", "/v1/responses"))
    CHECK.assertEqual({credits_login, login}, {"Bearer vercel-identity"})
    CHECK.assertEqual(body["model"], MODEL)
    CHECK.assertEqual(body["providerOptions"], {"gateway": {"only": ["token-pass"]}})
    CHECK.assertEqual(body["reasoning"], {"effort": "none"})
    CHECK.assertGreaterEqual(body["max_output_tokens"], 1000)
    CHECK.assertIn(MODEL, adapter.completed())


@pytest.mark.parametrize("credits,status", [
    ({"balance": "95.50", "token_pass": None}, 200),
    ({"token_pass": {"remaining": "12", "window": {"limit": "4", "used": "2.5"}}}, 200),
    ([], 200),
    (PLENTY, 500),
])
def test_no_model_is_asked_without_the_crews_share_of_credit(gateway, credits, status):
    """No pass, a half-used window, or an unreadable balance all mean silence."""
    gateway.credits, gateway.credit_status = credits, status
    with pytest.raises(live_agents.LiveAdapterUnavailable):
        ask(signed_in())
    CHECK.assertEqual([path for path, _, _ in gateway.asked], ["/v1/credits"])


@pytest.mark.parametrize("status", [403, 429, 500])
def test_a_token_pass_failure_is_not_retried_another_way(gateway, status):
    """When the pass's provider fails, the agent stays silent."""
    gateway.status = status
    with pytest.raises(live_agents.LiveAdapterUnavailable):
        ask(signed_in())
    CHECK.assertEqual(len(gateway.asked), 2)


def test_nothing_is_sent_before_vercels_identity_arrives(gateway):
    """Without an identity the adapter is unavailable, and never uses the OpenAI key instead."""
    adapter = live_agents.open_adapter()
    CHECK.assertFalse(adapter.available())
    with pytest.raises(live_agents.LiveAdapterUnavailable):
        ask(adapter)
    CHECK.assertEqual(gateway.asked, [])


def test_token_pass_is_off_until_its_model_is_set(monkeypatch):
    """With no setting, the mesh behaves as before."""
    monkeypatch.delenv(live_agents.CREW_MODEL_SETTING, raising=False)
    CHECK.assertIs(type(live_agents.open_adapter()), live_agents.OpenAILiveAdapter)
    CHECK.assertEqual(live_agents.open_adapter().provider, "openai")


def test_the_server_hands_over_each_new_identity(gateway):
    """Vercel changes the identity, so the newest request's is used, and a request without one keeps the last."""
    adapter = live_agents.open_adapter()
    waits = SimpleNamespace(live_adapter=adapter, replies=PendingReplies())
    app = FastAPI()
    _finish_replies_before_answering(app, waits, waits)
    client = TestClient(app)
    for identity in ("first", "second"):
        client.get("/", headers={live_agents.IDENTITY_HEADER: identity})
        CHECK.assertEqual(adapter.api_key, identity)
    client.get("/")
    CHECK.assertEqual(adapter.api_key, "second")
    CHECK.assertEqual(gateway.asked, [])


@pytest.mark.parametrize("remaining,window,aurora,crew", [
    ("12", {"limit": "4", "used": "2"}, True, True),
    ("12", {"limit": "4", "used": "2.1"}, True, False),
    ("3.9", {"limit": "4", "used": "0"}, True, False),
    ("0.1", {"limit": "4", "used": "0"}, False, False),
    ("1", None, True, True),
    ("0.9", None, True, False),
    (None, None, False, False),
    ("12", {}, False, False),
])
def test_aurora_can_still_answer_after_the_crew_stop(remaining, window, aurora, crew):
    """The crew give way at half of a window, and leave a window's worth of the month."""
    credits = {"token_pass": {"remaining": remaining, "window": window}}
    CHECK.assertEqual((pass_credit_left(credits), shared_credit_left(credits)), (aurora, crew))
