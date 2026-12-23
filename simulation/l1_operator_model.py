#!/usr/bin/env python3
"""Scenario inputs for the Earth-side operator of Orion Station."""

from __future__ import annotations

import json
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

MODEL_PATH = Path(__file__).resolve().parents[1] / "config" / "l1_operator_model.json"
DAYS_PER_YEAR = 365.0
DAYS_PER_WEEK = 7.0


def load_operator_model(path: Path = MODEL_PATH) -> Dict[str, Any]:
    """Load the evidence, assumptions and unknowns the simulation runs on."""
    model = json.loads(path.read_text(encoding="utf-8"))
    if model.get("layer") != "L1" or model.get("canon_status") != "run_state":
        raise ValueError("operator model must be L1 run state")
    for function, record in model["functions"].items():
        if not set(record["evidence"]).issubset(model["evidence"]):
            raise ValueError(f"operator function {function} cites unknown evidence")
    return model


def check_transit(transit_days: Tuple[int, int]) -> None:
    """Reject a transit range that is empty or reversed."""
    if not 0 < transit_days[0] <= transit_days[1]:
        raise ValueError("transit range must be positive and ordered")


@dataclass(frozen=True)
class SupplyLine:
    """One recurring launch cadence flown by the operator."""

    name: str
    interval_days: int
    first_launch_day: int = 0
    carries_crew: bool = False
    cancelled_launches: Tuple[int, ...] = ()
    carries_stock: bool = True
    crew_seats: Optional[int] = None
    transit_days: Optional[Tuple[int, int]] = None

    def validate(self) -> None:
        """Reject a cadence that cannot be scheduled."""
        if not self.name or self.interval_days < 1 or self.first_launch_day < 0:
            raise ValueError("supply line needs a name, a positive interval and a start day")
        if self.crew_seats is not None and self.crew_seats < 1:
            raise ValueError("a line that sets crew seats needs at least one")
        if self.transit_days is not None:
            check_transit(self.transit_days)

    def launch_index(self, day: int) -> Optional[int]:
        """Return the launch number scheduled for this day, if any."""
        elapsed = day - self.first_launch_day
        if elapsed < 0 or elapsed % self.interval_days:
            return None
        return elapsed // self.interval_days


@dataclass(frozen=True)
class StationFood:
    """One consumable store and its local production, in kilograms. Water runs reuse it."""

    store_kg: float
    opening_kg: float
    kg_per_person_day: float
    local_kg_per_day: float = 0.0
    local_share: float = 0.0

    def validate(self) -> None:
        """Reject impossible stocks."""
        if self.store_kg <= 0 or self.kg_per_person_day <= 0 or self.local_kg_per_day < 0:
            raise ValueError("food store and ration must be positive")
        if not 0 <= self.opening_kg <= self.store_kg or not 0 <= self.local_share < 1:
            raise ValueError("opening food must fit the store and local share must be below one")

    def daily_draw_kg(self, people: int) -> float:
        """Return food drawn from the store in one day."""
        eaten = people * self.kg_per_person_day
        return max(0.0, eaten * (1 - self.local_share) - self.local_kg_per_day)


@dataclass(frozen=True)
class PersonnelPolicy:
    """How the operator recruits and rotates people."""

    tour_days: int
    crew_seats_per_window: int
    early_departure_rate_per_year: float
    relief_notice_days: int
    decision_cycle_days: int
    approvals_per_cycle: int

    def validate(self) -> None:
        """Reject a policy that can never act."""
        counts = (self.tour_days, self.crew_seats_per_window, self.decision_cycle_days, self.approvals_per_cycle)
        if min(counts) < 1 or self.relief_notice_days < 0 or self.early_departure_rate_per_year < 0:
            raise ValueError("personnel policy values must be positive")


@dataclass(frozen=True)
class OperatorScenario:
    """A complete, replayable description of one operator run."""

    name: str
    seed: int
    days: int
    initial_complement: int
    food: StationFood
    personnel: PersonnelPolicy
    lines: Tuple[SupplyLine, ...]
    transit_days: Tuple[int, int]
    load_kg: float
    expansion_waves: Tuple[int, ...] = ()
    settle_days: int = 0

    def validate(self) -> None:
        """Validate the scenario and everything inside it."""
        if self.days < 1 or self.initial_complement < 1 or self.load_kg <= 0:
            raise ValueError("scenario needs a horizon, a complement and a load")
        if not 0 <= self.settle_days < self.days:
            raise ValueError("the settling period must end inside the run")
        check_transit(self.transit_days)
        self._validate_plan()
        for part in (self.food, self.personnel, *self.lines):
            part.validate()

    def _validate_plan(self) -> None:
        """Reject expansion waves and supply lines that cannot be told apart or acted on."""
        if any(wave < 1 for wave in self.expansion_waves):
            raise ValueError("expansion waves must add people")
        if len({line.name for line in self.lines}) != len(self.lines):
            raise ValueError("supply line names must be unique")

    def longest_planned_gap(self) -> int:
        """Return the worst planned wait between food arrivals."""
        gaps = []
        for line in self.lines:
            if line.carries_stock:
                shortest, longest = self.transit_for(line)
                gaps.append(line.interval_days + longest - shortest)
        return min(gaps, default=self.days)

    def transit_for(self, line: SupplyLine) -> Tuple[int, int]:
        """Return the transit range a line flies, falling back to the cargo route."""
        return line.transit_days or self.transit_days


def personnel_from_model(model: Dict[str, Any]) -> PersonnelPolicy:
    """Build the personnel policy from the declared assumptions."""
    names = [field.name for field in fields(PersonnelPolicy)]
    return PersonnelPolicy(**{name: model["assumptions"][name]["value"] for name in names})


def food_from_model(model: Dict[str, Any]) -> StationFood:
    """Build the food state from the station technical readout."""
    evidence = model["evidence"]
    ration = model["assumptions"]["food_kg_per_person_day"]["value"]
    per_day = evidence["E-COMPLEMENT"]["value"] * ration
    return StationFood(
        store_kg=evidence["E-FOOD-STORE"]["value"] * per_day,
        opening_kg=evidence["E-FOOD-NOW"]["value"] * per_day,
        kg_per_person_day=ration,
        local_kg_per_day=evidence["E-HYDROPONICS"]["value"] / DAYS_PER_WEEK,
    )


def baseline_scenario(
    model: Optional[Dict[str, Any]] = None,
    *,
    seed: int = 42,
    days: int = 1080,
) -> OperatorScenario:
    """Return the station exactly as sourced, with only the major launch line."""
    model = model or load_operator_model()
    evidence = model["evidence"]
    return OperatorScenario(
        name="sourced-baseline",
        seed=seed,
        days=days,
        initial_complement=evidence["E-COMPLEMENT"]["value"],
        food=food_from_model(model),
        personnel=personnel_from_model(model),
        lines=(SupplyLine("major", evidence["E-MAJOR-RESUPPLY"]["value"], carries_crew=True),),
        transit_days=tuple(evidence["E-TRANSIT"]["value"]),
        load_kg=evidence["E-LOAD"]["value"],
    )


__all__ = [
    "DAYS_PER_YEAR",
    "OperatorScenario",
    "PersonnelPolicy",
    "StationFood",
    "SupplyLine",
    "baseline_scenario",
    "food_from_model",
    "load_operator_model",
    "personnel_from_model",
]
