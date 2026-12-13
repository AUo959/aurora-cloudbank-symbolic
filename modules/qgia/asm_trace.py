"""QSFE export for the Aurora State Model (ASM-003).

Two pieces close the remaining ASM-003 gaps from the ORIONCORE adapter
discovery receipt (``reports/analysis/aurora_llm/ASM_ADAPTER_DISCOVERY_RECEIPT__2026-12-07.md``):

* :func:`evidence_fragments_from_visible_state` is the G-Q4 rule that turns the
  visible part of a world-state slice into ``ScenarioInput.evidence_fragments``.
* :func:`build_epistemic_trace` writes a ``ForecastBeliefTrace`` as an
  ``aurora_epistemic_trace`` v2 record (root ``catalog/schemas/aurora_epistemic_trace_v2.schema.json``).

Evidence rule ``qsfe.evidence_rule.v1``:

1. Flatten the visible state into leaf JSON Pointer paths (RFC 6901), sorted.
   An empty object is a leaf, matching the root adapter's ``slice_leaf_paths``.
2. Group leaves by their first two tokens (``/factions/F1``); a top-level leaf
   is its own group. Emit one fragment per group, in sorted group order.
3. ``source`` is the first token. ``reliability`` is the mean of the group's
   leaves whose value is a number in [0, 1] (booleans count as 0 or 1), rounded
   to 6 dp; a group with no such leaf gets the neutral 0.5. Strings, counts and
   other unbounded numbers are listed but do not move reliability.
4. Each fragment carries its leaf ``paths`` and ``evidence_refs``
   (``asm.evidence.<mask_id>:<path>``, the root adapter's ref format), so the
   engine can check that no hidden path reaches the forecast (D2).

The rule only reads what it is given, so passing the adapter's
``visible_state`` keeps hidden paths out by construction.
"""

import re
from collections import defaultdict
from typing import Any, Callable, Optional

from .forecast_engine import QSFE_VERSION
from .schemas import ForecastBeliefTrace, ForecastOutput

__all__ = [
    "EVIDENCE_RULE_ID",
    "TRACE_EXPORT_ID",
    "TRACE_SCHEMA_ID",
    "build_epistemic_trace",
    "evidence_fragments_from_visible_state",
]

EVIDENCE_RULE_ID = "qsfe.evidence_rule.v1"
TRACE_EXPORT_ID = f"modules.qgia.asm_trace.v1@{QSFE_VERSION}"
TRACE_SCHEMA_ID = "https://aurora.local/schemas/aurora_epistemic_trace_v2.schema.json"
PRODUCER_COMPONENT = "modules.qgia.forecast_engine.QGIAForecastEngine"
NETWORK_TOPOLOGY = "directed_weighted_trust"
PROMOTION_REASON = "simulation authority; ineligible by default (ASM authority_model)"
_REVISION = re.compile(r"^[a-f0-9]{40}$")
_EPISODE_KEY = re.compile(r"^[A-Za-z0-9_.:-]+$")
_REPLAY_CLASSES = ("byte_stable", "structurally_stable", "nondeterministic", "not_run")


def _pointer_token(key: Any) -> str:
    """Escape one JSON Pointer reference token (RFC 6901)."""
    return str(key).replace("~", "~0").replace("/", "~1")


def _leaves(state: dict, prefix: str = "") -> list[tuple[str, Any]]:
    """Return (path, value) for every leaf of a nested dict, sorted by key."""
    leaves: list[tuple[str, Any]] = []
    for key in sorted(state):
        path = f"{prefix}/{_pointer_token(key)}"
        value = state[key]
        if isinstance(value, dict) and value:
            leaves.extend(_leaves(value, path))
        else:
            leaves.append((path, value))
    return leaves


def _unit_value(value: Any) -> Optional[float]:
    """Return value as a float when it is a boolean or a number in [0, 1], else None."""
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)) and 0.0 <= float(value) <= 1.0:
        return float(value)
    return None


def _fragment(mask_id: str, group: str, leaves: list[tuple[str, Any]]) -> dict:
    """Build one evidence fragment for a path group."""
    unit = [number for number in (_unit_value(value) for _, value in leaves) if number is not None]
    reliability = round(sum(unit) / len(unit), 6) if unit else 0.5
    paths = [path for path, _ in leaves]
    return {
        "fragment_id": f"asm.evidence.{mask_id}:{group}",
        "source": group.split("/")[1],
        "reliability": reliability,
        "rule": EVIDENCE_RULE_ID,
        "paths": paths,
        "evidence_refs": [f"asm.evidence.{mask_id}:{path}" for path in paths],
    }


def evidence_fragments_from_visible_state(mask_id: str, visible_state: dict) -> list[dict]:
    """Turn the visible slice of a world state into QSFE evidence fragments (rule v1, gap G-Q4)."""
    if not mask_id:
        raise ValueError("mask_id is required")
    groups: dict[str, list[tuple[str, Any]]] = defaultdict(list)
    for path, value in _leaves(visible_state):
        tokens = path.split("/")
        groups["/".join(tokens[:3])].append((path, value))
    return [_fragment(mask_id, group, groups[group]) for group in sorted(groups)]


def _plain(value: Any) -> Any:
    """Cast numeric values (including numpy scalars) to plain JSON types (G-Q6)."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, int):
        return int(value)
    return float(value)


def _snapshots(trace: ForecastBeliefTrace) -> list[dict]:
    """Dump round snapshots, leaving out unset confidence (ASM-INV-014)."""
    return [
        {
            "round": snapshot.round,
            "aggregate_beliefs": [
                group.model_dump(mode="json", exclude_none=True) for group in snapshot.aggregate_beliefs
            ],
        }
        for snapshot in trace.snapshots
    ]


def _forecast_section(forecast: ForecastOutput) -> dict:
    """Return tier outcomes and the tier-1 confidence components as plain floats."""
    tiers = sorted(forecast.tier_assessments, key=lambda tier: tier.tier)
    tier1 = tiers[0]
    return {
        "outcomes": [
            {"label": f"tier{tier.tier}:{tier.label}", "probability": float(tier.probability)} for tier in tiers
        ],
        "confidence_components": {key: _plain(value) for key, value in sorted(tier1.confidence_components.items())},
    }


def _trace_body(trace: ForecastBeliefTrace, repository_revision: str) -> dict:
    """Return producer, network, mask, storage, snapshots and dynamics sections."""
    dynamics = trace.dynamics
    return {
        "producer": {
            "component": PRODUCER_COMPONENT,
            "version": trace.qsfe_version,
            "repository_revision": repository_revision,
            "seed": trace.network_seed,
        },
        "network": {
            "network_hash": trace.network_hash,
            "topology": NETWORK_TOPOLOGY,
            "agent_count": trace.population_count,
            "cell_size": trace.cell_size,
        },
        "observation_mask": trace.observation_mask.model_dump(mode="json"),
        "storage": {"granularity": trace.granularity},
        "snapshots": _snapshots(trace),
        "dynamics": {
            "dissent_score": dynamics.dissent_score,
            "echo_risk": dynamics.echo_risk,
            "polarization_score": dynamics.polarization_score,
        },
    }


def _check_inputs(forecast: ForecastOutput, trace: ForecastBeliefTrace, episode_key: str, revision: str) -> None:
    """Reject inputs that cannot produce a valid, linked trace record."""
    if trace.observation_mask is None:
        raise ValueError("trace has no observation_mask; run the forecast with one (D2)")
    if forecast.scenario_id != trace.scenario_id:
        raise ValueError("forecast and trace come from different scenarios")
    if not _EPISODE_KEY.match(episode_key):
        raise ValueError(f"episode_key has characters outside [A-Za-z0-9_.:-]: {episode_key!r}")
    if not _REVISION.match(revision):
        raise ValueError("repository_revision must be a 40-character lowercase hex SHA")


def build_epistemic_trace(
    forecast: ForecastOutput,
    trace: ForecastBeliefTrace,
    *,
    episode_key: str,
    repository_revision: str,
    created_at: str,
    replay_classification: str = "not_run",
    schema_validator: Optional[Callable[[dict], bool]] = None,
) -> dict:
    """Return an ``aurora_epistemic_trace`` v2 record for one forecast run.

    ``created_at`` is supplied by the caller so the rest of the record is
    replay-comparable. ``validation.schema_valid`` is true only when a
    validator ran and accepted the record.
    """
    _check_inputs(forecast, trace, episode_key, repository_revision)
    if replay_classification not in _REPLAY_CLASSES:
        raise ValueError(f"replay_classification must be one of {_REPLAY_CLASSES}")
    record = {
        "schema_version": 2,
        "record_type": "aurora_epistemic_trace",
        "trace_id": f"asm.trace.{episode_key}",
        "episode_id": f"asm.episode.{episode_key}",
        "authority": trace.authority,
        "classification": trace.classification,
        "created_at": created_at,
        **_trace_body(trace, repository_revision),
        "forecast": _forecast_section(forecast),
        "validation": {
            "schema_valid": False,
            "replay_classification": replay_classification,
            "validator_refs": [TRACE_SCHEMA_ID, TRACE_EXPORT_ID],
        },
        "promotion": {"eligible": False, "reason": PROMOTION_REASON},
    }
    if schema_validator is not None and schema_validator(record):
        record["validation"]["schema_valid"] = True
    return record
