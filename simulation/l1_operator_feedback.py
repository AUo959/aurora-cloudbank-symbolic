#!/usr/bin/env python3
"""Let what happens aboard the station change what the Earth-side operator does.

Parts wear out aboard. The station finds the wear at its next inspection, orders a replacement by message, and Earth
loads it on the next ship. Growth proposals go the other way, and the station can refuse them.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import Counter
from dataclasses import asdict, dataclass
from math import ceil
from typing import Any, Dict, List, Optional, Protocol, Tuple

from l1_operator import OperatorSimulation, Shipment
from l1_operator_cargo import CargoOperatorSimulation, CargoPlan
from l1_operator_model import OperatorScenario, SupplyLine
from l1_runtime import OrionL1Runtime

STUDY_YEAR_DAYS = 360
INSPECTION_EVENT = "maintenance_queue_progress"
INSPECTION_CHANCE = 0.20
LIFE_SUPPORT = "life_support"
ORDERED = "ordered"
SCHEDULED = "scheduled"
STATION = "station"
EARTH = "earth"


@dataclass(frozen=True)
class PartPool:
    """One system's replacement part: its mass and how many wear out in a study year."""

    system: str
    kg: float
    renewals_per_year: float


@dataclass(frozen=True)
class PartsPlan:
    """What wears out, how many days of parts the station starts with, and who decides what is sent."""

    pools: Tuple[PartPool, ...]
    shelf_days: int
    supply: str = ORDERED

    def validate(self) -> None:
        """Reject a plan the station cannot run."""
        if self.shelf_days < 0 or any(min(pool.kg, pool.renewals_per_year) <= 0 for pool in self.pools):
            raise ValueError("parts need a mass and a rate, and the shelf cannot be negative")
        if self.supply not in (ORDERED, SCHEDULED):
            raise ValueError("unsupported parts supply")


class StationLink(Protocol):
    """How the operator hears from the station."""

    def inspected(self, simulation: OperatorSimulation) -> bool:
        """Return whether maintenance moved forward today."""

    def send(self, day: int, receiver: str, body: Dict[str, Any]) -> None:
        """Queue one message."""

    def collect(self, day: int, receiver: str) -> List[Dict[str, Any]]:
        """Return messages that have arrived and were not read before."""


class LocalLink:
    """Stand in for the station runtime: random inspections, and mail read the day after it is sent."""

    def __init__(self) -> None:
        """Start with no mail."""
        self.mail: List[Tuple[int, str, Dict[str, Any]]] = []

    def inspected(self, simulation: OperatorSimulation) -> bool:
        """Draw an inspection at the runtime's own rate."""
        return simulation._draw("inspection", simulation.day) < INSPECTION_CHANCE  # pylint: disable=protected-access

    def send(self, day: int, receiver: str, body: Dict[str, Any]) -> None:
        """Queue one message."""
        self.mail.append((day, receiver, body))

    def collect(self, day: int, receiver: str) -> List[Dict[str, Any]]:
        """Return mail sent before today."""
        arrived = [item for item in self.mail if item[0] < day and item[1] == receiver]
        self.mail = [item for item in self.mail if item not in arrived]
        return [body for _, _, body in arrived]


class RuntimeLink:
    """Use the live station's maintenance events and its own communications queue."""

    def __init__(self, runtime: OrionL1Runtime) -> None:
        """Bind to an initialized run."""
        self.runtime = runtime
        self.read: set[str] = set()

    def inspected(self, _simulation: OperatorSimulation) -> bool:
        """Return whether the station's maintenance queue advanced on this tick."""
        tick = self.runtime.state.manifest.tick
        return any(
            event["kind"] == INSPECTION_EVENT and event["tick"] == tick for event in self.runtime.state.events[-3:]
        )

    def send(self, _day: int, receiver: str, body: Dict[str, Any]) -> None:
        """Queue one message in the station's communications. It carries no authority to act."""
        latency = self.runtime.baseline["orbital_locus"]["communications_latency"]
        to_station = receiver == STATION
        self.runtime.state.communications.append(
            {
                "message_id": str(uuid.uuid4()),
                "tick": self.runtime.state.manifest.tick,
                "direction": "earth_to_orion" if to_station else "station_to_earth",
                "sender_id": "earth.operator" if to_station else "station.maintenance",
                "sender_name": "Earth operator" if to_station else "Station maintenance",
                "origin": "Earth" if to_station else "Orion Station",
                "target": None,
                "content": json.dumps(body, sort_keys=True),
                "status": "queued",
                "delivery_resolution": latency["delivery_resolution"],
                "modeled_one_way_light_time_seconds": latency["modeled_one_way_light_time_seconds"],
                "latency_certainty": latency["certainty"],
                "automatic_l1_action": False,
                "canon_status": "run_state",
            }
        )

    def collect(self, _day: int, receiver: str) -> List[Dict[str, Any]]:
        """Return messages the runtime has delivered since the last read."""
        sender, status = {
            STATION: ("earth.operator", "delivered_to_station"),
            EARTH: ("station.maintenance", "delivered_to_earth"),
        }[receiver]
        bodies = []
        for message in self.runtime.state.communications:
            fresh = message["message_id"] not in self.read and message["status"] == status
            if fresh and message["sender_id"] == sender:
                self.read.add(message["message_id"])
                bodies.append(json.loads(message["content"]))
        return bodies


class FeedbackOperatorSimulation(CargoOperatorSimulation):
    """Operator run in which the station inspects, orders parts and answers proposals."""

    def __init__(
        self,
        scenario: OperatorScenario,
        plan: CargoPlan,
        parts: PartsPlan,
        ledger: Optional[Any] = None,
        link: Optional[StationLink] = None,
    ) -> None:
        """Stock the station's shelf and open the line to Earth."""
        parts.validate()
        super().__init__(scenario, plan, ledger)
        self.parts = parts
        self.link = link or LocalLink()
        self.pools = {pool.system: pool for pool in parts.pools}
        self.shelf = Counter({name: ceil(self._demand(name, parts.shelf_days)) for name in self.pools})
        self.worn: List[str] = []
        self.waiting: List[Tuple[str, int]] = []
        self.orders: List[str] = []
        self.sent_by_schedule: Counter[str] = Counter()
        self.parts_in_flight: List[Tuple[Shipment, List[str]]] = []
        self.waits: Dict[str, List[int]] = {name: [] for name in self.pools}
        self.awaiting_reply = False

    def step(self, day: int) -> None:
        """Read the mail and inspect the station before the ordinary operator day."""
        self.day = day
        self._read_mail()
        self._wear_out()
        if self.link.inspected(self):
            self._inspect()
        super().step(day)

    def summary(self) -> Dict[str, Any]:
        """Add the parts account to the operator summary."""
        waits = {name: days + self._open_waits(name) for name, days in self.waits.items()}
        return {
            **super().summary(),
            "parts_replaced": sum(len(days) for days in self.waits.values()),
            "faults_still_waiting": len(self.waiting),
            "faults_that_waited": sum(1 for days in waits.values() for wait in days if wait),
            "longest_wait_days": {name: max(days, default=0) for name, days in waits.items()},
        }

    def digest(self) -> str:
        """Bind the parts plan and the shelf into the replay digest."""
        accounts = json.dumps([asdict(self.parts), sorted(self.shelf.items()), self.waiting], sort_keys=True)
        return hashlib.sha256(f"{super().digest()}:{accounts}".encode("utf-8")).hexdigest()

    def _demand(self, system: str, days: int) -> float:
        """Return how many parts a system uses on average in this many days."""
        return self.pools[system].renewals_per_year * days / STUDY_YEAR_DAYS

    def _open_waits(self, system: str) -> List[int]:
        return [self.day - found for name, found in self.waiting if name == system]

    def _wear_out(self) -> None:
        """Wear is real before anyone knows about it."""
        self.worn += [name for name in self.pools if self._draw("wear", name, self.day) < self._demand(name, 1)]

    def _inspect(self) -> None:
        """Find the wear, fit what is on the shelf and order a replacement for each part."""
        found, self.worn = self.worn, []
        for system in found:
            self._log("station", "fault_found", system=system)
            self.waiting.append((system, self.day))
            if self.parts.supply == ORDERED:
                self.link.send(self.day, EARTH, {"kind": "part_order", "system": system})
        self._fit_parts()

    def _fit_parts(self) -> None:
        """Fit parts from the shelf, oldest fault first."""
        still_waiting = []
        for system, found in self.waiting:
            if self.shelf[system]:
                self.shelf[system] -= 1
                self.waits[system].append(self.day - found)
            else:
                still_waiting.append((system, found))
        self.waiting = still_waiting

    def _read_mail(self) -> None:
        """Let each side act on what has reached it."""
        for body in self.link.collect(self.day, EARTH):
            if body["kind"] == "part_order":
                self.orders.append(body["system"])
            else:
                self._hear_answer(body)
        for body in self.link.collect(self.day, STATION):
            self._answer_proposal(body)

    def _propose_expansion(self) -> None:
        """Send the next growth wave as a message and wait for the station's answer."""
        busy = self.awaiting_reply or any(item.reason == "expansion" for item in self.requests.values())
        if busy or not self.pending_waves:
            return
        size = self.pending_waves[0]
        target = len(self.staffing.seats) + size
        self.awaiting_reply = True
        self._log("operator.direction", "expansion_proposed", people=size, target=target)
        self.link.send(self.day, STATION, {"kind": "expansion_proposal", "people": size, "target": target})

    def _refusal(self, target: int) -> Optional[str]:
        """Return why the station would refuse to grow, if it would."""
        if self._cover_days(self.scenario.food.store_kg, target) < self.scenario.longest_planned_gap():
            return "food_store_too_small"
        if any(system == LIFE_SUPPORT for system, _ in self.waiting):
            return "life_support_waiting_for_parts"
        return None

    def _answer_proposal(self, body: Dict[str, Any]) -> None:
        reason = self._refusal(body["target"])
        kind = "expansion_declined" if reason else "expansion_accepted"
        self._log("station", kind, target=body["target"], reason=reason)
        self.link.send(self.day, EARTH, {"kind": kind, "people": body["people"]})

    def _hear_answer(self, body: Dict[str, Any]) -> None:
        """Open the new posts only once the station's yes has reached Earth."""
        self.awaiting_reply = False
        if body["kind"] == "expansion_accepted":
            self.pending_waves.pop(0)
            for _ in range(body["people"]):
                self._open_expansion_post()

    def _launch(self, line: SupplyLine) -> None:
        """Put parts on the ship out of the mass already set aside for spares."""
        before = len(self.shipments)
        super()._launch(line)
        for shipment in self.shipments[before:]:
            if line.carries_stock:
                self.parts_in_flight.append((shipment, self._load_parts(shipment.other_kg.get("spares", 0.0))))

    def _load_parts(self, room_kg: float) -> List[str]:
        """Load the oldest needs first, stopping at the first that does not fit."""
        if self.parts.supply == SCHEDULED:
            self._add_scheduled_parts()
        loaded = []
        while self.orders and self.pools[self.orders[0]].kg <= room_kg:
            loaded.append(self.orders.pop(0))
            room_kg -= self.pools[loaded[-1]].kg
        return loaded

    def _add_scheduled_parts(self) -> None:
        """Send what an average station would have used by now, knowing nothing of this one."""
        for system in self.pools:
            due = int(self._demand(system, self.day)) - self.sent_by_schedule[system]
            self.sent_by_schedule[system] += due
            self.orders += [system] * due

    def _unload(self, shipment: Shipment) -> Dict[str, float]:
        detail = super()._unload(shipment)
        for flown, parts in self.parts_in_flight:
            if flown is shipment:
                self.shelf.update(parts)
        self.parts_in_flight = [item for item in self.parts_in_flight if item[0] is not shipment]
        self._fit_parts()
        return detail


__all__ = [
    "ORDERED",
    "SCHEDULED",
    "FeedbackOperatorSimulation",
    "LocalLink",
    "PartPool",
    "PartsPlan",
    "RuntimeLink",
]
