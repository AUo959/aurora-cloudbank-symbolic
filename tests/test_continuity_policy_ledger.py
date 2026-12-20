"""Tests for the Insight Ledger mirror of continuity policy records (issue #1380, phase 4)."""

import tempfile
from datetime import timedelta

import pytest

from modules.insight_ledger.ledger_core import InsightLedger
from modules.insight_ledger.schemas import InsightRecord, InsightType
from src.collab.continuity import assets as assets_module
from src.collab.continuity.assets import AssetSpec, AssetType, ContinuityAssetRegistry
from src.collab.continuity.ids import new_object_id, utc_now
from src.collab.continuity.policy_decision import (
    AuthorityMode,
    AuthorizationGrant,
    ConsentRecord,
    ContentClass,
    Operation,
)
from src.collab.continuity.policy_ledger import LEDGER_SOURCE, ledger_sink, policy_events
from src.collab.continuity.policy_store import (
    DECISION_RECORDED_EVENT,
    RECORD_ADDED_EVENT,
    RECORD_REVOKED_EVENT,
    PolicyStore,
    PolicyStoreError,
    RecordKind,
)

TENANT = "tenant-hash"
PURPOSE = "archive the station log for review"
EVIDENCE = "revoked by written request"


@pytest.fixture
def ledger(monkeypatch):
    """Return a ledger in a temporary directory."""
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("AURORA_LEDGER_PATH", tmpdir)
        yield InsightLedger(storage_path=tmpdir, auto_checkpoint=0)


def _consent():
    """Return a consent record with a free-text purpose."""
    now = utc_now()
    return ConsentRecord(
        consent_id=new_object_id(),
        consenting_party="olivia",
        authority_basis="signed form",
        authority_mode=AuthorityMode.REAL,
        purpose=PURPOSE,
        permitted_operations=frozenset({Operation.COPY}),
        covered_classes=frozenset({ContentClass.PERSONAL_DATA}),
        issued_at=now,
        expires_at=now + timedelta(days=1),
        tenant=TENANT,
        resource="cp-1",
        revocation_method="api",
    )


def _grant():
    """Return a grant for olivia to copy cp-1."""
    now = utc_now()
    return AuthorizationGrant(
        grant_id=new_object_id(),
        actor="olivia",
        operations=frozenset({Operation.COPY}),
        resource="cp-1",
        tenant=TENANT,
        valid_from=now,
        valid_until=now + timedelta(days=1),
    )


def _denied_body():
    """Return a decision receipt body that was denied for two reasons."""
    return {
        "operation": "copy",
        "checkpoint_id": "cp-1",
        "revision": "rev-1",
        "purpose": PURPOSE,
        "allowed": False,
        "problems": [{"code": "POL-D012"}, {"code": "POL-D020"}, {"code": "POL-D012"}],
    }


@pytest.mark.unit
def test_each_append_writes_one_ledger_event_in_order(ledger):
    """Records, revocations and decisions each appear once, in the order they were stored."""
    store = PolicyStore(audit=ledger_sink(ledger))
    consent_id = store.add(RecordKind.CONSENT, TENANT, "olivia", _consent())
    grant_id = store.add(RecordKind.GRANT, TENANT, "travis", _grant())
    store.revoke(RecordKind.GRANT, TENANT, grant_id, "travis", EVIDENCE)
    decision_id = store.record_decision(TENANT, "olivia", _denied_body())

    events = policy_events(ledger)
    names = [e["event"] for e in events]
    assert names == [RECORD_ADDED_EVENT, RECORD_ADDED_EVENT, RECORD_REVOKED_EVENT, DECISION_RECORDED_EVENT]
    assert [e.get("record_id") for e in events[:3]] == [consent_id, grant_id, grant_id]
    assert events[3]["decision_id"] == decision_id
    assert events[3]["allowed"] is False
    assert events[3]["problem_codes"] == ["POL-D012", "POL-D020"]
    assert {e["tenant"] for e in events} == {TENANT}


@pytest.mark.unit
def test_free_text_stays_out_of_the_ledger(ledger):
    """Purpose and revocation evidence are kept in the store but not copied into ledger entries."""
    store = PolicyStore(audit=ledger_sink(ledger))
    grant_id = store.add(RecordKind.GRANT, TENANT, "travis", _grant())
    store.add(RecordKind.CONSENT, TENANT, "olivia", _consent())
    store.revoke(RecordKind.GRANT, TENANT, grant_id, "travis", EVIDENCE)
    store.record_decision(TENANT, "olivia", _denied_body())

    raw = repr([(e.content, e.context) for e in ledger.query_history()])
    assert PURPOSE not in raw
    assert EVIDENCE not in raw


@pytest.mark.unit
def test_a_failed_ledger_write_keeps_the_record_and_retries_the_event(ledger):
    """A ledger failure never undoes a stored record; the event stays pending and is published on retry, in order."""
    sink = ledger_sink(ledger)
    state = {"fail": True}

    def flaky(event):
        if state["fail"]:
            raise OSError("ledger unavailable")
        sink(event)

    store = PolicyStore(audit=flaky)
    consent = _consent()
    assert store.add(RecordKind.CONSENT, TENANT, "olivia", consent) == consent.consent_id
    store.record_decision(TENANT, "olivia", _denied_body())
    assert store.get(RecordKind.CONSENT, TENANT, consent.consent_id) is not None
    assert policy_events(ledger) == []
    assert store.publish_pending() == 2

    state["fail"] = False
    assert store.publish_pending() == 0
    assert [e["event"] for e in policy_events(ledger)] == [RECORD_ADDED_EVENT, DECISION_RECORDED_EVENT]


@pytest.mark.unit
def test_a_sink_that_writes_then_fails_is_read_back_once(ledger):
    """An event the ledger stored before failing is retried, and readers see it once by event_id."""
    sink = ledger_sink(ledger)
    state = {"fail": True}

    def writes_then_fails(event):
        sink(event)
        if state["fail"]:
            raise OSError("index write failed")

    store = PolicyStore(audit=writes_then_fails)
    store.record_decision(TENANT, "olivia", _denied_body())
    state["fail"] = False
    assert store.publish_pending() == 0
    assert len([e for e in ledger.query_history() if e.source == LEDGER_SOURCE]) == 2
    assert len(policy_events(ledger)) == 1


@pytest.mark.unit
def test_a_failed_insert_publishes_nothing(ledger):
    """A rejected record (duplicate ID) leaves no audit event."""
    store = PolicyStore(audit=ledger_sink(ledger))
    consent = _consent()
    store.add(RecordKind.CONSENT, TENANT, "olivia", consent)
    with pytest.raises(PolicyStoreError):
        store.add(RecordKind.CONSENT, TENANT, "olivia", consent)
    assert len(policy_events(ledger)) == 1


@pytest.mark.unit
def test_ledger_chain_verifies_after_policy_writes(ledger):
    """Policy events keep the ledger's hash chain intact."""
    store = PolicyStore(audit=ledger_sink(ledger))
    store.add(RecordKind.CONSENT, TENANT, "olivia", _consent())
    store.record_decision(TENANT, "olivia", _denied_body())
    report = ledger.verify_integrity()
    assert report["chain_intact"] is True
    assert report["failed_entries"] == []


@pytest.mark.unit
def test_policy_events_skip_other_sources_across_pages(ledger, monkeypatch):
    """Paging reads every policy event once even when other sources are interleaved."""
    monkeypatch.setattr("src.collab.continuity.policy_ledger.LEDGER_PAGE", 2)
    store = PolicyStore(audit=ledger_sink(ledger))
    for index in range(3):
        ledger.record_insight(
            InsightRecord(insight_type=InsightType.AUDIT, content=f"other {index}", source="other_source")
        )
        store.record_decision(TENANT, "olivia", _denied_body())
    events = policy_events(ledger)
    assert len(events) == 3
    assert len({e["decision_id"] for e in events}) == 3
    assert all(e["event"] == DECISION_RECORDED_EVENT for e in events)
    assert LEDGER_SOURCE == "continuity_policy_store"


@pytest.mark.unit
def test_asset_rebuild_counts_each_event_once_across_pages(ledger, monkeypatch):
    """Asset replay pages by ledger line, so interleaved entries neither skip nor repeat asset events."""
    registry = ContinuityAssetRegistry(ledger)
    store = PolicyStore(audit=ledger_sink(ledger))
    created = []
    for index in range(3):
        store.record_decision(TENANT, "olivia", _denied_body())
        created.append(registry.create_asset("aurora-project", AssetSpec(AssetType.CODE, f"a{index}"), "travis"))
    monkeypatch.setattr(assets_module, "LEDGER_PAGE", 2)
    assert registry.rebuild() == 3
    assert all(registry.get("aurora-project", a.asset_id) is not None for a in created)
