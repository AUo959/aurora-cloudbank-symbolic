"""Tests for the consolidated ARC chain importer (tools/salvage/arc_chain.py)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import jsonschema
import pytest

from tools.salvage import arc_chain
from tools.salvage.arc_chain import ArcImportError

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "salvage" / "arc_chain_sample.json"
ARCHAEOLOGY_SCHEMA = REPO_ROOT / "schemas" / "salvage" / "corpus_archaeology_input.schema.json"


@pytest.fixture
def payload() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_load_fixture_keeps_events_in_order():
    chain = arc_chain.load_arc_export(FIXTURE)
    assert [e.arc_type for e in chain.events] == ["INIT_ARC", "UPLOAD_ARC", "ETHICS_ARC"]
    assert chain.thread_id == "aurora.thread.sample.v1"
    assert len(chain.source_sha256) == 64


def test_repeated_types_are_not_collapsed(payload):
    extra = copy.deepcopy(payload["arc_chain"][1])
    extra["anchor_pair"] = ["0x003", "0x004"]
    extra["timestamp"] = "2025-09-21T17:00:00Z"
    payload["arc_chain"].append(extra)
    summary = arc_chain.summarize(arc_chain.parse_arc_export(payload))
    assert summary["event_types"]["UPLOAD_ARC"] == 2
    assert summary["total_events"] == 4


def test_drift_parsing_variants():
    assert arc_chain.parse_drift("-0.3%") == pytest.approx(-0.3)
    assert arc_chain.parse_drift("Δ0.000") == 0.0
    assert arc_chain.parse_drift("+1.5") == pytest.approx(1.5)
    assert arc_chain.parse_drift(None) is None
    assert arc_chain.parse_drift("n/a") is None


def test_summary_of_fixture(payload):
    summary = arc_chain.summarize(arc_chain.parse_arc_export(payload))
    assert summary["anchor_breaks"] == []
    assert summary["sealed"] is True
    assert summary["archive_ready"] is True
    assert summary["checksum_status"] == "unverifiable"
    assert summary["anomalies"] == ["checksum_unverifiable"]
    assert summary["timeline"]["duration_seconds"] == pytest.approx(16 * 3600 + 3 * 60 + 44)


def test_full_checksum_verifies_and_mismatch_rejects(payload):
    payload["validation"]["checksums"]["arc_chain"] = "SHA256:" + arc_chain.canonical_chain_digest(payload["arc_chain"])
    assert arc_chain.parse_arc_export(payload).checksum_status == "verified"
    payload["arc_chain"][0]["summary"] = "tampered"
    with pytest.raises(ArcImportError, match="checksum"):
        arc_chain.parse_arc_export(payload)


def test_anchor_break_and_out_of_order_detected(payload):
    payload["arc_chain"][2]["anchor_pair"] = ["0x999", "0x003"]
    payload["arc_chain"][2]["timestamp"] = "2025-09-20T00:00:00Z"
    anomalies = arc_chain.summarize(arc_chain.parse_arc_export(payload))["anomalies"]
    assert "anchor_break_after::1" in anomalies
    assert "timeline_out_of_order" in anomalies


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda p: p.update(schema="OTHER"), "unsupported ARC schema"),
        (lambda p: p.update(arc_chain={}), "not a list"),
        (lambda p: p["validation"].update(validation_passed=False), "validation_passed"),
        (lambda p: p["arc_chain"][0].pop("anchor_pair"), "anchor_pair"),
        (lambda p: p["arc_chain"][0].update(timestamp="yesterday"), "timestamp"),
        (lambda p: p.pop("thread_id"), "thread_id"),
    ],
)
def test_invalid_payloads_rejected(payload, mutate, message):
    mutate(payload)
    with pytest.raises(ArcImportError, match=message):
        arc_chain.parse_arc_export(payload)


def test_unvalidated_export_allowed_when_requested(payload):
    payload["validation"]["validation_passed"] = False
    chain = arc_chain.parse_arc_export(payload, require_validation_flag=False)
    assert len(chain.events) == 3


def test_redaction_masks_pii_paths_and_keys(payload):
    payload["arc_chain"][1][
        "summary"
    ] = "sent by someone@example.com from /Users/someone/dev with sk-abcdefghijklmnopqrstuv"
    summary = arc_chain.parse_arc_export(payload).events[1].summary
    assert "example.com" not in summary
    assert "/Users/someone" not in summary
    assert "sk-abc" not in summary
    assert "[REDACTED_EMAIL]" in summary


def test_archaeology_envelope_matches_schema(payload):
    chain = arc_chain.parse_arc_export(payload)
    envelope = arc_chain.to_archaeology_input([chain], "arc-test")
    schema = json.loads(ARCHAEOLOGY_SCHEMA.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema).validate(envelope)
    assert envelope["sources"][0]["source_ref"] == "arc:aurora.thread.sample.v1"
    assert "UPLOAD_ARC" in envelope["sources"][0]["content"]


def test_archaeology_requires_a_chain():
    with pytest.raises(ArcImportError):
        arc_chain.to_archaeology_input([], "empty")


def test_cli_analyze_and_convert(tmp_path, capsys):
    assert arc_chain.main(["analyze", str(FIXTURE), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["total_events"] == 3
    out = tmp_path / "corpus.json"
    assert arc_chain.main(["to-archaeology", str(FIXTURE), "--corpus-id", "c1", "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["corpus_id"] == "c1"


def test_cli_reports_errors(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert arc_chain.main(["analyze", str(bad)]) == 2
    assert "error:" in capsys.readouterr().err


def test_envelope_runs_through_corpus_archaeology(payload):
    from tools.salvage.corpus_archaeology import analyze_corpus

    envelope = arc_chain.to_archaeology_input([arc_chain.parse_arc_export(payload)], "arc-e2e")
    report = analyze_corpus(envelope, generated_at="2026-12-12T00:00:00Z")
    assert report["corpus_id"] == "arc-e2e"
    assert report["read_only"] is True
    assert len(report["sources"]) == 1
