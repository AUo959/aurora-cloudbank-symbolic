#!/usr/bin/env python3
"""Make food, water and spare parts compete for space on every operator launch."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional, Tuple

from l1_operator import OperatorSimulation, Shipment
from l1_operator_model import OperatorScenario, StationFood, SupplyLine

LIFE_SUPPORT_FIRST = "life_support_first"
EVEN_SPLIT = "even_split"
POLICIES = (LIFE_SUPPORT_FIRST, EVEN_SPLIT)
KINDS = ("food", "water", "spares")


@dataclass(frozen=True)
class CargoPlan:
    """The other cargo the station needs and how the operator shares each hold."""

    water: StationFood
    spares_kg_per_day: float
    line_loads: Tuple[Tuple[str, float], ...] = ()
    policy: str = LIFE_SUPPORT_FIRST

    def validate(self) -> None:
        """Reject a plan the operator cannot load."""
        self.water.validate()
        if self.spares_kg_per_day < 0 or any(load <= 0 for _, load in self.line_loads):
            raise ValueError("spares demand cannot be negative and every hold must be positive")
        if self.policy not in POLICIES:
            raise ValueError("unsupported cargo policy")


def share_hold(needs: Dict[str, float], capacity: float, policy: str) -> Dict[str, float]:
    """Divide one hold between the kinds of cargo without exceeding any need."""
    if policy == EVEN_SPLIT:
        return {kind: min(need, capacity / len(needs)) for kind, need in needs.items()}
    vital = needs["food"] + needs["water"]
    fraction = min(1.0, capacity / vital) if vital else 1.0
    loaded = {kind: needs[kind] * fraction for kind in ("food", "water")}
    loaded["spares"] = min(needs["spares"], max(0.0, capacity - sum(loaded.values())))
    return loaded


class CargoOperatorSimulation(OperatorSimulation):
    """Operator run in which every kilogram on a cargo launch is allocated."""

    def __init__(self, scenario: OperatorScenario, plan: CargoPlan, ledger: Optional[Any] = None) -> None:
        """Open the water and spares accounts next to the food account."""
        plan.validate()
        super().__init__(scenario, ledger)
        self.plan = plan
        self.loads = dict(plan.line_loads)
        self.water_kg = plan.water.opening_kg
        self.water_short_days = 0
        self.spares_backlog_kg = 0.0
        self.loaded_kg: Dict[str, float] = defaultdict(float)
        self.surplus_kg = 0.0

    def summary(self) -> Dict[str, Any]:
        """Add the cargo accounts to the operator summary."""
        demand = self.plan.spares_kg_per_day * self.scenario.days
        return {
            **super().summary(),
            "water_short_days": self.water_short_days,
            "loaded_kg": {kind: round(self.loaded_kg[kind]) for kind in KINDS},
            "arrived_without_room_kg": round(self.surplus_kg),
            "spares_backlog_kg": round(self.spares_backlog_kg),
            "spares_met_share": round(1 - self.spares_backlog_kg / demand, 3) if demand else 1.0,
        }

    def digest(self) -> str:
        """Bind the cargo plan and final accounts into the replay digest."""
        accounts = (sorted(asdict(self.plan).items()), round(self.water_kg, 3), round(self.spares_backlog_kg, 3))
        return hashlib.sha256(f"{super().digest()}:{accounts}".encode("utf-8")).hexdigest()

    def _load_cargo(self, line: SupplyLine) -> Tuple[float, Dict[str, float]]:
        """Fill the hold from what the station will need when it arrives."""
        horizon = self.scenario.transit_for(line)[1]
        people = len(self.occupants)
        spares = self.spares_backlog_kg + self.plan.spares_kg_per_day * horizon - self._in_transit("spares", horizon)
        needs = {
            "food": self._refill(self.scenario.food, self.totals.food_kg, "food", horizon, people),
            "water": self._refill(self.plan.water, self.water_kg, "water", horizon, people),
            "spares": max(0.0, spares),
        }
        loaded = share_hold(needs, self.loads.get(line.name, self.scenario.load_kg), self.plan.policy)
        for kind, mass in loaded.items():
            self.loaded_kg[kind] += mass
        food_kg = loaded.pop("food")
        return food_kg, loaded

    def _in_transit(self, kind: str, horizon: int) -> float:
        """Return cargo of one kind that arrives within the horizon; later cargo cannot cover the need."""
        due = [item for item in self.shipments if item.arrival_day <= self.day + horizon]
        if kind == "food":
            return sum(item.food_kg for item in due)
        return sum(item.other_kg.get(kind, 0.0) for item in due)

    def _refill(self, store: StationFood, held: float, kind: str, horizon: int, people: int) -> float:
        """Return what tops up a store after the longest transit, counting cargo that arrives by then."""
        expected = held + self._in_transit(kind, horizon) - store.daily_draw_kg(people) * horizon
        return store.store_kg - min(store.store_kg, max(0.0, expected))

    def _unload(self, shipment: Shipment) -> Dict[str, float]:
        before = self.totals.food_kg
        detail = super()._unload(shipment)
        water = min(self.plan.water.store_kg - self.water_kg, shipment.other_kg.get("water", 0.0))
        spares = min(self.spares_backlog_kg, shipment.other_kg.get("spares", 0.0))
        self.water_kg += water
        self.spares_backlog_kg -= spares
        stored = self.totals.food_kg - before + water + spares
        self.surplus_kg += shipment.food_kg + sum(shipment.other_kg.values()) - stored
        return {**detail, "water_stored_kg": round(water, 1), "spares_used_kg": round(spares, 1)}

    def _feed_station(self) -> None:
        super()._feed_station()
        draw = self.plan.water.daily_draw_kg(len(self.occupants))
        if self.day >= self.scenario.settle_days and self.water_kg + 1e-9 < draw:
            self.water_short_days += 1
        self.water_kg = max(0.0, self.water_kg - draw)
        self.spares_backlog_kg += self.plan.spares_kg_per_day


__all__ = ["EVEN_SPLIT", "LIFE_SUPPORT_FIRST", "CargoOperatorSimulation", "CargoPlan", "share_hold"]
