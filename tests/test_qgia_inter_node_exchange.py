"""Tests for the QGIA inter-node exchange adapter (issue #1897)."""

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.constellation.qgia_exchange import (
    ORION_NODE,
    QGIA_NODE,
    ExchangeAdapter,
    ExchangeAuditError,
    ExchangeAuditLog,
    ExchangeStateError,
    caelion_anchor_for,
    main,
    payload_digest,
)

NOW = datetime(2026, 12, 23, 8, 0, tzinfo=timezone.utc)
SCHEMA = Path(__file__).resolve().parent.parent / "constellation-contracts/schemas/inter-node-exchange.schema.json"


def _envelope(**overrides):
    """Return a valid, anchored QGIA -> Orion intelligence product exchange, with overrides."""
    envelope = {
        "exchange_id": "xch-0001",
        "protocol": "INTER_NODE_EXCHANGE_v1.0",
        "source_node": QGIA_NODE,
        "target_node": ORION_NODE,
        "exchange_type": "intelligence_product_sharing",
        "purpose": "Share the weekly Tier I forecast for crew review",
        "ethics_justification": "Aggregate forecast, no personal data",
        "consent_ref": "consent:orion:intel-products:2026",
        "charter": "Picard_Delta_3",
        "classification": "internal",
        "timestamp": NOW.isoformat(),
        "payload": {"forecast_id": "f-1", "tiers": [{"tier": "I", "probability": 0.4}]},
    }
    envelope.update(overrides)
    envelope["caelion_anchor"] = caelion_anchor_for(envelope)
    return envelope


def _adapter(audit=None):
    """Return an adapter with a fixed clock."""
    return ExchangeAdapter(audit or ExchangeAuditLog(), clock=lambda: NOW)


def _codes(envelope):
    """Evaluate an envelope and return its codes."""
    return _adapter().evaluate(envelope).codes


@pytest.mark.unit
def test_valid_exchange_is_allowed_and_recorded():
    """A complete exchange passes every step and leaves one audit record."""
    adapter = _adapter()
    decision = adapter.evaluate(_envelope())
    assert decision.allowed and decision.codes == []
    records = adapter.audit.records("xch-0001")
    assert [(r["kind"], r["outcome"]) for r in records] == [("evaluation", "allowed")]
    assert records[0]["body"]["payload_sha256"] == payload_digest(_envelope())


@pytest.mark.unit
@pytest.mark.parametrize(
    ("field", "code"),
    [
        ("charter", "XCH-E101"),
        ("purpose", "XCH-E102"),
        ("ethics_justification", "XCH-E103"),
        ("consent_ref", "XCH-E104"),
    ],
)
def test_ethics_step_fails_closed(field, code):
    """Missing purpose, justification, consent or charter refuses the exchange at step 1."""
    envelope = _envelope()
    envelope.pop(field)
    decision = _adapter().evaluate(envelope)
    assert not decision.allowed
    assert code in decision.codes
    assert next(f.step for f in decision.findings if f.code == code) == "1_axiomera_ethics"


@pytest.mark.unit
def test_missing_or_wrong_caelion_anchor_fails_closed():
    """No anchor, a malformed anchor, or one that does not match the content is refused at step 2."""
    missing = _envelope()
    missing.pop("caelion_anchor")
    assert "XCH-E201" in _codes(missing)
    assert "XCH-E202" in _codes({**_envelope(), "caelion_anchor": "anchor-1"})
    tampered = _envelope()
    tampered["payload"] = {"forecast_id": "f-2"}
    assert "XCH-E203" in _codes(tampered)


@pytest.mark.unit
def test_transparency_requires_explicit_classification_and_plain_payload():
    """Step 3 refuses hidden classification and encoded payloads."""
    assert "XCH-E301" in _codes(_envelope(classification=" "))
    assert "XCH-E302" in _codes(_envelope(content_encoding="base64"))


@pytest.mark.unit
def test_delivery_enforces_permitted_types_and_directions():
    """Step 4 refuses unknown types and wrong directions."""
    assert "XCH-E401" in _codes(_envelope(exchange_type="bulk_data_dump"))
    wrong_way = _envelope(source_node=ORION_NODE, target_node=QGIA_NODE)
    assert "XCH-E402" in _codes(wrong_way)
    both_ways = _envelope(exchange_type="personnel_profile_query", source_node=ORION_NODE, target_node=QGIA_NODE)
    assert _codes(both_ways) == []


@pytest.mark.unit
def test_halo_validates_the_timestamp():
    """Step 5 refuses naive, unparseable and out-of-window timestamps."""
    assert "XCH-E501" in _codes(_envelope(timestamp="2026-12-23T08:00:00"))
    assert "XCH-E501" in _codes(_envelope(timestamp="yesterday"))
    assert "XCH-E502" in _codes(_envelope(timestamp=(NOW - timedelta(hours=1)).isoformat()))
    assert "XCH-E502" in _codes(_envelope(timestamp=(NOW + timedelta(hours=1)).isoformat()))


@pytest.mark.unit
def test_refused_exchange_is_recorded_without_its_payload():
    """Every exchange is recorded, refused ones too, and the payload itself is never stored."""
    adapter = _adapter()
    envelope = _envelope(consent_ref="", payload={"name": "a person"})
    decision = adapter.evaluate(envelope)
    assert not decision.allowed and decision.audit_id is not None
    record = adapter.audit.records("xch-0001")[0]
    assert record["outcome"] == "refused" and "XCH-E104" in record["body"]["codes"]
    assert "a person" not in json.dumps(record)


class _BrokenAudit(ExchangeAuditLog):
    """Audit log whose writes always fail."""

    def append(self, kind, outcome, body, when):
        """Fail every write."""
        raise ExchangeAuditError("disk full")

    def append_allowed(self, body, when):
        """Fail every write."""
        raise ExchangeAuditError("disk full")


@pytest.mark.unit
def test_unrecordable_exchange_is_refused():
    """Step 6: if the audit write fails, an otherwise valid exchange is refused."""
    decision = _adapter(_BrokenAudit()).evaluate(_envelope())
    assert not decision.allowed and decision.codes == ["XCH-E601"]


@pytest.mark.unit
@pytest.mark.parametrize("flag", ["compel", "mandatory", "override", "compulsory"])
def test_no_node_can_compel_the_other(flag):
    """A compel-style field is refused for symmetric sovereignty."""
    assert "XCH-E701" in _codes(_envelope(**{flag: True}))


@pytest.mark.unit
def test_only_the_target_node_can_accept_or_decline():
    """The target node may decline; the source cannot answer for it; one response per exchange."""
    adapter = _adapter()
    adapter.evaluate(_envelope())
    with pytest.raises(ExchangeStateError):
        adapter.respond("xch-0001", QGIA_NODE, accept=True, reason="self-approval")
    answer = adapter.respond("xch-0001", ORION_NODE, accept=False, reason="Not needed this cycle")
    assert answer["outcome"] == "declined"
    with pytest.raises(ExchangeStateError):
        adapter.respond("xch-0001", ORION_NODE, accept=True, reason="changed mind")
    assert [r["outcome"] for r in adapter.audit.records("xch-0001")] == ["allowed", "declined"]


@pytest.mark.unit
def test_unhashable_exchange_type_is_refused_and_recorded():
    """A list or object exchange_type is refused, not raised, and still recorded."""
    adapter = _adapter()
    decision = adapter.evaluate(_envelope(exchange_type=[]))
    assert not decision.allowed and "XCH-E401" in decision.codes
    assert len(adapter.audit.records("xch-0001")) == 1


@pytest.mark.unit
def test_one_response_per_exchange_across_adapters(tmp_path):
    """The response is unique in the database, so a second adapter on the same log cannot answer again."""
    path = str(tmp_path / "audit.db")
    first, second = _adapter(ExchangeAuditLog(path)), _adapter(ExchangeAuditLog(path))
    first.evaluate(_envelope())
    first.respond("xch-0001", ORION_NODE, accept=True, reason="Useful for crew review")
    with pytest.raises(ExchangeStateError):
        second.respond("xch-0001", ORION_NODE, accept=False, reason="Second answer")
    assert [r["outcome"] for r in second.audit.records("xch-0001")] == ["allowed", "accepted"]


@pytest.mark.unit
def test_reused_exchange_id_is_refused():
    """A second allowed-looking envelope with the same id is refused, so the first keeps its response."""
    adapter = _adapter()
    first = _envelope(exchange_type="personnel_profile_query", source_node=ORION_NODE, target_node=QGIA_NODE)
    second = _envelope(exchange_type="personnel_profile_query")
    assert adapter.evaluate(first).allowed
    reused = adapter.evaluate(second)
    assert not reused.allowed and reused.codes == ["XCH-S005"]
    assert adapter.respond("xch-0001", QGIA_NODE, accept=True, reason="Consent on file")["outcome"] == "accepted"
    assert [r["outcome"] for r in adapter.audit.records("xch-0001")] == ["allowed", "refused", "accepted"]


@pytest.mark.unit
def test_refused_exchange_cannot_be_accepted():
    """A response needs an allowed evaluation."""
    adapter = _adapter()
    adapter.evaluate(_envelope(purpose=""))
    with pytest.raises(ExchangeStateError):
        adapter.respond("xch-0001", ORION_NODE, accept=True, reason="ok")


@pytest.mark.unit
def test_qgia_cannot_task_l2_directly():
    """QGIA output cannot target a non-L1 node or carry L2 tasking."""
    assert "XCH-E801" in _codes(_envelope(target_node="L2_GUMAS"))
    assert "XCH-E802" in _codes(_envelope(layer="L2"))
    nested = _envelope(payload={"forecast_id": "f-1", "next": [{"gumas_tasking": {"scenario": "x"}}]})
    assert "XCH-E802" in _codes(nested)
    assert "XCH-E702" in _codes(_envelope(target_node=QGIA_NODE))


@pytest.mark.unit
def test_non_object_envelope_and_payload_are_refused():
    """Garbage input is refused and still recorded."""
    adapter = _adapter()
    decision = adapter.evaluate(["not", "an", "envelope"])
    assert not decision.allowed and "XCH-S001" in decision.codes
    assert "XCH-S004" in _codes(_envelope(payload="text"))
    assert "XCH-S002" in _codes(_envelope(exchange_id="bad id with spaces"))
    assert "XCH-S003" in _codes(_envelope(protocol="v0"))
    assert len(adapter.audit.records()) == 1


@pytest.mark.unit
def test_schema_matches_the_adapter():
    """The published schema accepts a valid envelope and rejects compel flags and missing consent."""
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    jsonschema.validate(_envelope(), schema)
    for bad in ({**_envelope(), "compel": True}, {k: v for k, v in _envelope().items() if k != "consent_ref"}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, schema)


@pytest.mark.unit
def test_audit_log_persists_to_disk(tmp_path):
    """A file-backed audit log keeps records across adapters."""
    path = str(tmp_path / "audit.db")
    _adapter(ExchangeAuditLog(path)).evaluate(_envelope())
    assert len(ExchangeAuditLog(path).records("xch-0001")) == 1


@pytest.mark.unit
def test_cli_exit_codes(tmp_path, capsys, monkeypatch):
    """The CLI prints the decision and exits 1 on refusal."""
    monkeypatch.setattr("src.constellation.qgia_exchange._utc_now", lambda: NOW)
    good = tmp_path / "good.json"
    good.write_text(json.dumps(_envelope()), encoding="utf-8")
    assert main([str(good)]) == 0
    assert json.loads(capsys.readouterr().out)["allowed"] is True
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(copy.deepcopy(_envelope(consent_ref=""))), encoding="utf-8")
    assert main([str(bad)]) == 1
