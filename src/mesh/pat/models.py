"""Vocabulary, errors and records shared by the Personal Access Terminal modules."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

MAX_CONTENT = 4000


class Availability(str, Enum):
    """What the terminal's owner has chosen to show."""

    AVAILABLE = "Available"
    DND = "DND"
    INVISIBLE = "Invisible"


class DeliveryState(str, Enum):
    """How far one message got with one recipient. Each state is a separate fact."""

    QUEUED = "queued"
    DELIVERED = "delivered"
    ACKNOWLEDGED = "acknowledged"
    DEFERRED = "deferred"
    RESPONDED = "responded"
    EXPIRED = "expired"
    FAILED = "failed"


# Which earlier states each state may follow. Anything else is refused.
ALLOWED_FROM: Dict[DeliveryState, tuple] = {
    DeliveryState.DELIVERED: (DeliveryState.QUEUED,),
    DeliveryState.ACKNOWLEDGED: (DeliveryState.DELIVERED, DeliveryState.DEFERRED),
    DeliveryState.DEFERRED: (DeliveryState.DELIVERED, DeliveryState.ACKNOWLEDGED),
    DeliveryState.RESPONDED: (DeliveryState.DELIVERED, DeliveryState.ACKNOWLEDGED, DeliveryState.DEFERRED),
    DeliveryState.EXPIRED: (DeliveryState.QUEUED, DeliveryState.DELIVERED),
    DeliveryState.FAILED: (DeliveryState.QUEUED, DeliveryState.DELIVERED),
}


class Priority(str, Enum):
    """P1 interrupts and passes DND, P2 is standard, P3 never pings."""

    P1 = "P1"
    P2 = "P2"
    P3 = "P3"


class MessageKind(str, Enum):
    """What sort of traffic a message is."""

    MESSAGE = "message"
    HAIL = "hail"
    REPLY = "reply"


class RequestClass(str, Enum):
    """What the sender is asking for. None of these carries authority to act."""

    QUESTION = "question"
    RELAY = "relay"
    STRATEGIC_DIRECTION = "strategic_direction"
    DEVELOPMENT_REQUEST = "development_request"


class ControlKind(str, Enum):
    """Mesh-wide conditions that hold or stop traffic."""

    CUTOFF = "cutoff"
    ARBITRATION = "arbitration"


class PatError(ValueError):
    """Base class for refusals the caller can act on."""

    status_code = 422


class MeshSyntaxError(PatError):
    """The composer text is not valid mesh syntax."""


class UnknownTerminalError(PatError):
    """No reachable terminal answers to that name."""

    status_code = 404


class NotPermittedError(PatError):
    """The terminal may not see or change that record."""

    status_code = 403


class ConflictError(PatError):
    """The request contradicts what is already recorded."""

    status_code = 409


class CommsCutoffError(PatError):
    """The emergency cutoff is engaged, so nothing is accepted."""

    status_code = 423


@dataclass(frozen=True)
class Terminal:
    """One addressable terminal, station-side or ground-side."""

    terminal_id: str
    display_name: str
    segment: str = "station"
    agent_id: Optional[str] = None
    role: str = ""
    thread: Optional[str] = None
    channels: tuple = ()
    default_availability: str = Availability.AVAILABLE.value

    @property
    def is_ground(self) -> bool:
        """Return true when the terminal sits on Earth rather than the station."""
        return self.segment == "ground"


@dataclass
class Message:
    """One message as stored. `sender_label` is what recipients are shown."""

    message_id: str
    request_id: str
    sender_terminal: str
    sender_label: str
    kind: str
    priority: str
    request_class: str
    content: str
    created_at: str
    channel: str = ""
    relayed_by: str = ""
    parent_id: str = ""
    expires_at: str = ""
    one_way_light_time_s: float = 0.0
    auto_generated: bool = False

    def to_dict(self) -> Dict[str, Any]:
        """Return the message as plain JSON types."""
        return asdict(self)


@dataclass
class SendRequest:
    """A terminal's request to send whatever is in its composer."""

    text: str
    to: Optional[str] = None
    channel: Optional[str] = None
    kind: str = MessageKind.MESSAGE.value
    priority: str = Priority.P2.value
    request_class: str = RequestClass.QUESTION.value
    request_id: str = ""
    ttl_seconds: Optional[int] = None
    via_aurora: bool = False


class TerminalPreferences(BaseModel):
    """What an owner may design about their own terminal."""

    model_config = ConfigDict(extra="forbid")

    theme: str = Field(default="slate", pattern="^(slate|celestial|aurora|paper)$")
    layout: str = Field(default="console", pattern="^(console|focus|wide)$")
    text_scale: float = Field(default=1.0, ge=0.9, le=1.6)
    high_contrast: bool = False
    reduced_motion: bool = False
    hail_tone: str = Field(default="chirp", pattern="^(chirp|low|silent)$")
    signature: str = Field(default="", max_length=80)
    focus_terms: List[str] = Field(default_factory=list, max_length=12)


@dataclass
class Digest:
    """A terminal's traffic, sorted by what needs its owner first."""

    now: List[Dict[str, Any]] = field(default_factory=list)
    needs_reply: List[Dict[str, Any]] = field(default_factory=list)
    ambient: List[Dict[str, Any]] = field(default_factory=list)
    held: int = 0
    awaiting_others: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Return the digest as plain JSON types."""
        return asdict(self)
