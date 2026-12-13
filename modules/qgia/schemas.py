"""QGIA Forecast Simulation Engine — Pydantic v2 Data Models.

All data structures for agents, trust edges, scenarios, tier assessments,
and forecast outputs. Uses Pydantic v2 native syntax.
"""

from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

__all__ = [
    "Division",
    "EpistemicProfile",
    "Agent",
    "TrustEdge",
    "ScenarioInput",
    "TierAssessment",
    "ForecastOutput",
    "BeliefGroupAggregate",
    "BeliefSnapshot",
    "EchoChamberSummary",
    "EpistemicDynamics",
    "ObservationMask",
    "ForecastBeliefTrace",
]


class Division(str, Enum):
    """QGIA organizational divisions."""

    GMD = "GMD"
    MAD = "MAD"
    IID = "IID"
    SRD = "SRD"


class EpistemicProfile(BaseModel):
    """Beta-distributed epistemic trait vector for a single analyst."""

    prior_strength: float = Field(ge=0.0, le=1.0)
    update_threshold: float = Field(ge=0.0, le=1.0)
    contrarian_index: float = Field(ge=0.0, le=1.0)
    trust_radius: float = Field(ge=0.0, le=1.0)
    domain_overconfidence: float = Field(ge=0.0, le=1.0)
    intellectual_independence: float = Field(ge=0.0, le=1.0)
    institutional_loyalty: float = Field(ge=0.0, le=1.0)


class Agent(BaseModel):
    """A single QGIA analyst with division, grade, archetype, and epistemic profile."""

    agent_id: str
    division: Division
    grade: str
    archetype: str
    epistemic_profile: EpistemicProfile
    regional_specialization: str
    initial_belief: float = 0.5


class TrustEdge(BaseModel):
    """Directed trust/influence edge between two analysts."""

    source: str
    target: str
    edge_type: str
    weight: float = Field(ge=0.0, le=1.0)


class ScenarioInput(BaseModel):
    """Input scenario for the forecast engine."""

    scenario_id: str
    title: str
    description: str
    region: str
    domain: str
    evidence_fragments: list[dict]
    requesting_node: str = "L1_QGIA"


class TierAssessment(BaseModel):
    """Single tier assessment within a forecast output."""

    tier: int
    label: str
    scenario_variant: str
    probability: float
    confidence: float
    confidence_components: dict
    reasoning_chain: list[str]
    dissent_count: int
    key_dissenters: list[str]


class ForecastOutput(BaseModel):
    """Complete forecast output from the QSFE pipeline."""

    forecast_id: str
    scenario_id: str
    timestamp: str
    classification: str = "QGIA ANALYTICAL PRODUCT"
    tier_assessments: list[TierAssessment]
    provenance: dict
    echo_chamber_warnings: list[str]
    analyst_participation: dict
    meta: dict


class BeliefGroupAggregate(BaseModel):
    """Member-weighted belief summary for one ``<division>:<archetype>`` group.

    ``confidence_mean`` is optional and must only hold a value computable from
    rounds ``0..round`` (ASM-INV-014). The engine leaves it unset; the
    forecast-level confidence lives in the tier assessments.
    """

    group_id: str
    member_count: int = Field(ge=1)
    belief_mean: float = Field(ge=0.0, le=1.0)
    belief_variance: float = Field(ge=0.0)
    confidence_mean: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class BeliefSnapshot(BaseModel):
    """Group aggregates at one propagation round; round zero is before propagation."""

    round: int = Field(ge=0)
    aggregate_beliefs: list[BeliefGroupAggregate]


class EchoChamberSummary(BaseModel):
    """Aggregate description of one detected echo chamber, without analyst ids (D3)."""

    member_count: int = Field(ge=3)
    belief_mean: float = Field(ge=0.0, le=1.0)
    belief_variance: float = Field(ge=0.0)
    divisions: list[str]
    archetypes: list[str]


class EpistemicDynamics(BaseModel):
    """Cell-level dissent, echo, and polarization scores on the final beliefs (G-Q6)."""

    dissent_count: int = Field(ge=0)
    dissent_score: float = Field(ge=0.0, le=1.0)
    echo_member_count: int = Field(ge=0)
    echo_risk: float = Field(ge=0.0, le=1.0)
    polarization_score: float = Field(ge=0.0, le=1.0)
    echo_chambers: list[EchoChamberSummary]


class ObservationMask(BaseModel):
    """Evidence mask the forecast was run under (ASM decision D2, gap G-Q4).

    ``evidence_refs`` names the evidence the teacher could see and
    ``hidden_state_paths`` the JSON Pointer paths it could not. Both are
    tuples, so a trace keeps the mask it was computed under even if the
    caller reuses its lists for a later turn.
    """

    model_config = ConfigDict(frozen=True)

    mask_id: str = Field(min_length=1)
    evidence_refs: tuple[str, ...]
    hidden_state_paths: tuple[str, ...]

    @field_validator("hidden_state_paths")
    @classmethod
    def _paths_are_pointers(cls, paths: tuple[str, ...]) -> tuple[str, ...]:
        """Require JSON Pointer paths, as the trace schema does."""
        bad = [path for path in paths if not path.startswith("/")]
        if bad:
            raise ValueError(f"hidden_state_paths must be JSON Pointers: {bad[:3]}")
        return paths


class ForecastBeliefTrace(BaseModel):
    """Local simulation trace, aggregate-only (ASM-001 decision D3).

    Per-analyst beliefs are not exported until the ASM contract adds trace
    classification; only group aggregates per propagation round are kept.
    """

    scenario_id: str
    qsfe_version: str
    authority: Literal["simulation"] = "simulation"
    classification: Literal["restricted_simulation"] = "restricted_simulation"
    promotion_eligible: Literal[False] = False
    granularity: Literal["aggregate_only"] = "aggregate_only"
    network_seed: int
    epistemic_seed: int
    population_count: int
    cell_size: int
    network_hash: str
    initial_rng_fingerprint: str
    observation_mask: Optional[ObservationMask] = None
    dynamics: EpistemicDynamics
    snapshots: list[BeliefSnapshot]
