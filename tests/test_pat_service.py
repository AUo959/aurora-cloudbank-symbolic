"""What a Personal Access Terminal does with a message, from sending to an answer."""

import asyncio
import shutil
import unittest
from concurrent.futures import Executor, Future, ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.mesh.models import MeshMessageRequest
from src.mesh.pat.models import (
    Availability,
    CommsCutoffError,
    ConflictError,
    NotPermittedError,
    PatError,
    SendRequest,
    TerminalPreferences,
    UnknownTerminalError,
)
from src.mesh.pat.service import MAX_LIVE_REPLIES, PatService
from src.mesh.pat.store import PatStore
from src.mesh.replies import PendingReplies
from src.mesh.runtime import MeshRuntime
from src.servers.mesh_server import _finish_replies_before_answering

CHECK = unittest.TestCase()
ROOT = Path(__file__).resolve().parents[1]
pytestmark = [pytest.mark.unit, pytest.mark.aurora]


class RunNow(Executor):
    """Run each job on the spot, so a test sees the finished state."""

    def submit(self, fn, /, *args, **kwargs):
        """Run the job and return a finished future."""
        future = Future()
        future.set_result(fn(*args, **kwargs))
        return future


class FakeModel:
    """Stands in for the live model and records what it was shown."""

    def __init__(self):
        """Start with the model switched on."""
        self.calls = []
        self.error = None

    def available(self):
        """Report the model as configured."""
        return True

    async def generate_reply(self, manifest, content, _memory, history):
        """Answer as the named agent."""
        self.calls.append({"agent": manifest.id, "content": content, "history": list(history)})
        if self.error:
            raise self.error
        return f"{manifest.display_name} here."


def build(tmp_path, environ=None):
    """Return a service on a private copy of the mesh configuration."""
    shutil.copytree(ROOT / "config" / "mesh", tmp_path / "config" / "mesh", dirs_exist_ok=True)
    runtime = MeshRuntime(tmp_path)
    store = PatStore(runtime.runtime_root / "pat.db")
    pilot = runtime.terminal_dir / "pilot_terminal.v1.json"
    return PatService(runtime, store, pilot, environ=environ or {}, executor=RunNow())


@pytest.fixture(name="pat")
def _pat(tmp_path):
    service = build(tmp_path)
    yield service
    service.store.close()


@pytest.fixture(name="model")
def _model(pat):
    pat.runtime.live_adapter = FakeModel()
    return pat.runtime.live_adapter


def person(pat, name):
    """Return the one terminal a name refers to."""
    [terminal] = pat.directory.resolve(name)
    return terminal


def send(pat, sender, text, **options):
    """Send one message and return its description."""
    [message] = pat.send(sender, SendRequest(text=text, **options))
    return message


def state_of(pat, message, name):
    """Return one recipient's delivery state."""
    terminal_id = person(pat, name).terminal_id
    [delivery] = [
        item for item in pat.describe(message["message_id"])["deliveries"]
        if item["recipient_terminal"] == terminal_id
    ]
    return delivery["state"]


def test_a_live_answer_reaches_the_sender(pat, model):
    """A direct question is delivered, answered by that person, and linked to the answer."""
    message = send(pat, pat.directory.pilot, "{{@agent.Alex Thorne ::: Status?}}")
    CHECK.assertEqual(state_of(pat, message, "Alex Thorne"), "responded")
    [answer] = pat.inbox(pat.directory.pilot)
    CHECK.assertEqual(answer["message"]["parent_id"], message["message_id"])
    CHECK.assertEqual(answer["message"]["sender_label"], "Alex Thorne")
    CHECK.assertTrue(answer["message"]["auto_generated"])
    CHECK.assertEqual([call["agent"] for call in model.calls], ["alex_thorne"])


def test_without_a_live_model_nothing_is_called_an_answer(pat):
    """A canned line is not a reply: the terminal only confirms receipt."""
    message = send(pat, pat.directory.pilot, "{{@Alex Thorne ::: Status?}}")
    [delivery] = message["deliveries"]
    CHECK.assertEqual(delivery["state"], "acknowledged")
    CHECK.assertIn("no live reply", delivery["reason"])
    CHECK.assertEqual(pat.inbox(pat.directory.pilot), [])


def test_a_failing_recipient_is_reported_as_failed(pat, model):
    """An error is not shown as an answer or left looking delivered."""
    model.error = RuntimeError("boom")
    message = send(pat, pat.directory.pilot, "{{@Alex Thorne ::: Status?}}")
    CHECK.assertEqual(state_of(pat, message, "Alex Thorne"), "failed")


def test_do_not_disturb_holds_until_available(pat, model):
    """Ira Menon's recovered record says DND, so a message waits and P1 does not."""
    ira = person(pat, "Ira Menon")
    waiting = send(pat, pat.directory.pilot, "{{@Ira Menon ::: When you can}}")
    CHECK.assertEqual(waiting["deliveries"][0]["state"], "queued")
    CHECK.assertEqual(waiting["deliveries"][0]["reason"], "do not disturb")
    CHECK.assertEqual(pat.inbox(ira), [])
    CHECK.assertEqual(pat.digest(ira).held, 1)
    urgent = send(pat, pat.directory.pilot, "{{@Ira Menon ::: Pressure loss}}", priority="P1")
    CHECK.assertEqual(state_of(pat, urgent, "Ira Menon"), "responded")
    pat.set_availability(ira, Availability.AVAILABLE)
    CHECK.assertEqual(state_of(pat, waiting, "Ira Menon"), "responded")
    CHECK.assertEqual(len(model.calls), 2)


def test_invisible_receives_quietly(pat, model):
    """Someone invisible gets the message, is listed as Hidden, and nothing answers for them."""
    alex = person(pat, "Alex Thorne")
    pat.set_availability(alex, Availability.INVISIBLE)
    message = send(pat, pat.directory.pilot, "{{@Alex Thorne ::: Hello}}")
    CHECK.assertEqual(state_of(pat, message, "Alex Thorne"), "delivered")
    CHECK.assertEqual(model.calls, [])
    shown = {item["terminal_id"]: item["availability"] for item in pat.directory_view()}
    CHECK.assertEqual(shown[alex.terminal_id], "Hidden")


def test_the_active_line_sticks_and_starts_with_aurora(pat):
    """Unaddressed text goes to Aurora, then to whoever was addressed last."""
    pilot = pat.directory.pilot
    first = send(pat, pilot, "Good morning")
    CHECK.assertEqual(first["deliveries"][0]["recipient_name"], "Aurora")
    pat.send(pilot, SendRequest(text="{{@Archy ::: Scan}} {{and summarize}}"))
    later = send(pat, pilot, "Thanks")
    CHECK.assertEqual(later["deliveries"][0]["recipient_terminal"], person(pat, "Archy").terminal_id)
    send(pat, pilot, "{{@mesh ::: All stations}}")
    CHECK.assertEqual(pat.active_line(pilot).terminal_id, person(pat, "Archy").terminal_id)


def test_nothing_is_sent_when_one_block_is_wrong(pat):
    """A bad second address does not leave the first half sent."""
    with pytest.raises(UnknownTerminalError):
        pat.send(pat.directory.pilot, SendRequest(text="{{@Archy ::: One}} {{@Nobody Known ::: Two}}"))
    CHECK.assertEqual(pat.outbox(pat.directory.pilot), [])


@pytest.mark.parametrize("name", ["HALO", "Velatrix"])
def test_record_only_terminals_cannot_be_messaged(pat, name):
    """Frameworks have a record but no route."""
    with pytest.raises(UnknownTerminalError):
        send(pat, pat.directory.pilot, "Hello", to=name)


def test_group_chat_pings_only_whom_it_concerns(pat, model):
    """Everyone in the channel receives it; only the named and the interested are interrupted."""
    ryan = person(pat, "Ryan Patel")
    pat.set_preferences(ryan, TerminalPreferences(focus_terms=["docking"]))
    message = send(pat, pat.directory.pilot, "Alex, can the docking arm wait?", channel="#crew_lounge")
    pings = {item["recipient_name"]: item["ping"] for item in message["deliveries"] if item["ping"]}
    CHECK.assertEqual(pings, {"Alex Thorne": "mention", ryan.display_name: "focus"})
    CHECK.assertGreater(len(message["deliveries"]), 40)
    CHECK.assertEqual({call["agent"] for call in model.calls}, {"alex_thorne", "ryan_patel"})
    maya = pat.digest(person(pat, "Maya Shepard"))
    CHECK.assertTrue(maya.ambient)
    CHECK.assertEqual(maya.needs_reply, [])


def test_a_shared_first_name_pings_nobody(pat):
    """Two crew are called Elena, so the first name alone singles out neither."""
    CHECK.assertEqual(pat.directory.mentioned("Has Elena seen this?"), set())
    CHECK.assertEqual(len(pat.directory.mentioned("Has Elena Vasquez seen this?")), 1)


def test_an_emergency_broadcast_asks_a_bounded_number(pat, model):
    """P1 interrupts everyone without calling the model once per person."""
    message = send(pat, pat.directory.pilot, "{{@mesh ::: Brace}}", priority="P1")
    CHECK.assertTrue(all(item["ping"] == "P1" for item in message["deliveries"]))
    CHECK.assertEqual(len(model.calls), MAX_LIVE_REPLIES)


def test_the_digest_puts_urgent_traffic_first(pat):
    """P1 and hails come before replies owed, and those before channel traffic."""
    pilot, alex = pat.directory.pilot, person(pat, "Alex Thorne")
    pat.set_availability(pilot, Availability.AVAILABLE)
    send(pat, alex, "Tea is on", channel="#crew_lounge")
    send(pat, alex, "Can we talk?", to="Pilot")
    send(pat, alex, "Hull alarm", to="PAT-PILOT-001", priority="P1")
    send(pat, alex, "Hailing you.", to="Captain", kind="hail")
    digest = pat.digest(pilot)
    CHECK.assertEqual([item["message"]["content"] for item in digest.now], ["Hailing you.", "Hull alarm"])
    CHECK.assertEqual([item["message"]["content"] for item in digest.needs_reply], ["Can we talk?"])
    CHECK.assertEqual([item["message"]["content"] for item in digest.ambient], ["Tea is on"])


def test_receipts_are_separate_facts(pat):
    """Seen, deferred and answered are recorded apart, and cannot run backwards."""
    pilot, alex = pat.directory.pilot, person(pat, "Alex Thorne")
    message = send(pat, alex, "Can we talk?", to="Pilot")
    CHECK.assertEqual(state_of(pat, message, "Pilot"), "delivered")
    pat.acknowledge(pilot, message["message_id"])
    pat.defer(pilot, message["message_id"], "in a meeting")
    CHECK.assertEqual(state_of(pat, message, "Pilot"), "deferred")
    answer = pat.reply(pilot, message["message_id"], "Now is fine")
    delivery = pat.describe(message["message_id"])["deliveries"][0]
    CHECK.assertEqual((delivery["state"], delivery["reply_id"]), ("responded", answer["message_id"]))
    CHECK.assertTrue(delivery["acknowledged_at"] and delivery["deferred_at"] and delivery["responded_at"])
    with pytest.raises(ConflictError):
        pat.acknowledge(pilot, message["message_id"])


def test_a_human_reply_is_answered_in_turn(pat, model):
    """The conversation continues with that person's own thread, and nobody else's."""
    pilot = pat.directory.pilot
    send(pat, pilot, "{{@Olivia Nguyen ::: A private matter}}")
    send(pat, pilot, "{{@Alex Thorne ::: Status?}}")
    newest = pat.inbox(pilot)[0]["message"]
    pat.reply(pilot, newest["message_id"], "And the reactor?")
    last = model.calls[-1]
    CHECK.assertEqual(last["agent"], "alex_thorne")
    CHECK.assertEqual([item["payload"]["content"] for item in last["history"]], ["Status?", "Alex Thorne here."])
    CHECK.assertNotIn("private matter", str(last))


def test_a_hail_expires_unanswered(pat):
    """An unanswered hail says so, and a late answer does not rewrite that."""
    pilot, alex = pat.directory.pilot, person(pat, "Alex Thorne")
    message = send(pat, alex, "Hailing you.", to="Pilot", kind="hail")
    CHECK.assertTrue(message["expires_at"])
    pat.store.expire_due("9999-01-01T00:00:00+00:00")
    CHECK.assertEqual(state_of(pat, message, "Pilot"), "expired")
    pat.reply(pilot, message["message_id"], "Sorry, just saw this")
    CHECK.assertEqual(state_of(pat, message, "Pilot"), "expired")
    with pytest.raises(PatError):
        send(pat, alex, "Hailing you.", channel="#crew_lounge", kind="hail")


def test_a_repeated_request_sends_once(pat):
    """A retry returns the first message, and a changed one is refused."""
    pilot = pat.directory.pilot
    first = send(pat, pilot, "{{@Archy ::: Once}}", request_id="r1")
    again = send(pat, pilot, "{{@Archy ::: Once}}", request_id="r1")
    CHECK.assertEqual(first["message_id"], again["message_id"])
    CHECK.assertEqual(len(pat.outbox(pilot)), 1)
    with pytest.raises(ConflictError):
        send(pat, pilot, "{{@Archy ::: Twice}}", request_id="r1")


def test_the_emergency_cutoff_stops_everything(pat, model):
    """Nothing is sent, answered or delivered on either route until it is released."""
    pilot = pat.directory.pilot
    held = send(pat, pilot, "{{@Ira Menon ::: Later}}")
    pat.engage_cutoff("test-admin", "suspected intrusion")
    with pytest.raises(CommsCutoffError):
        send(pat, pilot, "{{@Archy ::: Hello}}", priority="P1")
    pat.set_availability(person(pat, "Ira Menon"), Availability.AVAILABLE)
    CHECK.assertEqual(state_of(pat, held, "Ira Menon"), "queued")
    CHECK.assertEqual(model.calls, [])
    CHECK.assertNotIn("test-admin", str(pat.controls_view()))
    CHECK.assertEqual(pat.release_cutoff("test-admin", "false alarm"), 1)
    CHECK.assertEqual(state_of(pat, held, "Ira Menon"), "responded")
    with pytest.raises(ConflictError):
        pat.release_cutoff("test-admin", "again")


async def test_the_cutoff_also_stops_the_chamber(pat):
    """The older message route shares the same cutoff, and respects DND."""
    request = MeshMessageRequest(content="Hello", to="ira_menon")
    result = await pat.runtime.send_message(request)
    events = pat.runtime.get_channel_history(result["channel_id"])["events"]
    CHECK.assertIn("delivery_held", [event["event_type"] for event in events])
    CHECK.assertNotIn("agent_reply", [event["event_type"] for event in events])
    pat.engage_cutoff("test-admin", "drill")
    with pytest.raises(CommsCutoffError):
        await pat.runtime.send_message(request)
    with pytest.raises(CommsCutoffError):
        await pat.runtime.inject_agent_message("archy", "Aurora", "Hello")


def test_arbitration_brings_stillness(pat):
    """While arbitration is open, only P1 traffic and lines to Aurora move."""
    pilot = pat.directory.pilot
    send(pat, person(pat, "Archy"), "{{@mesh ::: Arbitration required: drift event}}")
    [arbitration] = pat.controls_view()["arbitrations"]
    CHECK.assertEqual(arbitration["reason"], "drift event")
    ordinary = send(pat, pilot, "{{@Alex Thorne ::: Lunch?}}")
    CHECK.assertIn("stillness", ordinary["deliveries"][0]["reason"])
    aurora = send(pat, pilot, "{{@Aurora ::: What is happening?}}")
    CHECK.assertNotEqual(aurora["deliveries"][0]["state"], "queued")
    pat.resolve_arbitration(arbitration["control_id"], "test-admin", "no drift found")
    CHECK.assertFalse(pat.controls_view()["stillness"])
    CHECK.assertNotEqual(state_of(pat, ordinary, "Alex Thorne"), "queued")


def test_a_relay_is_marked_and_keeps_its_words(pat, model):
    """A message passed on by Aurora still names the Pilot and is not reworded."""
    message = send(pat, pat.directory.pilot, "{{@Alex Thorne ::: Hold position}}", via_aurora=True)
    CHECK.assertEqual((message["sender_label"], message["relayed_by"]), ("Pilot", "Aurora"))
    CHECK.assertEqual(message["content"], "Hold position")
    CHECK.assertEqual(
        model.calls[0]["content"], "From Pilot (Earth-side), relayed word for word by Aurora: Hold position"
    )
    CHECK.assertFalse(message["grants_authority"])


def test_light_time_is_stated_only_between_ground_and_station(pat):
    """The delay is a recorded fact about the link, not a pretend wait."""
    CHECK.assertEqual(send(pat, pat.directory.pilot, "{{@Archy ::: Hi}}")["one_way_light_time_s"], 5.0)
    CHECK.assertEqual(send(pat, person(pat, "Archy"), "{{@Oppy ::: Hi}}")["one_way_light_time_s"], 0.0)


def test_private_lines_stay_private(pat):
    """A third terminal cannot read, acknowledge or preview someone else's line."""
    alex, maya = person(pat, "Alex Thorne"), person(pat, "Maya Shepard")
    message = send(pat, alex, "Between us", to="Pilot")
    CHECK.assertEqual(pat.conversation(maya, "Alex Thorne"), [])
    CHECK.assertEqual(pat.memory_preview(maya)["threads"], [])
    with pytest.raises(UnknownTerminalError):
        pat.acknowledge(maya, message["message_id"])
    with pytest.raises(NotPermittedError):
        pat.channel_feed(maya, "private:captain:alex")
    [thread] = pat.memory_preview(pat.directory.pilot)["threads"]
    CHECK.assertEqual((thread["with"], thread["excerpt"]), ("Alex Thorne", "Between us"))
    CHECK.assertNotIn("Between us", str(pat.store.audit_records()))



def test_private_groups_survive_restart_and_deliver_only_to_terminals(pat, model, tmp_path):
    pilot, archy, oppy = pat.directory.pilot, person(pat, "Archy"), person(pat, "Oppy")
    group = pat.create_private_group(pilot, "Watch", [archy.terminal_id, oppy.terminal_id])
    channel = group["channel"]
    pat.set_availability(oppy, Availability.DND)
    text = "Arbitration required: Archy, watch discussion"
    message = send(pat, pilot, "{{" + text + "}}", channel=channel, request_id="private-watch")
    CHECK.assertIn("mention", [item["ping"] for item in message["deliveries"]])
    CHECK.assertEqual(state_of(pat, message, "Archy"), "delivered")
    CHECK.assertEqual(state_of(pat, message, "Oppy"), "queued")
    CHECK.assertEqual(pat.controls_view()["arbitrations"], [])
    CHECK.assertFalse(model.calls)
    with pytest.raises(ConflictError):
        send(pat, pilot, text, channel="#mesh", request_id="private-watch")
    CHECK.assertFalse(model.calls)

    again = build(tmp_path)
    try:
        CHECK.assertEqual(again.store.private_groups_for(oppy.terminal_id), [group])
        CHECK.assertEqual(again.channel_feed(oppy, channel), [])
        again.set_availability(oppy, Availability.AVAILABLE)
        CHECK.assertEqual(again.channel_feed(oppy, channel)[0]["content"], message["content"])
        CHECK.assertEqual(again.channel_feed(archy, "#mesh"), [])
    finally:
        again.store.close()


def test_logins_map_to_terminals(tmp_path):
    """An administrator is the Pilot, others need a binding, and a bad binding stops the server."""
    service = build(tmp_path, {"AURORA_PAT_BINDINGS": '{"olivia": "l1_olivia_nguyen_terminal"}'})
    CHECK.assertTrue(service.directory.for_login("anyone", True).is_ground)
    CHECK.assertIsNone(service.directory.for_login("anyone", False))
    CHECK.assertEqual(service.directory.for_login("olivia", False).display_name, "Olivia Nguyen")
    service.store.close()
    for wrong in ("not json", "[]", '{"x": "no_such_terminal"}'):
        with pytest.raises(RuntimeError):
            build(tmp_path, {"AURORA_PAT_BINDINGS": wrong})


def test_state_survives_a_restart(pat, tmp_path):
    """A held message and the owner's settings are still there afterwards."""
    ira = person(pat, "Ira Menon")
    pat.set_preferences(ira, TerminalPreferences(theme="celestial"))
    message = send(pat, pat.directory.pilot, "{{@Ira Menon ::: Later}}")
    again = build(tmp_path)
    CHECK.assertEqual(state_of(again, message, "Ira Menon"), "queued")
    CHECK.assertEqual(again.preferences(ira).theme, "celestial")
    again.store.close()


def test_a_channel_shows_only_what_reached_the_reader(pat):
    """A message held by stillness or DND stays out of the member's channel view and thread context."""
    pilot, olivia = pat.directory.pilot, pat.directory.resolve("Olivia")[0]
    pat.set_availability(olivia, Availability.DND)
    pat.send(pilot, SendRequest(text="{{@#crew_lounge ::: Tea is on}}"))
    CHECK.assertEqual(len(pat.channel_feed(pilot, "#crew_lounge")), 1)
    CHECK.assertEqual(pat.channel_feed(olivia, "#crew_lounge"), [])
    pat.set_availability(olivia, Availability.AVAILABLE)
    CHECK.assertEqual(len(pat.channel_feed(olivia, "#crew_lounge")), 1)


def test_wording_a_private_message_as_arbitration_does_not_pass_stillness(pat):
    """Only a real arbitration call to the whole mesh moves during stillness."""
    pilot = pat.directory.pilot
    pat.send(pilot, SendRequest(text="{{@mesh ::: Arbitration required: docking order}}"))
    sent = pat.send(pilot, SendRequest(text="{{@Olivia ::: Arbitration required: not really}}"))
    CHECK.assertEqual(sent[0]["deliveries"][0]["state"], "queued")


class SlowModel(FakeModel):
    """Takes long enough to answer that an impatient server would have been stopped."""

    def note_request(self, _headers):
        """Need no identity."""

    async def generate_reply(self, manifest, content, _memory, history):
        """Answer late."""
        await asyncio.sleep(0.5)
        return await super().generate_reply(manifest, content, _memory, history)


def test_a_hosted_read_that_starts_a_reply_waits_for_it(pat):
    """Another server's message, delivered by someone opening an inbox, is answered before the inbox is shown."""
    pat.runtime.live_adapter = SlowModel()
    ira, pilot = person(pat, "Ira Menon"), pat.directory.pilot
    message = send(pat, pilot, "{{@Ira Menon ::: Awake?}}")
    pat.store.set_availability(ira.terminal_id, Availability.AVAILABLE.value)
    app = FastAPI()
    app.get("/inbox")(lambda: {"items": len(pat.inbox(pilot))})
    _finish_replies_before_answering(app, pat.runtime, pat)
    with ThreadPoolExecutor() as workers:
        pat._executor = workers
        CHECK.assertEqual(TestClient(app).get("/inbox").status_code, 200)
        answered = pat.store.deliveries_of(message["message_id"])[0]["state"]
    CHECK.assertEqual(answered, "responded")


def test_waiting_ignores_replies_another_request_started():
    """A page that keeps polling is not held up by someone else's question, and the wait ends on time."""
    pending, other, mine = PendingReplies(), Future(), Future()
    pending.add(other)
    earlier = pending.under_way()
    pending.wait(30, earlier)
    pending.add(mine)
    pending.wait(0.01, earlier)
    CHECK.assertEqual(pending.under_way(), {other, mine})
    mine.set_result(None)
    pending.wait(30, earlier)
    CHECK.assertEqual(pending.under_way(), {other})
