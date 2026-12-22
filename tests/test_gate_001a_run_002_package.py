"""Gate-001A revision 2 retest package for the recovered-protocol wiring event (#1361)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tools.security.validate_institutional_assurance_event import (
    canonical_event_digest,
    validate_event,
)

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "docs" / "security" / "assurance_runs" / "gate-001a"
RUN = GATE / "2026-12-22-run-002-recovered-protocol-wiring-retest"
SUFFIX = "__v1.0__2026-12-22"
EVENT = RUN / f"AURORA_SECURITY__EVENT__GATE_001A_RECOVERED_PROTOCOL_WIRING{SUFFIX}.json"
PRIOR = (
    GATE
    / "2026-07-27-run-001-recovered-protocol-wiring"
    / "AURORA_SECURITY__EVENT__GATE_001A_RECOVERED_PROTOCOL_WIRING__v1.0__2026-07-27.json"
)
MANIFEST = RUN / f"AURORA_SECURITY__MANIFEST__GATE_001A_RECOVERED_PROTOCOL_WIRING_RETEST{SUFFIX}.json"
REPLAY = RUN / f"AURORA_SECURITY__RECEIPT__GATE_001A_DETERMINISTIC_REPLAY{SUFFIX}.json"
FINDINGS = RUN / f"AURORA_SECURITY__FINDINGS__GATE_001A_RECOVERED_PROTOCOL_WIRING_RETEST{SUFFIX}.json"
RECON = RUN / f"AURORA_SECURITY__EVIDENCE__GATE_001A_RUNTIME_REGISTER_RECONCILIATION{SUFFIX}.json"
REPORT = RUN / f"AURORA_SECURITY__REPORT__GATE_001A_RECOVERED_PROTOCOL_WIRING_RETEST{SUFFIX}.md"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_revision_2_validates_against_revision_1() -> None:
    event, prior = _load(EVENT), _load(PRIOR)
    assert validate_event(event, prior_event=prior) == []
    assert event["revision"] == 2
    assert event["previous_event_digest"] == canonical_event_digest(prior)


def test_revision_2_stays_simulated_and_non_substituting() -> None:
    event = _load(EVENT)
    assert event["execution_mode"] == "l1_simulated_institutional_rehearsal"
    assert event["real_world_interaction"] is False
    assert event["independent_external_assurance"] is False
    assert event["substitutes_for_real_world_review"] is False
    assert all(role["representation"] == "simulated_role" for role in event["institutional_roles"])


def test_manifest_digests_resolve() -> None:
    for entry in _load(MANIFEST)["files"]:
        path = ROOT / entry["path"]
        assert path.is_file(), entry["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"]


def test_replay_is_set_equivalent_at_the_remediation_commit() -> None:
    receipt = _load(REPLAY)
    assert receipt["baseline_commit"] == "a32e7e89dfdf949d8e2d848e94e40f856e1e8fca"
    assert receipt["step2"]["canonical_match_count"] == 0
    assert receipt["step2"]["set_equivalent"] is True
    assert receipt["step3"]["set_equivalent"] is True
    assert receipt["step3"]["canonical_match_count"] == receipt["step3"]["deterministic_match_count"]


def test_every_step_3_file_reconciles_with_the_register() -> None:
    recon = _load(RECON)
    assert recon["all_reconciled"] is True
    assert all(row["classification"] != "UNREGISTERED" for row in recon["files"])


def test_findings_resolve_ord3_and_keep_opal2_open_without_overclaiming() -> None:
    register = _load(FINDINGS)
    assert register["verdict"] == "FINDING"
    assert [item["finding_id"] for item in register["resolved"]] == ["GATE-001A-R1-F001"]
    finding = register["findings"][0]
    assert finding["severity"] == "HIGH"
    assert finding["confidence"]["shared_lineage_with_recovered_protocol"] == "UNDETERMINED"
    assert finding["confidence"]["active_ethics_enforcement"] == "NOT_PRESENT"


def test_report_keeps_simulated_output_operational() -> None:
    text = REPORT.read_text(encoding="utf-8")
    assert "Institutional process capability:** PASS" in text
    assert "Subject verification verdict:** FINDING" in text
    assert "first-class operational data" in text
    assert "not real-world signatures" in text
    assert "does not claim that a real firm" in text
