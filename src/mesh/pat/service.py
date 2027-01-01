"""Behaviour of a Personal Access Terminal: send, hold, deliver, answer, and stop."""

from __future__ import annotations

import asyncio
import logging
import uuid
from concurrent.futures import Executor, ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional

from ..models import AgentManifest
from ..replies import PendingReplies
from .directory import MESH_CHANNEL, PRIVATE_GROUP_PREFIX, PatDirectory
from .models import (
    MAX_CONTENT,
    Availability,
    CommsCutoffError,
    ConflictError,
    ControlKind,
    DeliveryState,
    Digest,
    Message,
    MessageKind,
    NotPermittedError,
    PatError,
    Priority,
    RequestClass,
    SendRequest,
    Terminal,
    TerminalPreferences,
    UnknownTerminalError,
)
from .store import PatStore, utcnow
from .syntax import Utterance, parse_composer

if TYPE_CHECKING:
    from ..runtime import MeshRuntime

logger = logging.getLogger(__name__)

# CanonRec canon/L1/station/POWERED_WATCH_AND_GROUND_SEGMENT.md, "Light-time honesty": about 5 s each way.
ONE_WAY_LIGHT_TIME_S = 5.0
HAIL_TTL_SECONDS = 60
MAX_TTL_SECONDS = 7 * 24 * 3600
MAX_LIVE_REPLIES = 6
PREVIEW_CHARS = 120
AUTO_ACK = "received automatically; no live reply is available"


def _shorten(text: str) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= PREVIEW_CHARS else flat[: PREVIEW_CHARS - 3] + "..."


class PatService:
    """The terminal layer over one mesh runtime."""

    def __init__(
        self,
        runtime: "MeshRuntime",
        store: PatStore,
        pilot_path: Path,
        environ: Optional[Mapping[str, str]] = None,
        executor: Optional[Executor] = None,
    ) -> None:
        """Bind the terminals to a runtime. Tests may pass their own executor."""
        self.runtime = runtime
        self.store = store
        self.directory = PatDirectory(runtime.terminal_directory, runtime.manifests, pilot_path, environ)
        self._executor = executor or ThreadPoolExecutor(max_workers=4, thread_name_prefix="pat-reply")
        self.replies = PendingReplies()
        self._terminal_of_agent = {item.agent_id: item for item in self.directory.reachable() if item.agent_id}
        runtime.traffic_gate = self._refuse_during_cutoff
        runtime.hold_reason = self._chamber_hold

    def _chamber_hold(self, agent_id: str) -> str:
        """Keep the chamber's older message route from interrupting someone who is unavailable."""
        terminal = self._terminal_of_agent.get(agent_id)
        shown = self.availability(terminal) if terminal else Availability.AVAILABLE.value
        if shown == Availability.AVAILABLE.value:
            return ""
        return "The recipient is not taking messages here. Send from a terminal to queue one."

    # Availability and personal settings

    def availability(self, terminal: Terminal) -> str:
        """Return the owner's own setting, or the registry's default."""
        saved = self.store.terminal_state(terminal.terminal_id).get("availability")
        return saved or terminal.default_availability

    def set_availability(self, terminal: Terminal, availability: Availability) -> str:
        """Change availability and release whatever that lets through."""
        self.store.set_availability(terminal.terminal_id, availability.value)
        self.store.audit(terminal.terminal_id, "availability", terminal.terminal_id, value=availability.value)
        self.release_held()
        return availability.value

    def preferences(self, terminal: Terminal) -> TerminalPreferences:
        """Return the owner's terminal design."""
        return TerminalPreferences(**self.store.preferences().get(terminal.terminal_id, {}))

    def set_preferences(self, terminal: Terminal, preferences: TerminalPreferences) -> TerminalPreferences:
        """Save the owner's terminal design."""
        terms = [" ".join(term.split())[:40] for term in preferences.focus_terms if len(term.strip()) > 2]
        clean = preferences.model_copy(update={"focus_terms": terms})
        self.store.set_preferences(terminal.terminal_id, clean.model_dump())
        return clean

    def directory_view(self) -> List[Dict[str, Any]]:
        """Return who can be reached. Someone invisible is listed as Hidden, not as absent."""
        saved = self.store.availabilities()
        view = []
        for terminal in self.directory.reachable():
            shown = saved.get(terminal.terminal_id, terminal.default_availability)
            view.append(
                {
                    "terminal_id": terminal.terminal_id,
                    "display_name": terminal.display_name,
                    "segment": terminal.segment,
                    "role": terminal.role,
                    "channels": self.directory.channels_for(terminal),
                    "availability": "Hidden" if shown == Availability.INVISIBLE.value else shown,
                }
            )
        return sorted(view, key=lambda item: (item["segment"], item["display_name"]))

    def active_line(self, terminal: Terminal) -> Terminal:
        """Return who unaddressed text goes to: the last agent addressed, or Aurora."""
        saved = self.store.terminal_state(terminal.terminal_id).get("active_line")
        known = {item.terminal_id for item in self.directory.reachable()}
        return self.directory.get(saved) if saved in known else self.directory.aurora()

    def create_private_group(self, creator: Terminal, name: str, member_ids: List[str]) -> Dict[str, Any]:
        """Create a private group for the authenticated terminal and its chosen members."""
        name = " ".join(name.split())
        if not name or len(name) > 80:
            raise PatError("A private group name needs between 1 and 80 characters.")
        reachable = {item.terminal_id for item in self.directory.reachable()}
        members = {creator.terminal_id, *member_ids}
        if not members <= reachable:
            raise UnknownTerminalError("A private group member has no reachable terminal.")
        if len(members) < 3:
            raise PatError("Choose at least two other terminals, or use a direct line.")
        group = self.store.create_private_group(
            f"{PRIVATE_GROUP_PREFIX}{uuid.uuid4().hex}", name, creator.terminal_id, sorted(members),
        )
        if set(group["members"]) != members:
            raise ConflictError("You already have a private group with that name and a different roster.")
        return group

    def _private_roster(self, terminal: Terminal, channel: str) -> List[str]:
        members = self.store.private_group_members(channel, terminal.terminal_id)
        if not members:
            raise NotPermittedError("This terminal cannot access that private group.")
        return members

    def _private_recipients(self, terminal: Terminal, channel: str) -> List[Terminal]:
        roster = self._private_roster(terminal, channel)
        return self._excluding(
            [member for member in self.directory.reachable() if member.terminal_id in roster], terminal,
        )

    # Sending

    def send(self, sender: Terminal, request: SendRequest) -> List[Dict[str, Any]]:
        """Send everything in the composer. Every block is parsed and routed before any is stored."""
        self._refuse_during_cutoff()
        if len(request.text) > MAX_CONTENT:
            raise PatError(f"A message may hold at most {MAX_CONTENT} characters.")
        plans, line = self._plan(sender, request)
        results = [self._post(sender, request, *plan) for plan in plans]
        if line and line.terminal_id != sender.terminal_id:
            self.store.set_active_line(sender.terminal_id, line.terminal_id)
        self.release_held()
        return [self.describe(message_id) for message_id in results]

    def _plan(self, sender: Terminal, request: SendRequest) -> tuple:
        """Return what each block would post, and the line the terminal ends on."""
        utterances = parse_composer(request.text)
        request_id = request.request_id or uuid.uuid4().hex
        line: Optional[Terminal] = None
        plans = []
        for index, utterance in enumerate(utterances):
            recipients, channel, line = self._route(sender, request, utterance, line)
            key = request_id if len(utterances) == 1 else f"{request_id}#{index}"
            plans.append((utterance, recipients, channel, key))
        return plans, line

    def _refuse_during_cutoff(self) -> None:
        cutoff = self.store.active_controls(ControlKind.CUTOFF)
        if cutoff:
            raise CommsCutoffError(f"The emergency cutoff is engaged: {cutoff[0]['reason']}")

    def _route(
        self, sender: Terminal, request: SendRequest, utterance: Utterance, line: Optional[Terminal]
    ) -> tuple:
        """Return the recipients, the group channel if any, and the new active line."""
        channel = MESH_CHANNEL if utterance.broadcast else utterance.channel
        named = utterance.target
        if not channel and not named:
            channel, named = request.channel, request.to
        if channel:
            return self._channel_recipients(sender, request, channel), channel, line
        if not named:
            return self._excluding([line or self.active_line(sender)], sender), "", line
        recipients = self.directory.resolve(named)
        return self._excluding(recipients, sender), "", recipients[0] if len(recipients) == 1 else line

    @staticmethod
    def _excluding(recipients: List[Terminal], sender: Terminal) -> List[Terminal]:
        recipients = [item for item in recipients if item.terminal_id != sender.terminal_id]
        if not recipients:
            raise PatError("A terminal cannot message itself.")
        return recipients

    def _channel_recipients(self, sender: Terminal, request: SendRequest, channel: str) -> List[Terminal]:
        if request.kind == MessageKind.HAIL.value:
            raise PatError("A hail goes to one person, not a channel.")
        if channel.startswith(PRIVATE_GROUP_PREFIX):
            return self._private_recipients(sender, channel)
        members = self.directory.members(channel)
        if not members:
            raise UnknownTerminalError(f"There is no channel '{channel}'.")
        if channel not in self.directory.channels_for(sender):
            raise NotPermittedError(f"This terminal is not a member of '{channel}'.")
        return [item for item in members if item.terminal_id != sender.terminal_id]

    def _post(
        self,
        sender: Terminal,
        request: SendRequest,
        utterance: Utterance,
        recipients: List[Terminal],
        channel: str,
        request_id: str,
    ) -> str:
        crosses_space = any(item.is_ground != sender.is_ground for item in recipients)
        message = Message(
            message_id=uuid.uuid4().hex,
            request_id=request_id,
            sender_terminal=sender.terminal_id,
            sender_label=sender.display_name,
            kind=request.kind,
            priority=request.priority,
            request_class=request.request_class,
            content=f"Arbitration required: {utterance.body}" if utterance.arbitration else utterance.body,
            created_at=utcnow(),
            channel=channel,
            relayed_by="Aurora" if request.via_aurora else "",
            expires_at=self._expiry(request),
            one_way_light_time_s=ONE_WAY_LIGHT_TIME_S if crosses_space else 0.0,
        )
        pings = self._pings(message, recipients)
        deliveries = [
            {"terminal_id": item.terminal_id, "ping": pings.get(item.terminal_id, ""), "reason": "accepted"}
            for item in recipients
        ]
        if not self.store.add_message(message, deliveries):
            return self._repeat_of(message)
        if utterance.arbitration and channel == MESH_CHANNEL:
            self.store.open_control(ControlKind.ARBITRATION, sender.terminal_id, utterance.body)
        self.store.audit(
            sender.terminal_id, "send", message.message_id, kind=message.kind, priority=message.priority,
            request_class=message.request_class, channel=channel, recipients=len(deliveries),
            relayed_by=message.relayed_by,
        )
        return message.message_id

    def _repeat_of(self, message: Message) -> str:
        """Return the message a repeated request id already sent, refusing a changed one."""
        earlier = self.store.message_for_request(message.sender_terminal, message.request_id) or {}
        same = all(earlier.get(key) == getattr(message, key) for key in ("content", "channel", "kind", "parent_id"))
        if not same:
            raise ConflictError("That request id was already used for a different message.")
        return earlier["message_id"]

    @staticmethod
    def _expiry(request: SendRequest) -> str:
        ttl = request.ttl_seconds
        if ttl is None and request.kind == MessageKind.HAIL.value:
            ttl = HAIL_TTL_SECONDS
        if ttl is None:
            return ""
        if not 1 <= ttl <= MAX_TTL_SECONDS:
            raise PatError(f"ttl_seconds must be between 1 and {MAX_TTL_SECONDS}.")
        return (datetime.now(timezone.utc) + timedelta(seconds=ttl)).isoformat()

    def _pings(self, message: Message, recipients: List[Terminal]) -> Dict[str, str]:
        """Decide who is interrupted, and why. Everyone else finds the message in their digest."""
        if message.priority == Priority.P1.value:
            return {item.terminal_id: "P1" for item in recipients}
        if message.priority == Priority.P3.value:
            return {}
        if not message.channel:
            return {item.terminal_id: "direct" for item in recipients}
        return self._channel_pings(message, recipients)

    def _channel_pings(self, message: Message, recipients: List[Terminal]) -> Dict[str, str]:
        """Ping the people a channel message names, and those whose focus terms it contains."""
        named = self.directory.mentioned(message.content)
        preferences = self.store.preferences()
        lowered = message.content.lower()
        pings: Dict[str, str] = {}
        for item in recipients:
            focus = preferences.get(item.terminal_id, {}).get("focus_terms", [])
            if item.terminal_id in named:
                pings[item.terminal_id] = "mention"
            elif any(term.lower() in lowered for term in focus):
                pings[item.terminal_id] = "focus"
        return pings

    # Delivery

    def _hold_reason(self, record: Dict[str, Any], cutoff: bool, stillness: bool, saved: Dict[str, str]) -> str:
        """Return why a queued delivery must keep waiting, or an empty string."""
        if cutoff:
            return "emergency cutoff"
        message = record["message"]
        if message["priority"] == Priority.P1.value:
            return ""
        recipient = self.directory.get(record["delivery"]["recipient_terminal"])
        aurora = self.directory.aurora().terminal_id
        calls_arbitration = message["content"].startswith("Arbitration required:")
        about_arbitration = message["channel"] == MESH_CHANNEL and calls_arbitration
        if stillness and not about_arbitration and aurora not in (message["sender_terminal"], recipient.terminal_id):
            return "stillness: arbitration is open"
        if saved.get(recipient.terminal_id, recipient.default_availability) == Availability.DND.value:
            return "do not disturb"
        return ""

    def release_held(self) -> int:
        """Deliver everything that no longer has a reason to wait."""
        self.store.expire_due(utcnow())
        cutoff = bool(self.store.active_controls(ControlKind.CUTOFF))
        stillness = bool(self.store.active_controls(ControlKind.ARBITRATION))
        saved = self.store.availabilities()
        delivered = []
        for record in self.store.queued():
            message_id, terminal_id = record["message"]["message_id"], record["delivery"]["recipient_terminal"]
            reason = self._hold_reason(record, cutoff, stillness, saved)
            if reason:
                self.store.set_hold_reason(message_id, terminal_id, reason)
            elif self.store.advance(message_id, terminal_id, DeliveryState.DELIVERED):
                delivered.append(record)
        self._ask_for_replies(delivered, saved)
        return len(delivered)

    def _ask_for_replies(self, records: List[Dict[str, Any]], saved: Dict[str, str]) -> None:
        """Hand pinged traffic to station recipients, a bounded number per message."""
        asked: Dict[str, int] = {}
        for record in records:
            message, delivery = record["message"], record["delivery"]
            # Private group bodies and history stay at the terminals, outside the live model adapter.
            if message["channel"].startswith(PRIVATE_GROUP_PREFIX):
                continue
            recipient = self.directory.get(delivery["recipient_terminal"])
            hidden = saved.get(recipient.terminal_id, recipient.default_availability) == Availability.INVISIBLE.value
            wants_reply = delivery["ping"] and not message["auto_generated"]
            count = asked.get(message["message_id"], 0)
            if recipient.agent_id and wants_reply and not hidden and count < MAX_LIVE_REPLIES:
                asked[message["message_id"]] = count + 1
                self.replies.add(self._executor.submit(self._answer, message, recipient))

    def _answer(self, message: Dict[str, Any], recipient: Terminal) -> None:
        """Get the recipient's own live answer, or record that only the terminal received it."""
        try:
            manifest = self.runtime.manifests[recipient.agent_id or ""]
            text = asyncio.run(self._live_text(manifest, message, recipient))
            if self.store.active_controls(ControlKind.CUTOFF):
                return
            if text is None:
                self.store.advance(message["message_id"], recipient.terminal_id, DeliveryState.ACKNOWLEDGED, AUTO_ACK)
                return
            self.reply(recipient, message["message_id"], text, auto_generated=True)
        except PatError as exc:
            logger.info("PAT reply was not recorded: %s", type(exc).__name__)
        except Exception:
            logger.exception("PAT reply failed")
            self.store.advance(
                message["message_id"], recipient.terminal_id, DeliveryState.FAILED, "the recipient could not answer"
            )

    async def _live_text(
        self, manifest: AgentManifest, message: Dict[str, Any], recipient: Terminal
    ) -> Optional[str]:
        origin = self.directory.get(message["sender_terminal"])
        source = f"{message['sender_label']} ({'Earth-side' if origin.is_ground else 'aboard the station'})"
        if message["relayed_by"]:
            source += f", relayed word for word by {message['relayed_by']}"
        history = [
            {"payload": {"sender_name": item["sender_label"], "content": item["content"]}}
            for item in self._history_for(message, recipient)
        ]
        return await self.runtime.live_reply(manifest, f"From {source}: {message['content']}", history)

    def _history_for(self, message: Dict[str, Any], recipient: Terminal) -> List[Dict[str, Any]]:
        """Return only the thread this message belongs to, never another conversation."""
        if message["channel"]:
            items = self.store.channel_messages(message["channel"], recipient.terminal_id, 12)
        else:
            items = self.store.conversation(message["sender_terminal"], recipient.terminal_id)
        return [item for item in items if item["message_id"] != message["message_id"]]

    # Receipts

    def _received(self, terminal: Terminal, message_id: str) -> Dict[str, Any]:
        message = self.store.message(message_id)
        mine = [
            item for item in self.store.deliveries_of(message_id)
            if item["recipient_terminal"] == terminal.terminal_id and item["delivered_at"]
        ]
        if not message or not mine:
            raise UnknownTerminalError("No such message reached this terminal.")
        return message

    def acknowledge(self, terminal: Terminal, message_id: str) -> Dict[str, Any]:
        """Record that the owner has seen a message."""
        return self._receipt(terminal, message_id, DeliveryState.ACKNOWLEDGED, "seen by the recipient")

    def defer(self, terminal: Terminal, message_id: str, reason: str) -> Dict[str, Any]:
        """Record that the owner will answer later."""
        return self._receipt(terminal, message_id, DeliveryState.DEFERRED, reason or "deferred by the recipient")

    def _receipt(self, terminal: Terminal, message_id: str, state: DeliveryState, reason: str) -> Dict[str, Any]:
        message = self._received(terminal, message_id)
        if not self.store.advance(message_id, terminal.terminal_id, state, reason):
            raise ConflictError("That message can no longer change to this state.")
        self.store.audit(terminal.terminal_id, state.value, message_id)
        return message

    def reply(
        self, terminal: Terminal, message_id: str, text: str, request_id: str = "", auto_generated: bool = False
    ) -> Dict[str, Any]:
        """Answer a message on its own line: privately if it was direct, in the channel if it was not."""
        self._refuse_during_cutoff()
        original = self._received(terminal, message_id)
        if not text.strip() or len(text) > MAX_CONTENT:
            raise PatError(f"A reply needs between 1 and {MAX_CONTENT} characters.")
        channel = original["channel"]
        answer = Message(
            message_id=uuid.uuid4().hex,
            request_id=request_id or uuid.uuid4().hex,
            sender_terminal=terminal.terminal_id,
            sender_label=terminal.display_name,
            kind=MessageKind.REPLY.value,
            priority=original["priority"],
            request_class=RequestClass.QUESTION.value,
            content=text.strip(),
            created_at=utcnow(),
            channel=channel,
            parent_id=message_id,
            one_way_light_time_s=original["one_way_light_time_s"],
            auto_generated=auto_generated,
        )
        deliveries = [
            {
                "terminal_id": item.terminal_id,
                "ping": "reply" if item.terminal_id == original["sender_terminal"] else "",
                "reason": "accepted",
            }
            for item in self._reply_recipients(terminal, original)
        ]
        if not self.store.add_message(answer, deliveries):
            return self.describe(self._repeat_of(answer))
        self.store.advance(message_id, terminal.terminal_id, DeliveryState.RESPONDED, "answered", answer.message_id)
        self.store.audit(terminal.terminal_id, "reply", answer.message_id, parent=message_id, model=auto_generated)
        self.release_held()
        return self.describe(answer.message_id)

    def _reply_recipients(self, terminal: Terminal, original: Dict[str, Any]) -> List[Terminal]:
        if not original["channel"]:
            return [self.directory.get(original["sender_terminal"])]
        channel = original["channel"]
        if channel.startswith(PRIVATE_GROUP_PREFIX):
            return self._private_recipients(terminal, channel)
        members = self.directory.members(channel)
        return [item for item in members if item.terminal_id != terminal.terminal_id]

    # Reading

    def describe(self, message_id: str) -> Dict[str, Any]:
        """Return a message with every recipient's delivery state."""
        message = self.store.message(message_id)
        if not message:
            raise UnknownTerminalError("No such message.")
        deliveries = [
            {**item, "recipient_name": self.directory.name_of(item["recipient_terminal"])}
            for item in self.store.deliveries_of(message_id)
        ]
        return {**message, "deliveries": deliveries, "grants_authority": False}

    def inbox(self, terminal: Terminal, after: int = 0, limit: int = 100) -> List[Dict[str, Any]]:
        """Return what reached this terminal, newest first."""
        self.release_held()
        return self.store.inbox(terminal.terminal_id, after, limit)

    def outbox(self, terminal: Terminal, limit: int = 50) -> List[Dict[str, Any]]:
        """Return what this terminal sent, with the state of each delivery."""
        self.release_held()
        return [self.describe(item["message_id"]) for item in self.store.outbox(terminal.terminal_id, limit)]

    def channel_feed(self, terminal: Terminal, channel: str, limit: int = 100) -> List[Dict[str, Any]]:
        """Return a group channel's messages to one of its members."""
        if channel.startswith(PRIVATE_GROUP_PREFIX):
            self._private_roster(terminal, channel)
        elif channel not in self.directory.channels_for(terminal):
            raise NotPermittedError(f"This terminal is not a member of '{channel}'.")
        self.release_held()
        return self.store.channel_messages(channel, terminal.terminal_id, limit)

    def conversation(self, terminal: Terminal, other: str, limit: int = 100) -> List[Dict[str, Any]]:
        """Return this terminal's direct line with one other terminal."""
        self.release_held()
        counterpart = self.directory.resolve(other)[0]
        return self.store.conversation(terminal.terminal_id, counterpart.terminal_id, limit)

    def digest(self, terminal: Terminal) -> Digest:
        """Sort this terminal's open traffic: interruptions, then replies owed, then the rest."""
        self.release_held()
        digest = Digest()
        for record in self.store.unanswered(terminal.terminal_id, 200):
            message, delivery = record["message"], record["delivery"]
            if message["priority"] == Priority.P1.value or message["kind"] == MessageKind.HAIL.value:
                digest.now.append(record)
            elif delivery["ping"]:
                digest.needs_reply.append(record)
            else:
                digest.ambient.append(record)
        digest.held = self.store.state_counts(recipient=terminal.terminal_id).get(DeliveryState.QUEUED.value, 0)
        digest.awaiting_others = self.store.state_counts(sender=terminal.terminal_id)
        return digest

    def memory_preview(self, terminal: Terminal) -> Dict[str, Any]:
        """Preview this terminal's own threads. It never reads another terminal's memory."""
        self.release_held()
        threads = []
        for other in self.store.counterparts(terminal.terminal_id)[:20]:
            latest = self.store.conversation(terminal.terminal_id, other, 1)
            if latest:
                threads.append(
                    {
                        "terminal_id": other,
                        "with": self.directory.name_of(other),
                        "last_at": latest[0]["created_at"],
                        "last_from": latest[0]["sender_label"],
                        "excerpt": _shorten(latest[0]["content"]),
                    }
                )
        return {"standing_thread": terminal.thread, "threads": threads}

    # Controls

    def engage_cutoff(self, actor: str, reason: str) -> Dict[str, Any]:
        """Stop all mesh traffic. This stops messages only; it is not simulation containment."""
        control = self.store.open_control(ControlKind.CUTOFF, actor, reason)
        self.store.audit(actor, "cutoff_engaged", str(control["control_id"]), reason=reason)
        return control

    def release_cutoff(self, actor: str, resolution: str) -> int:
        """Resume traffic and deliver what was held. Return how many messages were delivered."""
        active = self.store.active_controls(ControlKind.CUTOFF)
        if not active:
            raise ConflictError("The emergency cutoff is not engaged.")
        self._close(active[0]["control_id"], actor, resolution, "cutoff_released")
        return self.release_held()

    def resolve_arbitration(self, control_id: int, actor: str, resolution: str) -> int:
        """Close an arbitration. Stillness ends when the last one closes."""
        if control_id not in {item["control_id"] for item in self.store.active_controls(ControlKind.ARBITRATION)}:
            raise ConflictError("That arbitration is not open.")
        self._close(control_id, actor, resolution, "arbitration_resolved")
        return self.release_held()

    def _close(self, control_id: int, actor: str, resolution: str, action: str) -> None:
        if not self.store.close_control(control_id, actor, resolution):
            raise ConflictError("Someone else already closed it.")
        self.store.audit(actor, action, str(control_id), resolution=resolution)

    def controls_view(self) -> Dict[str, Any]:
        """Return the open cutoff and arbitrations, without the login that opened them."""
        def public(item: Dict[str, Any]) -> Dict[str, Any]:
            return {key: item[key] for key in ("control_id", "kind", "reason", "opened_at")}

        cutoff = self.store.active_controls(ControlKind.CUTOFF)
        arbitrations = self.store.active_controls(ControlKind.ARBITRATION)
        return {
            "cutoff": public(cutoff[0]) if cutoff else None,
            "arbitrations": [public(item) for item in arbitrations],
            "stillness": bool(arbitrations),
        }

    def health(self) -> Dict[str, Any]:
        """Return measured mesh figures. Nothing here is estimated."""
        return {
            "terminals_reachable": len(self.directory.reachable()),
            "agents_loaded": len(self.runtime.manifests),
            "live_replies_available": self.runtime.live_adapter.available(),
            "deliveries_by_state": self.store.state_counts(include_private=False),
            **self.controls_view(),
        }
