"""
Aurora HR: the Orion Station department and the older v3.0 "Helios" module

modules.hr.department runs the L1 department recorded in CanonRec canon/L1/station/HUMAN_RESOURCES.md.
Helios keeps its public interface and reports anything nobody has measured as unmeasured.

Symbolic Anchor: HR-HELIOS-V3-20251111
Quantum Anchor: T9-HR-QUANTUM
Protocol: Picard_Delta_3
"""

from importlib import import_module
from typing import Any

from .aurora_hr_module_advanced_v3 import (
    AuroraHRModule,
    TeamLayer,
    PsychologicalSafetyLevel,
    ConflictSeverity,
    OnboardingPhase,
    TeamMember,
    Department,
    ConflictEvent,
    OnboardingJourney,
    CulturalHealthReport
)

__version__ = "3.0.0"
__quantum_version__ = "1.0.0"
__codename__ = "Helios"

__all__ = [
    "AuroraHRModule",
    "TeamLayer",
    "PsychologicalSafetyLevel",
    "ConflictSeverity",
    "OnboardingPhase",
    "TeamMember",
    "Department",
    "ConflictEvent",
    "OnboardingJourney",
    "CulturalHealthReport",
]

_QUANTUM_EXPORTS = {
    "QuantumCharacterProfile",
    "QuantumCharacterDatabase",
    "QuantumTeamDynamics",
    "QuantumHRIntegration",
}


def __getattr__(name: str) -> Any:
    """Load the optional quantum extras on first use, since they need the web stack and its secrets."""
    if name == "QUANTUM_HR_AVAILABLE":
        try:
            import_module(".quantum_hr_enhancement", __name__)
        except ImportError:
            return False
        return True
    if name in _QUANTUM_EXPORTS:
        return getattr(import_module(".quantum_hr_enhancement", __name__), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
