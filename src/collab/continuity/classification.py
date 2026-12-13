"""State classification vocabulary for continuity records.

The values mirror the ORIONCORE State Classification Model v2.0
(``docs/AURORA_GOVERNANCE__REFERENCE__STATE_CLASSIFICATION_MODEL__v2.0__2026-07-27.md``
in ``AUo959/Aurora_ORIONCORE_Directory_Main``). This module does not mint a second
canon-status vocabulary: every dimension is kept separate and none is inferred
from another (issue #1368, "Validation hardening" comment).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Mapping, Optional, Type, TypeVar


class CanonStatus(str, Enum):
    """Canon status of the artifact itself (State Classification Model section 3)."""

    CURRENT_CANON = "current_canon"
    PROPOSED_DESIGN = "proposed_design"
    EXPERIMENTAL_CONCEPT = "experimental_concept"
    HISTORICAL_STATE = "historical_state"
    ASSUMPTION = "assumption"
    DEPRECATED = "deprecated"


class Layer(str, Enum):
    """Aurora layer (State Classification Model section 4)."""

    L1 = "L1"
    L2 = "L2"
    L3 = "L3"


class ExecutionMode(str, Enum):
    """Execution mode of the recorded activity (section 5)."""

    L1_SIMULATED_INSTITUTIONAL_REHEARSAL = "l1_simulated_institutional_rehearsal"
    REAL_WORLD_INTERNAL_EXERCISE = "real_world_internal_exercise"
    REAL_WORLD_EXTERNAL_ENGAGEMENT = "real_world_external_engagement"
    NOT_APPLICABLE = "not_applicable"


class EvidenceAuthority(str, Enum):
    """Claims the evidence may support (section 6)."""

    OPERATIONAL_SIMULATION_EVIDENCE = "operational_simulation_evidence"
    INTERNAL_ASSESSMENT_EVIDENCE = "internal_assessment_evidence"
    INDEPENDENT_EXTERNAL_ASSURANCE = "independent_external_assurance"
    REFERENCE_EVIDENCE = "reference_evidence"


class DataTreatment(str, Enum):
    """Retention and availability treatment (section 7)."""

    FIRST_CLASS_OPERATIONAL_DATA = "first_class_operational_data"
    REFERENCE_DATA = "reference_data"
    EPHEMERAL_WORKING_DATA = "ephemeral_working_data"


class ImplementationStatus(str, Enum):
    """Implementation status, independent of canon status (issue #1368)."""

    UNIMPLEMENTED = "unimplemented"
    PARTIAL = "partial"
    IMPLEMENTED = "implemented"
    VERIFIED = "verified"


class DeploymentStatus(str, Enum):
    """Deployment status, independent of implementation status (issue #1368)."""

    NOT_APPLICABLE = "not_applicable"
    UNDEPLOYED = "undeployed"
    STAGING = "staging"
    DEPLOYED = "deployed"
    RETIRED = "retired"


class ClassificationError(ValueError):
    """Raised when a classification value is unknown or malformed."""


_E = TypeVar("_E", bound=Enum)

_DIMENSIONS: Dict[str, Type[Enum]] = {
    "canon_status": CanonStatus,
    "layer": Layer,
    "execution_mode": ExecutionMode,
    "evidence_authority": EvidenceAuthority,
    "data_treatment": DataTreatment,
    "implementation_status": ImplementationStatus,
    "deployment_status": DeploymentStatus,
}


def _coerce(enum_type: Type[_E], name: str, value: Any) -> Optional[_E]:
    """Return the enum member for value, or raise on an unknown value."""
    if value is None:
        return None
    try:
        return enum_type(value)
    except ValueError as exc:
        raise ClassificationError(f"unknown {name} value: {value!r}") from exc


@dataclass(frozen=True)
class StateClassification:
    """Independent classification dimensions for one continuity record."""

    canon_status: Optional[CanonStatus] = None
    layer: Optional[Layer] = None
    execution_mode: Optional[ExecutionMode] = None
    evidence_authority: Optional[EvidenceAuthority] = None
    data_treatment: Optional[DataTreatment] = None
    implementation_status: Optional[ImplementationStatus] = None
    deployment_status: Optional[DeploymentStatus] = None
    legacy_values: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], strict: bool = True) -> "StateClassification":
        """Parse a mapping; unknown values raise unless strict is False, which preserves them."""
        unknown_keys = set(data) - set(_DIMENSIONS) - {"legacy_values"}
        if unknown_keys:
            raise ClassificationError(f"unknown classification dimensions: {sorted(unknown_keys)}")
        values: Dict[str, Any] = {}
        legacy: Dict[str, Any] = dict(data.get("legacy_values") or {})
        for name, enum_type in _DIMENSIONS.items():
            try:
                values[name] = _coerce(enum_type, name, data.get(name))
            except ClassificationError:
                if strict:
                    raise
                legacy[name] = data.get(name)
                values[name] = None
        return cls(legacy_values=legacy, **values)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize, omitting unset dimensions."""
        out: Dict[str, Any] = {}
        for name in _DIMENSIONS:
            member = getattr(self, name)
            if member is not None:
                out[name] = member.value
        if self.legacy_values:
            out["legacy_values"] = dict(self.legacy_values)
        return out
