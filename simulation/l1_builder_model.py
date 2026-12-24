#!/usr/bin/env python3
"""Scenario inputs for the institution that built Orion Station."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

MODEL_PATH = Path(__file__).resolve().parents[1] / "config" / "l1_builder_model.json"
MONTHS_PER_YEAR = 12
DAYS_PER_MONTH = 365 / 12

DEPENDENCIES: Dict[str, Tuple[str, ...]] = {
    "core": (),
    "docking": ("core",),
    "rotating_joint": ("core",),
    "ring": ("rotating_joint",),
    "power_thermal": ("core",),
    "life_support": ("core", "power_thermal"),
}
HABITABLE = ("core", "docking", "power_thermal", "life_support")
PEOPLE_EARLY = ("core", "docking", "power_thermal", "life_support", "rotating_joint", "ring")
PEOPLE_LAST = ("core", "docking", "rotating_joint", "ring", "power_thermal", "life_support")
SMALL_PACKAGES = {"docking": 0.05, "rotating_joint": 0.05, "power_thermal": 0.1, "life_support": 0.05}
MASS_SPLITS: Dict[str, Dict[str, float]] = {
    "even": dict.fromkeys(DEPENDENCIES, 1 / 6),
    "ring_heavy": {**SMALL_PACKAGES, "core": 0.15, "ring": 0.6},
    "core_heavy": {**SMALL_PACKAGES, "core": 0.6, "ring": 0.15},
}


class Draws:
    """A replayable stream of chance outcomes, derived by hashing so it is identical on every platform."""

    def __init__(self, key: object) -> None:
        """Start the stream that belongs to this key."""
        self.key = key
        self.count = 0

    def fraction(self) -> float:
        """Return the next value from zero up to one."""
        self.count += 1
        digest = hashlib.sha256(f"{self.key}:{self.count}".encode("utf-8")).digest()
        return int.from_bytes(digest[:6], "big") / 2**48

    def between(self, low: float, high: float) -> float:
        """Return the next value spread evenly over a range."""
        return low + (high - low) * self.fraction()

    def wait(self, rate: float) -> float:
        """Return the time to the next event that happens at a constant rate."""
        return -math.log(1 - self.fraction()) / rate


def load_builder_model(path: Path = MODEL_PATH) -> Dict[str, Any]:
    """Load the evidence, benchmarks, assumptions and unknowns the simulation runs on."""
    model = json.loads(path.read_text(encoding="utf-8"))
    if model.get("layer") != "L1" or model.get("canon_status") != "run_state":
        raise ValueError("builder model must be L1 run state")
    if set(model["evidence"]["B-PACKAGES"]["value"]) != set(DEPENDENCIES):
        raise ValueError("builder packages must match the sourced build graph")
    return model


def assumption(model: Dict[str, Any], name: str) -> Any:
    """Return one declared assumption."""
    return model["assumptions"][name]["value"]


def study_input(model: Dict[str, Any], name: str) -> float:
    """Return one pinned design-study input."""
    return float(model["design_studies"]["inputs"][name]["value"])


def carrier_hours_per_tonne(model: Dict[str, Any]) -> float:
    """Return the shipyard labor benchmark, the lowest intensity the study tests."""
    return model["benchmarks"]["X-CARRIER-HOURS"]["value"] / model["benchmarks"]["X-CARRIER-MASS"]["value"]


@dataclass(frozen=True)
class BuildScenario:
    """One replayable description of how the institution goes about the work."""

    launches_per_year: int
    hours_per_tonne: float
    order: Tuple[str, ...] = PEOPLE_EARLY
    mass_split: str = "even"
    seed: int = 42
    builders: Optional[int] = None
    horizon_years: int = 150

    def validate(self) -> None:
        """Reject a scenario that cannot be built."""
        if min(self.launches_per_year, self.hours_per_tonne, self.horizon_years) <= 0:
            raise ValueError("launch rate, labor and horizon must be positive")
        if self.builders is not None and self.builders < 1:
            raise ValueError("the yard needs at least one builder")
        if self.mass_split not in MASS_SPLITS:
            raise ValueError("unknown mass split")
        if sorted(self.order) != sorted(DEPENDENCIES):
            raise ValueError("the build order must name every package once")
        done: set[str] = set()
        for package in self.order:
            if not done.issuperset(DEPENDENCIES[package]):
                raise ValueError(f"{package} is scheduled before something it depends on")
            done.add(package)


@dataclass(frozen=True)
class Rates:
    """Monthly physical and labor rates derived from the model file."""

    lift_t: float
    delivered_share: float
    retention: float
    yard_t: float
    worker_hours: float
    builders: int
    supplies_t: float

    @classmethod
    def from_model(cls, model: Dict[str, Any], builders: Optional[int] = None) -> "Rates":
        """Derive the rates once so the engine stays free of unit conversions."""
        hours = study_input(model, "D-WORK-YEAR") / MONTHS_PER_YEAR
        builders = builders or int(study_input(model, "D-YARD-CREW"))
        return cls(
            lift_t=study_input(model, "D-LAUNCH-MASS"),
            delivered_share=study_input(model, "D-DELIVERED-SHARE"),
            retention=study_input(model, "D-RETENTION"),
            yard_t=builders * hours / study_input(model, "D-YARD-HOURS"),
            worker_hours=hours,
            builders=builders,
            supplies_t=builders * assumption(model, "builder_kg_per_day") * DAYS_PER_MONTH / 1000,
        )

    def cargo_per_launch(self) -> float:
        """Return tonnes that reach the site on one successful launch."""
        return self.lift_t * self.delivered_share


def package_masses(model: Dict[str, Any], split: str) -> Dict[str, float]:
    """Divide the sourced station mass between packages."""
    total = model["evidence"]["B-MASS"]["value"]
    return {package: total * share for package, share in MASS_SPLITS[split].items()}


def years(months: Optional[int]) -> Optional[float]:
    """Return months as years, keeping an event that never happened as None."""
    return None if months is None else round(months / MONTHS_PER_YEAR, 1)


__all__ = [
    "DEPENDENCIES",
    "HABITABLE",
    "MASS_SPLITS",
    "MONTHS_PER_YEAR",
    "PEOPLE_EARLY",
    "PEOPLE_LAST",
    "BuildScenario",
    "Draws",
    "Rates",
    "assumption",
    "carrier_hours_per_tonne",
    "load_builder_model",
    "package_masses",
    "years",
]
