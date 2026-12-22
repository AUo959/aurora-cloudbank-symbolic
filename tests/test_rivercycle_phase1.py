"""RiverCycle Phase 1 passive diagnostics (issue #1467)."""

from __future__ import annotations

import ast
import copy
import json
from pathlib import Path

import jsonschema
import pytest

from modules.rivercycle import (
    FORMULAS,
    Reading,
    RiverCycleInputError,
    RiverMediumFrame,
    Riverthread808Frame,
    observe_run_export,
)
from modules.rivercycle.harness import Schedule, compare, fixture_export

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "rivercycle"
SCHEMA = json.loads(
    (
        ROOT / "schemas" / "rivercycle" / "rivercycle_telemetry.v1.schema.json"
    ).read_text()
)
PACKAGE = ROOT / "modules" / "rivercycle"


def _export() -> dict:
    return json.loads((FIXTURES / "l1_seed1337_tick8_export.json").read_text())


def _readings(frame: RiverMediumFrame) -> dict[str, Reading]:
    return {r.name: r for r in frame.readings}


def test_fixture_frame_matches_golden_frame():
    golden = json.loads((FIXTURES / "l1_seed1337_tick8_frame.json").read_text())
    assert observe_run_export(_export()).to_dict() == golden


def test_frame_validates_against_schema_and_round_trips():
    frame = observe_run_export(_export())
    data = frame.to_dict()
    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    jsonschema.Draft202012Validator(SCHEMA).validate(data)
    again = RiverMediumFrame.from_dict(json.loads(frame.to_json()))
    assert again == frame
    assert again.to_dict() == data


def test_every_reading_names_a_versioned_formula_with_unit_and_range():
    frame = observe_run_export(_export(), window_ticks=8)
    for reading in frame.readings:
        assert reading.formula_id in FORMULAS
        assert reading.unit
        low, high = reading.value_range
        if reading.value is not None and low is not None:
            assert reading.value >= low
        if reading.value is not None and high is not None:
            assert reading.value <= high


def test_known_values_on_fixture():
    readings = _readings(observe_run_export(_export(), window_ticks=8))
    assert readings["flow.events"].value == pytest.approx(4.0)
    assert readings["pressure.communications_backlog"].status == "observed"
    assert readings["pressure.communications_backlog"].value == 0.0
    assert readings["coherence.ledger_linkage"].value == 1.0
    # Messages sent at ticks 0 and 3 reach the station record one tick later.
    assert readings["recovery.message_delivery_latency"].value == pytest.approx(1.0)


def test_quarantined_crew_complement_is_unavailable_not_fabricated():
    reading = _readings(observe_run_export(_export()))["social.per_crew_message_load"]
    assert reading.status == "unavailable"
    assert reading.value is None
    assert "quarantined" in reading.reason


def test_missing_inputs_are_reported_unavailable():
    export = _export()
    for key in ("communications", "station_records", "fleet"):
        export.pop(key)
    frame = observe_run_export(export)
    readings = _readings(frame)
    for name in (
        "flow.communications_inbound",
        "flow.fleet_transitions",
        "pressure.communications_backlog",
        "pressure.fleet_operating_fraction",
        "coherence.ledger_linkage",
        "recovery.message_delivery_latency",
    ):
        assert readings[name].status == "unavailable", name
        assert readings[name].value is None
        assert readings[name].reason
    channels = {c.channel_id: c for c in frame.channels}
    assert channels["fleet_transitions"].available is False


def test_absent_manifest_fails_observably():
    export = _export()
    export.pop("manifest")
    with pytest.raises(RiverCycleInputError):
        observe_run_export(export)
    with pytest.raises(ValueError):
        observe_run_export(_export(), window_ticks=0)


def test_observer_does_not_mutate_the_export():
    export = _export()
    before = copy.deepcopy(export)
    frame = observe_run_export(export)
    assert export == before
    frame.to_dict()["readings"].clear()
    assert export == before


def test_reading_rejects_a_value_without_matching_status():
    with pytest.raises(ValueError):
        Reading("x", "unavailable", "u", value=1.0, reason="r")
    with pytest.raises(ValueError):
        Reading("x", "derived", "u")
    with pytest.raises(ValueError):
        Reading("x", "unavailable", "u")


def test_riverthread_808_frame_is_observe_only():
    for kwargs in (
        {"regulation_enabled": True},
        {"relay_action": True},
        {"mode": "regulate"},
    ):
        with pytest.raises(ValueError):
            Riverthread808Frame(**kwargs)


def test_frame_cannot_claim_canon_or_another_phase():
    data = observe_run_export(_export()).to_dict()
    for key, value in (("canon_status", "canon"), ("phase", "phase2_regulation")):
        with pytest.raises(ValueError):
            RiverMediumFrame.from_dict({**data, key: value})


BANNED_CALLS = {
    "open",
    "write_text",
    "write_bytes",
    "mkdir",
    "unlink",
    "system",
    "Popen",
}
# The harness drives the runtime on purpose; the observer, types and formulas never do.
RUNTIME_CALLS = {
    "advance",
    "send_communication",
    "observe",
    "next_float",
    "randint",
    "random",
}


def _call_name(node: ast.Call) -> str:
    func = node.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")


def _imported(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    if isinstance(node, ast.ImportFrom):
        return [node.module or ""]
    return []


def _violations(path: Path) -> list[str]:
    banned = BANNED_CALLS if path.name == "harness.py" else BANNED_CALLS | RUNTIME_CALLS
    found = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Call) and _call_name(node) in banned:
            found.append(f"{path.name} calls {_call_name(node)}")
        found += [
            f"{path.name} imports {n}"
            for n in _imported(node)
            if n.split(".")[0] == "random"
        ]
    return found


def test_package_source_writes_nothing_and_has_no_feedback_path():
    assert [v for path in PACKAGE.glob("*.py") for v in _violations(path)] == []


def test_fixture_export_is_byte_stable():
    assert fixture_export() == fixture_export()


@pytest.mark.parametrize("seed", [1337, 42])
def test_runs_match_with_rivercycle_on_and_off(seed):
    schedule = Schedule(
        seed=seed, ticks=10, messages={0: ("status check",), 4: ("second message",)}
    )
    result = compare(schedule)
    assert result["projections_match"], result
    assert result["rng_untouched"], result
    assert result["rng_counter_on"] == schedule.ticks
    assert result["frames"] == schedule.ticks
    jsonschema.Draft202012Validator(SCHEMA).validate(result["last_frame"])
