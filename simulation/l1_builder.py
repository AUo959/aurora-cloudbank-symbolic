#!/usr/bin/env python3
"""Deterministic month-by-month simulation of the institution that built Orion Station.

The institution hires, designs, fabricates, launches, assembles and verifies until the station is commissioned.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Optional, Set

from l1_builder_model import (
    DEPENDENCIES,
    HABITABLE,
    MONTHS_PER_YEAR,
    BuildScenario,
    Draws,
    Rates,
    assumption,
    package_masses,
    study_input,
    years,
)

YARD = "yard"


class BuilderSimulation:
    """One institution building one station."""

    def __init__(self, model: Dict[str, Any], scenario: BuildScenario) -> None:
        """Open the institution with its first staff and nothing built."""
        scenario.validate()
        self.model = model
        self.scenario = scenario
        self.rates = Rates.from_model(model, scenario.builders)
        self.draws = Draws(scenario.seed)
        self.mass = {YARD: float(assumption(model, "yard_mass_t")), **package_masses(model, scenario.mass_split)}
        self.sequence = (YARD, *scenario.order)
        self.month = 0
        self.ground_staff = float(assumption(model, "opening_staff"))
        self.designed_t = 0.0
        self.fabricated_t = 0.0
        self.on_pad_t = 0.0
        self.in_orbit_t = 0.0
        self.installed = dict.fromkeys(self.sequence, 0.0)
        self.gates: Dict[str, int] = {}
        self.passed: Set[str] = set()
        self.launch_credit = 0.0
        self.launches = 0
        self.launches_lost = 0
        self.gate_failures = 0
        self.supplies_t = 0.0
        self.supplies_due_t = 0.0
        self.worker_months = 0.0
        self.peak_staff = 0.0
        self.milestones: Dict[str, int] = {}
        self.history: List[float] = []

    def run(self) -> Dict[str, Any]:
        """Advance until commissioning ends or the horizon is reached."""
        last = self.scenario.horizon_years * MONTHS_PER_YEAR
        while self.month < last and "commissioned" not in self.milestones:
            self.month += 1
            self._employ()
            self._launch()
            self._assemble()
            self._verify()
            self.history.append(self.station_mass())
        return self.summary()

    def station_mass(self) -> float:
        """Return installed station mass, leaving out the yard."""
        return sum(mass for package, mass in self.installed.items() if package != YARD)

    def summary(self) -> Dict[str, Any]:
        """Return what the institution did and how large it became."""
        crewed = self.milestones.get("first_crew_possible")
        result = {
            "years_to_first_launch": years(self.milestones.get("first_launch")),
            "years_to_first_crew": years(crewed),
            "years_to_full_mass": years(self.milestones.get("full_mass")),
            "years_to_commissioned": years(self.milestones.get("commissioned")),
            "mass_share_at_first_crew": self._share_at(crewed),
            "peak_ground_staff": round(self.peak_staff),
            "builders_in_orbit": self.rates.builders,
            "ground_worker_years": round(self.worker_months / MONTHS_PER_YEAR),
            "launches": self.launches,
            "launches_lost": self.launches_lost,
            "gate_failures": self.gate_failures,
            "builder_supplies_t": round(self.supplies_t),
        }
        encoded = json.dumps([result, [round(mass, 3) for mass in self.history]], sort_keys=True)
        return {**result, "replay_digest": hashlib.sha256(encoded.encode("utf-8")).hexdigest()}

    def mass_share_before_full(self, months: int) -> Optional[float]:
        """Return the share of the station that stood this long before the last tonne was installed."""
        full = self.milestones.get("full_mass")
        return None if full is None else self._share_at(max(0, full - months))

    def _share_at(self, month: Optional[int]) -> Optional[float]:
        if month is None:
            return None
        standing = self.history[month - 1] if month else 0.0
        return round(standing / self.model["evidence"]["B-MASS"]["value"], 3)

    def _mark(self, milestone: str) -> None:
        self.milestones.setdefault(milestone, self.month)

    def _total_mass(self) -> float:
        """Return what must be launched, allowing for material that never ends up in the structure."""
        return sum(self.mass.values()) / self.rates.retention

    def _monthly_need_t(self) -> float:
        """Return cargo the launch plan and the yard can absorb in a month."""
        planned = self.scenario.launches_per_year / MONTHS_PER_YEAR * self.rates.cargo_per_launch()
        return min(planned, self.rates.yard_t / self.rates.retention)

    def _employ(self) -> None:
        """Hire toward the workload, then spend the month's hours on design and fabrication."""
        design_rate = assumption(self.model, "design_share") * self.scenario.hours_per_tonne
        build_rate = self.scenario.hours_per_tonne - design_rate
        design_left = max(0.0, self._total_mass() - self.designed_t)
        build_left = max(0.0, self._total_mass() - self.fabricated_t)
        design_months = assumption(self.model, "design_years") * MONTHS_PER_YEAR
        design_hours = min(design_left, self._total_mass() / design_months) * design_rate
        build_hours = min(build_left, self._monthly_need_t()) * build_rate
        support = 1 + assumption(self.model, "support_share")
        wanted = max(self._opening(), (design_hours + build_hours) / self.rates.worker_hours * support)
        growth = 1 + assumption(self.model, "staff_growth_per_year") / MONTHS_PER_YEAR
        self.ground_staff = min(wanted, self.ground_staff * growth)
        self.peak_staff = max(self.peak_staff, self.ground_staff)
        self.worker_months += self.ground_staff
        hours = self.ground_staff / support * self.rates.worker_hours
        designed = min(design_left, hours / design_rate, self._total_mass() / design_months)
        self.designed_t += designed
        self._fabricate((hours - designed * design_rate) / build_rate)

    def _opening(self) -> float:
        return float(assumption(self.model, "opening_staff"))

    def _fabricate(self, capacity_t: float) -> None:
        """Build only what is designed, and hold no more than a year of launches on the ground."""
        storage = self._monthly_need_t() * MONTHS_PER_YEAR - self.on_pad_t
        built = max(0.0, min(capacity_t, self.designed_t - self.fabricated_t, storage))
        self.fabricated_t += built
        self.on_pad_t += built

    def _launch(self) -> None:
        """Fly up to the current cadence, supplying the builders first and carrying over what they still lack."""
        cargo = self.rates.cargo_per_launch()
        self.launch_credit = min(self.launch_credit + self._cadence(), self._cadence() + 1)
        self.supplies_due_t += self._supplies_needed()
        while self.launch_credit >= 1 and self._load_ready(cargo):
            self.launch_credit -= 1
            self._mark("first_launch")
            self.launches += 1
            supplies = min(cargo, self.supplies_due_t)
            hardware = min(self.on_pad_t, cargo - supplies)
            self.supplies_t += supplies
            self.supplies_due_t -= supplies
            self.on_pad_t -= hardware
            if self.draws.fraction() < assumption(self.model, "launch_loss_rate"):
                self.launches_lost += 1
                self.fabricated_t -= hardware
                self.supplies_due_t += supplies
            else:
                self.in_orbit_t += hardware * self.rates.retention

    def _supplies_needed(self) -> float:
        """Return the food and water the builders use this month, once they live at the yard."""
        return self.rates.supplies_t if YARD in self.passed and self._unfinished() else 0.0

    def _cadence(self) -> float:
        """Return launches allowed this month while the launch service ramps up."""
        full = self.scenario.launches_per_year / MONTHS_PER_YEAR
        flown = self.month - self.milestones.get("first_launch", self.month) + 1
        return full * min(1.0, flown / (assumption(self.model, "launch_ramp_years") * MONTHS_PER_YEAR))

    def _load_ready(self, cargo: float) -> bool:
        """Launch a full hold, the last part load, or whatever the builders are short of."""
        if self.supplies_due_t > 1e-6:
            return True
        finished = self.fabricated_t >= self._total_mass() - 1e-6
        return self.on_pad_t >= cargo or (finished and self.on_pad_t > 1e-6)

    def _unfinished(self) -> List[str]:
        return [package for package in self.sequence if self.installed[package] < self.mass[package] - 1e-6]

    def _assemble(self) -> None:
        """Install the next packages in order once everything beneath them is verified."""
        labor = self.rates.yard_t
        for package in self._unfinished():
            if not self._may_start(package):
                continue
            placed = min(labor, self.in_orbit_t, self.mass[package] - self.installed[package])
            self.installed[package] += placed
            self.in_orbit_t -= placed
            labor -= placed
            if package not in self._unfinished():
                self.gates[package] = self.month + assumption(self.model, "gate_months")
        if not self._unfinished():
            self._mark("full_mass")

    def _may_start(self, package: str) -> bool:
        if package == YARD:
            return True
        return self.passed.issuperset((YARD, *DEPENDENCIES[package]))

    def _verify(self) -> None:
        """Pass or repeat each gate that falls due, then commission the whole station."""
        for package in [name for name, due in self.gates.items() if due == self.month]:
            if self.draws.fraction() < assumption(self.model, "gate_failure_rate"):
                self.gate_failures += 1
                self.gates[package] = self.month + assumption(self.model, "gate_months")
                continue
            self.passed.add(package)
        if self.passed.issuperset(HABITABLE):
            self._mark("first_crew_possible")
        if len(self.passed) == len(self.sequence):
            self._mark("all_gates_passed")
            ready = self.milestones["all_gates_passed"] + study_input(self.model, "D-COMMISSIONING")
            if self.month >= ready:
                self._mark("commissioned")


__all__ = ["YARD", "BuilderSimulation"]
