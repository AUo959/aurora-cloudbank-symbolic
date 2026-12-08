"""QGIA Forecast Simulation Engine — Pydantic v2 Data Models.

All data structures for agents, trust edges, scenarios, tier assessments,
and forecast outputs. Uses Pydantic v2 native syntax.
"""

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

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
    """Member-weighted belief summary for one ``<division>:<archetype>`` group."""

    group_id: str
    member_count: int = Field(ge=1)
    belief_mean: float
    belief_variance: float = Field(ge=0.0)
    confidence_mean: float


class BeliefSnapshot(BaseModel):
    """Group aggregates at one propagation round; round zero is before propagation."""

    round: int = Field(ge=0)
    aggregate_beliefs: list[BeliefGroupAggregate]


class ForecastBeliefTrace(BaseModel):
    """Local simulation trace, aggregate-only (ASM-001 decision D3).

    Per-analyst beliefs are not exported until the ASM contract adds trace
    classification; only group aggregates per propagation round are kept.
    """

    scenario_id: str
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
    snapshots: list[BeliefSnapshot]
