"""Tests for the QSFE export to the Aurora State Model epistemic trace (ASM-003)."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modules.qgia.asm_trace import (
    EVIDENCE_RULE_ID,
    TRACE_SCHEMA_ID,
    build_epistemic_trace,
    evidence_fragments_from_visible_state,
)
from modules.qgia.forecast_engine import QSFE_VERSION, QGIAForecastEngine
from modules.qgia.scenario import iran_nuclear_escalation
from modules.qgia.schemas import ObservationMask, ScenarioInput

SCHEMA_PATH = Path(__file__).parent / "fixtures" / "asm" / "aurora_epistemic_trace_v2.schema.json"
SCHEMA_SHA256 = "889f39df0a641764412c1d9e1c6f9f2c14e976400c59932222677d82c6a788cd"
REVISION = "0" * 40
CREATED_AT = "2026-12-09T00:00:00Z"

# A small world-state slice shaped like the root ASM-002 adapter's (D2 minimal slice).
SLICE = {
    "conflicts": {
        "C1": {"casualty_index": 3.5, "deescalation_probability": 0.4, "phase": "active", "turns_active": 4},
    },
    "factions": {
        "F/1": {"military_strength": 0.8, "reputation": 0.6, "trust_scores": {"F2": 0.3}},
        "F2": {"military_strength": 0.5, "reputation": 0.7, "trust_scores": {}},
    },
    "treaties": {"T1": {"enforcement_level": 0.9, "is_active": True, "phase": "ratified"}},
}


def _visible(prefixes):
    """Return the slice restricted to the given top-level/second-level prefixes, plus hidden leaf paths."""
    visible, hidden = {}, []
    for root, entries in SLICE.items():
        for key, value in entries.items():
            if (root, key) in prefixes or (root, None) in prefixes:
                visible.setdefault(root, {})[key] = value
            else:
                token = key.replace("~", "~0").replace("/", "~1")
                hidden.extend(f"/{root}/{token}/{leaf}" for leaf in _flat(value))
    return visible, sorted(hidden)


def _flat(value, prefix=""):
    if isinstance(value, dict) and value:
        return [leaf for key in sorted(value) for leaf in _flat(value[key], f"{prefix}/{key}" if prefix else key)]
    return [prefix]


def _masked_run(engine, mask_id, prefixes, epistemic_seed=5):
    visible, hidden = _visible(prefixes)
    fragments = evidence_fragments_from_visible_state(mask_id, visible)
    mask = ObservationMask(
        mask_id=mask_id,
        evidence_refs=[ref for fragment in fragments for ref in fragment["evidence_refs"]],
        hidden_state_paths=hidden,
    )
    scenario = ScenarioInput(
        scenario_id="gumas-turn",
        title="GUMAS turn",
        description="Masked world-state evidence.",
        region="Middle East",
        domain="military",
        evidence_fragments=fragments,
    )
    return engine.run_forecast_with_trace(scenario, epistemic_seed=epistemic_seed, observation_mask=mask)


@pytest.fixture(scope="module")
def engine():
    """Build one engine for the module."""
    return QGIAForecastEngine(seed=42)


@pytest.fixture(scope="module")
def validator():
    """Load the mirrored root trace schema, checking it is the pinned copy."""
    raw = SCHEMA_PATH.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == SCHEMA_SHA256, "schema mirror changed; recopy from root and repin"
    schema = json.loads(raw)
    assert schema["$id"] == TRACE_SCHEMA_ID
    return Draft202012Validator(schema)


class TestEvidenceRule:

    def test_one_fragment_per_group_with_declared_reliability(self):
        fragments = evidence_fragments_from_visible_state("m1", SLICE)
        assert [f["fragment_id"] for f in fragments] == [
            "asm.evidence.m1:/conflicts/C1",
            "asm.evidence.m1:/factions/F2",
            "asm.evidence.m1:/factions/F~11",
            "asm.evidence.m1:/treaties/T1",
        ]
        by_id = {f["fragment_id"].split(":", 1)[1]: f for f in fragments}
        # Only deescalation_probability is a unit value; casualty_index, phase, turns_active are ignored.
        assert by_id["/conflicts/C1"]["reliability"] == 0.4
        assert by_id["/conflicts/C1"]["source"] == "conflicts"
        # The empty trust_scores object is a leaf but not a unit value.
        assert by_id["/factions/F2"]["paths"] == [
            "/factions/F2/military_strength",
            "/factions/F2/reputation",
            "/factions/F2/trust_scores",
        ]
        assert by_id["/factions/F2"]["reliability"] == 0.6
        assert by_id["/factions/F~11"]["reliability"] == round((0.8 + 0.6 + 0.3) / 3, 6)
        assert by_id["/treaties/T1"]["reliability"] == round((0.9 + 1.0) / 2, 6)
        for fragment in fragments:
            assert fragment["rule"] == EVIDENCE_RULE_ID
            assert fragment["evidence_refs"] == [f"asm.evidence.m1:{path}" for path in fragment["paths"]]

    def test_group_without_unit_values_is_neutral(self):
        fragments = evidence_fragments_from_visible_state("m", {"conflicts": {"C9": {"phase": "x", "turns": 7}}})
        assert fragments[0]["reliability"] == 0.5

    def test_mask_id_is_required(self):
        with pytest.raises(ValueError, match="mask_id"):
            evidence_fragments_from_visible_state("", SLICE)


class TestMaskedForecast:

    def test_masks_change_beliefs_and_are_recorded(self, engine):
        _, full = _masked_run(engine, "full", {("factions", None), ("conflicts", None), ("treaties", None)})
        _, partial = _masked_run(engine, "treaties_only", {("treaties", None)})
        assert full.observation_mask.hidden_state_paths == ()
        assert partial.observation_mask.mask_id == "treaties_only"
        assert "/factions/F~11/military_strength" in partial.observation_mask.hidden_state_paths
        assert full.snapshots[0] != partial.snapshots[0]
        assert full.network_hash == partial.network_hash

    def test_fragment_naming_a_hidden_path_is_rejected(self, engine):
        visible, hidden = _visible({("treaties", None)})
        fragments = evidence_fragments_from_visible_state("leak", visible)
        fragments.append(
            {
                "source": "factions",
                "reliability": 0.9,
                "paths": [hidden[0]],
                "evidence_refs": [f"asm.evidence.leak:{hidden[0]}"],
            }
        )
        allowed = [ref for fragment in fragments for ref in fragment["evidence_refs"]]
        mask = ObservationMask(mask_id="leak", evidence_refs=allowed, hidden_state_paths=hidden)
        scenario = ScenarioInput(
            scenario_id="leak",
            title="",
            description="",
            region="Middle East",
            domain="military",
            evidence_fragments=fragments,
        )
        with pytest.raises(ValueError, match="outside mask leak: hidden="):
            engine.run_forecast_with_trace(scenario, epistemic_seed=1, observation_mask=mask)

    def test_fragment_ref_outside_the_mask_is_rejected(self, engine):
        visible, hidden = _visible({("treaties", None)})
        fragments = evidence_fragments_from_visible_state("narrow", visible)
        mask = ObservationMask(mask_id="narrow", evidence_refs=[], hidden_state_paths=hidden)
        scenario = ScenarioInput(
            scenario_id="narrow",
            title="",
            description="",
            region="Middle East",
            domain="military",
            evidence_fragments=fragments,
        )
        with pytest.raises(ValueError, match="unknown_refs"):
            engine.run_forecast_with_trace(scenario, epistemic_seed=1, observation_mask=mask)

    @pytest.mark.parametrize(
        ("extra", "message"),
        [
            ({"source": "x", "reliability": 0.9}, "must name paths and evidence_refs"),
            ({"paths": ["/treaties/T1/phase"]}, "must name paths and evidence_refs"),
            ({"paths": "/factions/F2/reputation", "refs": True}, "must name paths and evidence_refs"),
            ({"paths": ["/treaties/T1/phase", 7], "refs": True}, "must name paths and evidence_refs"),
            ({"paths": ["/factions"], "refs": True}, "hidden="),
            ({"paths": ["/elsewhere/X"], "evidence_refs": ["asm.evidence.m:/treaties/T1/phase"]}, "must be exactly"),
            ({"paths": ["/factions/F2/trust_scores/F9"], "refs": True}, "hidden="),
        ],
    )
    def test_fragments_without_provenance_or_overlapping_hidden_paths_are_rejected(self, engine, extra, message):
        visible, hidden = _visible({("treaties", None)})
        fragments = evidence_fragments_from_visible_state("m", visible)
        fragment = dict(extra)
        allowed = list(fragments[0]["evidence_refs"])
        if fragment.pop("refs", False):
            fragment["evidence_refs"] = [f"asm.evidence.m:{path}" for path in fragment["paths"]]
            allowed += fragment["evidence_refs"] if isinstance(fragment["paths"], list) else []
        mask = ObservationMask(mask_id="m", evidence_refs=allowed, hidden_state_paths=hidden)
        scenario = ScenarioInput(
            scenario_id="m",
            title="",
            description="",
            region="Middle East",
            domain="military",
            evidence_fragments=[*fragments, fragment],
        )
        with pytest.raises(ValueError, match=message):
            engine.run_forecast_with_trace(scenario, epistemic_seed=1, observation_mask=mask)

    def test_trace_keeps_the_mask_it_ran_under(self, engine):
        visible, hidden = _visible({("treaties", None)})
        fragments = evidence_fragments_from_visible_state("m", visible)
        refs = [ref for fragment in fragments for ref in fragment["evidence_refs"]]
        mask = ObservationMask(mask_id="m", evidence_refs=refs, hidden_state_paths=hidden)
        scenario = ScenarioInput(
            scenario_id="m",
            title="",
            description="",
            region="Middle East",
            domain="military",
            evidence_fragments=fragments,
        )
        _, trace = engine.run_forecast_with_trace(scenario, epistemic_seed=1, observation_mask=mask)
        refs.append("asm.evidence.m:/later")
        hidden.clear()
        assert "asm.evidence.m:/later" not in trace.observation_mask.evidence_refs
        assert trace.observation_mask.hidden_state_paths
        with pytest.raises(AttributeError):
            trace.observation_mask.evidence_refs.append("x")

    def test_hidden_paths_must_be_pointers(self):
        with pytest.raises(ValueError, match="JSON Pointers"):
            ObservationMask(mask_id="m", evidence_refs=[], hidden_state_paths=["factions/F1"])


class TestDynamics:

    def test_scores_follow_the_receipt_rules(self, engine):
        forecast, trace = engine.run_forecast_with_trace(iran_nuclear_escalation(), epistemic_seed=3)
        dynamics = trace.dynamics
        assert trace.qsfe_version == QSFE_VERSION
        assert dynamics.dissent_count == forecast.tier_assessments[0].dissent_count
        assert dynamics.dissent_score == pytest.approx(dynamics.dissent_count / trace.cell_size)
        assert dynamics.echo_risk == pytest.approx(dynamics.echo_member_count / trace.cell_size)
        assert len(dynamics.echo_chambers) == len(forecast.echo_chamber_warnings)
        for chamber, warning in zip(dynamics.echo_chambers, forecast.echo_chamber_warnings):
            assert warning.startswith(f"Echo chamber detected: {chamber.member_count} analysts")
        groups = trace.snapshots[-1].aggregate_beliefs
        total = sum(g.member_count for g in groups)
        overall = sum(g.member_count * g.belief_mean for g in groups) / total
        between = sum(g.member_count * (g.belief_mean - overall) ** 2 for g in groups) / total
        assert dynamics.polarization_score == pytest.approx(min(1.0, between / 0.25))
        assert not any(agent.agent_id in trace.model_dump_json() for agent in engine.agents)

    def test_trace_is_identical_across_hash_seeds(self):
        script = (
            "from modules.qgia.forecast_engine import QGIAForecastEngine\n"
            "from modules.qgia.scenario import iran_nuclear_escalation\n"
            "engine = QGIAForecastEngine(seed=42)\n"
            "_, trace = engine.run_forecast_with_trace(iran_nuclear_escalation(), epistemic_seed=3)\n"
            "print(trace.model_dump_json())\n"
        )
        root = Path(__file__).resolve().parents[1]
        outputs = set()
        for hash_seed in ("1", "2", "3"):
            env = {**os.environ, "PYTHONHASHSEED": hash_seed}
            result = subprocess.run(
                [sys.executable, "-c", script], cwd=root, env=env, capture_output=True, text=True, check=True
            )
            outputs.add(result.stdout)
        assert len(outputs) == 1

    def test_snapshots_carry_no_whole_run_confidence(self, engine):
        _, trace = engine.run_forecast_with_trace(iran_nuclear_escalation(), epistemic_seed=3)
        assert all(
            group.confidence_mean is None for snapshot in trace.snapshots for group in snapshot.aggregate_beliefs
        )


class TestTraceExport:

    def _record(self, engine, **kwargs):
        forecast, trace = _masked_run(engine, "factions_only", {("factions", None)})
        return build_epistemic_trace(
            forecast,
            trace,
            episode_key="gumas_canonical_v1.w42.e5.factions_only.t01",
            repository_revision=REVISION,
            created_at=CREATED_AT,
            **kwargs,
        )

    def test_record_validates_against_root_schema(self, engine, validator):
        record = self._record(engine, schema_validator=validator.is_valid)
        errors = sorted(validator.iter_errors(record), key=lambda error: list(error.path))
        assert not errors, [error.message for error in errors[:5]]
        assert record["validation"]["schema_valid"] is True
        assert record["trace_id"] == "asm.trace.gumas_canonical_v1.w42.e5.factions_only.t01"
        assert record["episode_id"] == "asm.episode.gumas_canonical_v1.w42.e5.factions_only.t01"
        assert record["producer"]["version"] == QSFE_VERSION
        assert record["storage"] == {"granularity": "aggregate_only"}
        assert record["observation_mask"]["mask_id"] == "factions_only"
        assert [o["label"] for o in record["forecast"]["outcomes"]] == [
            "tier1:Most Likely",
            "tier2:Plausible Alternative",
            "tier3:Tail Risk",
        ]
        assert "confidence_mean" not in json.dumps(record["snapshots"])

    def test_values_are_plain_json_types(self, engine):
        record = self._record(engine)

        def walk(value):
            if isinstance(value, dict):
                return all(walk(item) for item in value.values())
            if isinstance(value, list):
                return all(walk(item) for item in value)
            return type(value) in (str, int, float, bool) or value is None

        assert walk(record)
        assert record["validation"]["schema_valid"] is False

    def test_replay_is_byte_stable(self, engine):
        first = json.dumps(self._record(engine), sort_keys=True)
        engine.run_forecast(iran_nuclear_escalation())  # advance the engine's own noise RNG
        again = json.dumps(self._record(engine), sort_keys=True)
        fresh = json.dumps(self._record(QGIAForecastEngine(seed=42)), sort_keys=True)
        assert first == again == fresh

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"episode_key": "bad key"}, "episode_key"),
            ({"repository_revision": "abc"}, "repository_revision"),
            ({"replay_classification": "maybe"}, "replay_classification"),
        ],
    )
    def test_bad_arguments_are_rejected(self, engine, kwargs, message):
        forecast, trace = _masked_run(engine, "m", {("factions", None)})
        arguments = {
            "episode_key": "k",
            "repository_revision": REVISION,
            "created_at": CREATED_AT,
            "replay_classification": "not_run",
        }
        arguments.update(kwargs)
        with pytest.raises(ValueError, match=message):
            build_epistemic_trace(forecast, trace, **arguments)

    def test_unmasked_trace_cannot_be_exported(self, engine):
        forecast, trace = engine.run_forecast_with_trace(iran_nuclear_escalation(), epistemic_seed=3)
        with pytest.raises(ValueError, match="observation_mask"):
            build_epistemic_trace(
                forecast,
                trace,
                episode_key="k",
                repository_revision=REVISION,
                created_at=CREATED_AT,
            )
