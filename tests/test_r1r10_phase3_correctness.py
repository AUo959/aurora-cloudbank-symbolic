"""Regression tests for the R1-R10 review Phase 3 correctness findings.

Source: docs/review-notes/external_reviews_2026/Aurora_CloudBank_Review_R1_R10.md
(items P3-1 to P3-9). Each test pins the corrected behaviour so the old
placeholder result cannot return.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from collections import deque
from pathlib import Path

import pytest

from src.subroutines.aurora_vision_alignment import VisionAlignmentManager
from src.subroutines.functionality_protection_guardian import (
    FunctionalityProtectionGuardian,
)
from src.subroutines.reality_sim_monitor import (
    MockRegistry,
    RealitySimMonitor,
    input_data_digest,
)
from src.subroutines.subroutine_suite import (
    AnomalyDetectionEngine,
    IntegrationValidator,
    QuantumCircuitOptimizer,
    SecurityThreatDetector,
    cancel_adjacent_inverses,
)

TOKEN = "Bearer " + "a" * 24


def _guardian() -> FunctionalityProtectionGuardian:
    # The two analysis helpers use no instance state; skip the constructor's file I/O.
    return FunctionalityProtectionGuardian.__new__(FunctionalityProtectionGuardian)


class _Registry:
    def __init__(self, provenance):
        self._provenance = provenance

    def get_provenance(self, sim_id):
        return self._provenance


@pytest.mark.unit
def test_p3_1_counted_tests_are_not_reported_as_passing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_widget.py").write_text("def test_a():\n    pass\n\ndef test_b():\n    pass\n")
    result = _guardian()._analyze_test_results("src/widget.py")
    assert result["total_tests"] == 2
    assert result["pass_rate"] is None
    assert result["passing_tests"] is None


@pytest.mark.unit
def test_p3_2_provenance_hash_mismatch_fails_and_match_passes() -> None:
    data = {"b": 2, "a": 1}
    digest = hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    assert input_data_digest(data) == digest
    base = {"inputs": {"hash": "x"}, "model": {"name": "m"}}
    good = RealitySimMonitor(registry=_Registry({**base, "input_hash": f"sha256:{digest}"}))
    bad = RealitySimMonitor(registry=_Registry({**base, "input_hash": "0" * 64}))
    assert good._check_provenance("sim", data, [], []) is True
    assert bad._check_provenance("sim", data, [], []) is False


@pytest.mark.unit
def test_p3_3_mock_registry_matches_real_provenance_shape() -> None:
    provenance = MockRegistry().get_provenance("sim")
    assert isinstance(provenance["inputs"], dict)
    assert isinstance(provenance["model"], dict)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("payload", "flagged"),
    [
        ({"query": "hello"}, False),
        ({"auth": TOKEN}, False),
        ({"auth": {"token": "a" * 24}}, False),
        ({"auth": ""}, True),
        ({"authorization": "Basic abc"}, True),
        ({"path": "../../etc/passwd"}, True),
    ],
)
def test_p3_4_unauthorized_access_detection(payload, flagged) -> None:
    assert SecurityThreatDetector()._detect_unauthorized_access(payload) is flagged


@pytest.mark.unit
@pytest.mark.asyncio
async def test_p3_5_baseline_is_per_metric_and_uses_recent_samples() -> None:
    engine = AnomalyDetectionEngine(config={"anomaly_threshold": 3.0, "min_baseline_samples": 5})
    for value in (100.0, 101.0, 99.0, 100.0, 100.0):
        await engine.detect_anomalies("latency_ms", value)
    window = await engine._get_baseline("latency_ms")
    other = await engine._get_baseline("error_rate")
    assert window["source"] == "rolling_window"
    assert window["mean"] == pytest.approx(100.0)
    assert other["source"] == "configured_default"
    from_context = await engine._get_baseline("x", {"baseline": 5.0, "std_dev": 1.0})
    assert (from_context["mean"], from_context["std"], from_context["source"]) == (5.0, 1.0, "context")


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("steady,normal,spike", [(50.0, 50.0, 1000.0), (0.0, 0.0, 1.0), (0.1, 0.1, 0.2)])
async def test_a_change_from_a_constant_baseline_is_an_anomaly(steady, normal, spike) -> None:
    engine = AnomalyDetectionEngine(config={"anomaly_threshold": 3.0, "min_baseline_samples": 5})
    engine._samples["steady"] = deque([steady] * 5)
    assert await engine.detect_anomalies("steady", normal) is None
    found = await engine.detect_anomalies("steady", spike)
    assert found is not None and found.metadata["baseline_std"] == 0.0


@pytest.mark.unit
@pytest.mark.asyncio
async def test_p3_6_circuit_optimizer_reports_only_real_reductions() -> None:
    optimizer = QuantumCircuitOptimizer()
    gates = [{"name": "H", "qubits": [0]}, {"name": "H", "qubits": [0]}, {"name": "CX", "qubits": [0, 1]}]
    result = await optimizer.optimize_circuit({"gates": gates})
    assert result["gate_count_after"] == 1
    assert result["optimized_circuit"]["gates"] == [{"name": "CX", "qubits": [0, 1]}]
    no_list = await optimizer.optimize_circuit({"gate_count": 40})
    assert no_list["gate_count_after"] == 40
    assert no_list["reduction_percent"] == 0.0
    assert cancel_adjacent_inverses(["S", "SDG", "T"]) == ["T"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_p3_7_module_health_reports_import_failures() -> None:
    validator = IntegrationValidator()
    missing = await validator._check_module_health("definitely_not_a_module_r1r10")
    present = await validator._check_module_health("json.decoder")
    assert missing["status"] == "error"
    assert "ModuleNotFoundError" in missing["error"]
    assert present["status"] == "ok"


@pytest.mark.unit
def test_p3_8_empty_review_window_is_a_warning() -> None:
    manager = VisionAlignmentManager(review_interval_days=30)
    result = manager.periodic_alignment_review(datetime.now(UTC) - timedelta(days=31))
    assert result.computations_reviewed == 0
    assert result.overall_health == "warning"
    assert "No computations recorded in review window" in result.recommendations


@pytest.mark.unit
def test_p3_9_documentation_coverage_counts_docstrings_only() -> None:
    content = 'TEMPLATE = """not a docstring"""\n\ndef documented():\n    """Yes."""\n\ndef bare():\n    return 1\n'
    assert _guardian()._analyze_documentation_coverage(content) == pytest.approx(0.5)
