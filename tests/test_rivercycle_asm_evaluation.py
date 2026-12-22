"""RiverCycle read-only evaluation interface for the Aurora State Model (#1468)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from modules.rivercycle import observe_run_export
from modules.rivercycle.asm_evaluation import asm_evaluation_record

FIXTURE = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "rivercycle"
    / "l1_seed1337_tick8_export.json"
)


def _frame():
    return observe_run_export(json.loads(FIXTURE.read_text()))


def test_record_is_evaluation_telemetry_only():
    record = asm_evaluation_record(_frame())
    assert record["authority"] == "evaluation"
    assert record["classification"] == "telemetry"
    assert record["telemetry_role"] == "observation_only"
    assert record["training_signal"] is False
    assert record["reward_for_measured_run"] is False
    assert record["promotion_eligibility"] == "ineligible"
    assert "ASM-INV-009" in record["asm_contract"]["invariants"]


def test_record_keeps_provenance_and_readings():
    frame = _frame()
    record = asm_evaluation_record(frame)
    assert record["provenance"]["frame_id"] == frame.frame_id
    assert record["provenance"]["run_id"] == frame.run_id
    assert record["readings"] == [r.to_dict() for r in frame.readings]
    json.dumps(record)


def test_record_is_deterministic():
    assert asm_evaluation_record(_frame()) == asm_evaluation_record(_frame())


def test_record_takes_only_a_frame():
    with pytest.raises(TypeError):
        asm_evaluation_record({"readings": []})
