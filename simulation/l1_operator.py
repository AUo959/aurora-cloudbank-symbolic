#!/usr/bin/env python3
"""Deterministic simulation of the Earth-side institution that operates Orion.

The operator recruits, launches supplies and proposes growth. The station
decides whether to accept. Desks are functions, never people, and nothing here
is canon: every output is run state.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from l1_operator_model import DAYS_PER_YEAR, OperatorScenario, SupplyLine
from l1_runtime_types import GovernanceReceipt
from l1_staffing import (
    PersonnelRecord,
    StaffingDemand,
    StaffingRunState,
    StaffingSeatRecord,
    apply_staffing_decision,
    plan_staffing_action,
    transfer_personnel_from_orion,
)

DIVISIONS = ("Operations", "Engineering", "Science", "Medical", "Security", "Comms/Data")
ROLE = "background_institutional_crew"


@dataclass
class PostRequest:
    """One station request for a person, tracked until they arrive."""

    seat: str
    division: str
    reason: str
    raised_day: int
    approved_day: Optional[int] = None


@dataclass
class Shipment:
    """One launched vessel."""

    line: str
    arrival_day: int
    food_kg: float
    other_kg: Dict[str, float] = field(default_factory=dict)
    passengers: List[PostRequest] = field(default_factory=list)


@dataclass
class Occupant:
    """Tour clock for the person holding a seat."""

    personnel_id: str
    tour_end: int
    early_exit: int


@dataclass
class RunTotals:
    """Counters that accumulate over a run."""

    food_kg: float
    min_cover_days: float = math.inf
    short_days: int = 0
    first_short_day: Optional[int] = None
    vacant_person_days: int = 0
    overdue_person_days: int = 0
    fill_days: List[int] = field(default_factory=list)


class StandaloneLedger:
    """Keep the staffing ledger when the operator runs without the station runtime."""

    def __init__(self) -> None:
        """Start with no personnel."""
        self.staffing = StaffingRunState()

    def hire(self, demand: StaffingDemand, receipt: GovernanceReceipt, day: int) -> Dict[str, Any]:
        """Fill one seat and return the ledger action."""
        decision = plan_staffing_action(self.staffing, demand)
        return apply_staffing_decision(self.staffing, demand, decision, receipt_id=receipt.receipt_id, tick=day)

    def release(self, personnel_id: str, provenance: str, reason: str, receipt: GovernanceReceipt, day: int) -> None:
        """Transfer one person off the station."""
        transfer_personnel_from_orion(
            self.staffing,
            personnel_id,
            provenance=provenance,
            rationale=reason,
            receipt_id=receipt.receipt_id,
            tick=day,
        )


class OperatorSimulation:
    """Advance the operator and its station one day at a time."""

    def __init__(self, scenario: OperatorScenario, ledger: Optional[Any] = None) -> None:
        """Seat the opening complement and open the ledger."""
        scenario.validate()
        self.scenario = scenario
        self.day = 0
        self.ledger = ledger or StandaloneLedger()
        self.staffing = self.ledger.staffing
        self.occupants: Dict[str, Occupant] = {}
        self.requests: Dict[str, PostRequest] = {}
        self.shipments: List[Shipment] = []
        self.pending_waves = list(scenario.expansion_waves)
        self.events: List[Dict[str, Any]] = []
        self.totals = RunTotals(food_kg=scenario.food.opening_kg)
        for number in range(scenario.initial_complement):
            self._seat_opening_crew(number)

    def run(self) -> Dict[str, Any]:
        """Run the whole horizon and return the summary."""
        for day in range(self.scenario.days):
            self.step(day)
        self.staffing.validate()
        return self.summary()

    def step(self, day: int) -> None:
        """Run one operator day."""
        self.day = day
        self._receive_shipments()
        self._process_exits()
        self._request_reliefs()
        if day % self.scenario.personnel.decision_cycle_days == 0:
            self._review_requests()
            self._propose_expansion()
        for line in self.scenario.lines:
            self._launch(line)
        self._feed_station()

    def summary(self) -> Dict[str, Any]:
        """Return the measured outcome and a replay digest."""
        totals = self.totals
        fills = sorted(totals.fill_days)
        kinds = Counter(event["kind"] for event in self.events)
        return {
            "scenario": self.scenario.name,
            "seed": self.scenario.seed,
            "days": self.scenario.days,
            "complement_start": self.scenario.initial_complement,
            "complement_end": len(self.occupants),
            "food_short_days": totals.short_days,
            "first_food_short_day": totals.first_short_day,
            "min_food_cover_days": round(totals.min_cover_days, 1),
            "vacant_person_days": totals.vacant_person_days,
            "overdue_person_days": totals.overdue_person_days,
            "median_days_to_fill": fills[len(fills) // 2] if fills else None,
            "arrivals": len(fills),
            "event_counts": dict(sorted(kinds.items())),
            "replay_digest": self.digest(),
        }

    def digest(self) -> str:
        """Hash the scenario and ledger so a replay can be checked."""
        payload = {"scenario": asdict(self.scenario), "events": self.events}
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def _draw(self, *parts: object) -> float:
        """Return a replayable number strictly between zero and one."""
        key = ":".join(str(part) for part in (self.scenario.seed, *parts))
        value = int.from_bytes(hashlib.sha256(key.encode("utf-8")).digest()[:8], "big")
        return (value + 1) / (2**64 + 2)

    def _log(self, actor: str, kind: str, **detail: Any) -> None:
        self.events.append({"day": self.day, "actor": actor, "kind": kind, **detail})

    def _seat_opening_crew(self, number: int) -> None:
        """Place one anonymous person with a staggered tour already under way."""
        division = DIVISIONS[number % len(DIVISIONS)]
        seat = f"POST-{number + 1:03d}"
        provenance = f"scenario:{self.scenario.name}:opening-complement"
        record = PersonnelRecord(
            personnel_id=f"background-{number + 1:03d}",
            employment_status="active",
            department=division,
            role=ROLE,
            staffing_seat=seat,
            clearance_envelope=["unassigned_pending_review"],
            shift_status="unmodeled",
            workload_status="unmeasured",
            arrival_provenance=provenance,
        )
        self.staffing.personnel[record.personnel_id] = record
        self.staffing.seats[seat] = StaffingSeatRecord(seat, division, ROLE, "active", provenance)
        served = int(self._draw("served", number) * self.scenario.personnel.tour_days)
        self._start_tour(seat, record.personnel_id, served)

    def _start_tour(self, seat: str, personnel_id: str, served: int = 0) -> None:
        policy = self.scenario.personnel
        early_exit = self.scenario.days + 1
        if policy.early_departure_rate_per_year > 0:
            wait = -math.log(self._draw("early", personnel_id)) * DAYS_PER_YEAR
            early_exit = self.day + 1 + int(wait / policy.early_departure_rate_per_year)
        tour_end = self.day + policy.tour_days - served
        self.occupants[seat] = Occupant(personnel_id, tour_end, early_exit)

    def _receive_shipments(self) -> None:
        """Unload everything that arrives today."""
        arrived = [item for item in self.shipments if item.arrival_day == self.day]
        self.shipments = [item for item in self.shipments if item.arrival_day != self.day]
        for shipment in arrived:
            self._log("station", "shipment_received", line=shipment.line, **self._unload(shipment))
            for request in shipment.passengers:
                self._board(request)

    def _unload(self, shipment: Shipment) -> Dict[str, float]:
        """Store the cargo that fits and report it."""
        stored = min(self.scenario.food.store_kg - self.totals.food_kg, shipment.food_kg)
        self.totals.food_kg += stored
        return {"food_stored_kg": round(stored, 1)}

    def _board(self, request: PostRequest) -> None:
        """Relieve the current holder if there is one, then seat the arrival."""
        if request.seat in self.occupants:
            self._depart(request.seat, "tour_complete_relieved")
        demand = StaffingDemand(
            demand_id=f"{request.seat}:day-{request.raised_day}",
            department=request.division,
            role=ROLE,
            staffing_seat=request.seat,
            provenance=f"operator-run:{self.scenario.name}:{request.reason}",
            required_capabilities=(f"post:{request.seat}",),
            attrition_or_leave=0 if request.reason == "expansion" else 1,
            program_expansion=request.reason == "expansion",
        )
        action = self.ledger.hire(demand, self._receipt("arrival", request.seat), self.day)
        self._start_tour(request.seat, action["personnel_id"])
        del self.requests[request.seat]
        self.totals.fill_days.append(self.day - request.raised_day)
        self._log("station", "crew_joined", seat=request.seat, reason=request.reason)

    def _receipt(self, purpose: str, subject: str) -> GovernanceReceipt:
        """Record that the simulated station consented to a personnel change."""
        return GovernanceReceipt(
            l3_glyph_arbitration=True,
            continuity_and_relay_verification=True,
            l1_human_consent=True,
            receipt_id=f"simulated-{purpose}:{subject}:day-{self.day}",
            provenance=f"operator-run:{self.scenario.name}",
        )

    def _depart(self, seat: str, reason: str) -> None:
        occupant = self.occupants.pop(seat)
        provenance = f"operator-run:{self.scenario.name}"
        self.ledger.release(occupant.personnel_id, provenance, reason, self._receipt("departure", seat), self.day)
        self._log("station", "crew_departed", seat=seat, reason=reason)

    def _process_exits(self) -> None:
        """Let people who must leave early go without waiting for relief."""
        for seat in [key for key, item in self.occupants.items() if item.early_exit <= self.day]:
            self._depart(seat, "early_departure")
            self._raise_request(seat, "vacancy")

    def _request_reliefs(self) -> None:
        """Ask for a relief ahead of each tour end and count people kept late."""
        horizon = self.day + self.scenario.personnel.relief_notice_days
        for seat, occupant in self.occupants.items():
            if occupant.tour_end <= horizon:
                self._raise_request(seat, "relief")
            if occupant.tour_end < self.day:
                self.totals.overdue_person_days += 1

    def _raise_request(self, seat: str, reason: str) -> None:
        if seat in self.requests:
            if reason == "vacancy":
                self.requests[seat].reason = reason
            return
        division = self.staffing.seats[seat].department
        self.requests[seat] = PostRequest(seat, division, reason, self.day)
        self._log("station", "personnel_requested", seat=seat, reason=reason)

    def _review_requests(self) -> None:
        """Approve the oldest requests the personnel function can handle."""
        waiting = [item for item in self.requests.values() if item.approved_day is None]
        for request in waiting[: self.scenario.personnel.approvals_per_cycle]:
            request.approved_day = self.day
            self._log("operator.personnel", "personnel_approved", seat=request.seat)
        if len(waiting) > self.scenario.personnel.approvals_per_cycle:
            deferred = len(waiting) - self.scenario.personnel.approvals_per_cycle
            self._log("operator.personnel", "personnel_deferred", count=deferred)

    def _propose_expansion(self) -> None:
        """Propose the next growth wave; the station accepts or declines it."""
        if not self.pending_waves or any(item.reason == "expansion" for item in self.requests.values()):
            return
        size = self.pending_waves[0]
        target = len(self.staffing.seats) + size
        self._log("operator.direction", "expansion_proposed", people=size, target=target)
        cover = self._cover_days(self.scenario.food.store_kg, target)
        gap = self.scenario.longest_planned_gap()
        if cover < gap:
            detail = {"full_store_days": round(cover, 1), "longest_gap_days": gap}
            self._log("station", "expansion_declined", target=target, **detail)
            return
        self.pending_waves.pop(0)
        self._log("station", "expansion_accepted", target=target)
        for _ in range(size):
            self._open_expansion_post()

    def _open_expansion_post(self) -> None:
        number = len(self.staffing.seats)
        seat = f"POST-{number + 1:03d}"
        division = DIVISIONS[number % len(DIVISIONS)]
        provenance = f"operator-run:{self.scenario.name}:expansion"
        self.staffing.seats[seat] = StaffingSeatRecord(seat, division, ROLE, "active", provenance)
        self._raise_request(seat, "expansion")

    def _launch(self, line: SupplyLine) -> None:
        """Fly the launch due today, or hold everyone ashore if it is cancelled."""
        index = line.launch_index(self.day)
        if index is None:
            return
        if index in line.cancelled_launches:
            self._log("operator.supply", "launch_cancelled", line=line.name, index=index)
            return
        passengers = self._select_passengers(line) if line.carries_crew else []
        shortest, longest = self.scenario.transit_for(line)
        transit = shortest + int(self._draw("transit", line.name, index) * (longest - shortest + 1))
        food_kg, other_kg = self._load_cargo(line) if line.carries_stock else (0.0, {})
        self.shipments.append(Shipment(line.name, self.day + transit, food_kg, other_kg, passengers))
        self._log("operator.supply", "launched", line=line.name, index=index, passengers=len(passengers))

    def _load_cargo(self, _line: SupplyLine) -> Tuple[float, Dict[str, float]]:
        """Return the food and other cargo put on this launch."""
        return min(self.scenario.food.store_kg, self.scenario.load_kg), {}

    def _select_passengers(self, line: SupplyLine) -> List[PostRequest]:
        aboard = {item.seat for shipment in self.shipments for item in shipment.passengers}
        ready = [item for item in self.requests.values() if item.approved_day is not None and item.seat not in aboard]
        ready.sort(key=lambda item: (item.reason != "vacancy", item.raised_day, item.seat))
        return ready[: line.crew_seats or self.scenario.personnel.crew_seats_per_window]

    def _cover_days(self, food_kg: float, people: int) -> float:
        draw = self.scenario.food.daily_draw_kg(people)
        return food_kg / draw if draw else math.inf

    def _feed_station(self) -> None:
        """Draw one day of food and record shortage and vacancy."""
        totals = self.totals
        people = len(self.occupants)
        draw = self.scenario.food.daily_draw_kg(people)
        totals.vacant_person_days += len(self.staffing.seats) - people
        if self.day < self.scenario.settle_days:
            totals.food_kg = max(0.0, totals.food_kg - draw)
            return
        if totals.food_kg + 1e-9 < draw:
            totals.short_days += 1
            if totals.first_short_day is None:
                totals.first_short_day = self.day
                self._log("station", "food_exhausted", people=people)
        totals.food_kg = max(0.0, totals.food_kg - draw)
        totals.min_cover_days = min(totals.min_cover_days, self._cover_days(totals.food_kg, people))


__all__ = ["DIVISIONS", "OperatorSimulation", "Shipment", "StandaloneLedger"]
