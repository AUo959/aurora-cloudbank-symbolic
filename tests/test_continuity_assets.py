"""Tests for the ledger-backed Continuity Asset Registry (issue #1368, phase 2)."""

import tempfile
from datetime import datetime, timedelta, timezone

import pytest

from modules.insight_ledger.ledger_core import InsightLedger
from src.collab.continuity.assets import (
    LEDGER_SOURCE,
    AssetChange,
    AssetEvent,
    AssetRegistryError,
    AssetSpec,
    AssetType,
    ConcurrencyError,
    ContinuityAssetRegistry,
    Disposition,
    Evidence,
    EvidenceGateError,
    EvidenceKind,
)
from src.collab.continuity.classification import StateClassification
from src.collab.continuity.ids import IdentifierError

NS = "aurora-project"
NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def ledger_dir(monkeypatch):
    """Point the ledger root at a temporary directory."""
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("AURORA_LEDGER_PATH", tmpdir)
        yield tmpdir


@pytest.fixture
def registry(ledger_dir):
    """Return a registry over a fresh ledger."""
    return ContinuityAssetRegistry(InsightLedger(storage_path=ledger_dir, auto_checkpoint=0))


def _impl_evidence(**overrides):
    """Return complete implementation evidence, with optional field overrides."""
    fields = {
        "kind": EvidenceKind.IMPLEMENTATION,
        "summary": "Merged fix",
        "repository": "AUo959/aurora-cloudbank-symbolic",
        "revision": "3dfa74f0",
        "tests": ("tests/test_vsa.py",),
        "environment": "ci",
        "timestamp": NOW,
    }
    fields.update(overrides)
    return Evidence(**fields)


def _move(registry, asset, event, **kwargs):
    """Apply one event at the asset's current revision."""
    change = AssetChange(event, asset.revision, **kwargs)
    return registry.record_event(NS, asset.asset_id, change, "olivia.nguyen")


@pytest.mark.unit
def test_new_asset_starts_unresolved(registry):
    """Create an asset in the unresolved state at revision 1."""
    asset = registry.create_asset(NS, AssetSpec(AssetType.DESIGN, "Identity registry", owner="olivia.nguyen"), "travis")
    assert asset.disposition is Disposition.UNRESOLVED
    assert asset.revision == 1


@pytest.mark.unit
def test_implemented_requires_structured_evidence(registry):
    """Refuse implemented on no evidence, a statement, or incomplete implementation evidence."""
    asset = registry.create_asset(NS, AssetSpec(AssetType.CODE, "VSA bind"), "travis")
    with pytest.raises(EvidenceGateError):
        _move(registry, asset, AssetEvent.IMPLEMENTED)
    statement = Evidence(EvidenceKind.STATEMENT, "The thread said it is done")
    with pytest.raises(EvidenceGateError):
        _move(registry, asset, AssetEvent.IMPLEMENTED, evidence=[statement])
    no_tests = [_impl_evidence(tests=())]
    with pytest.raises(EvidenceGateError):
        _move(registry, asset, AssetEvent.IMPLEMENTED, evidence=no_tests)
    done = _move(registry, asset, AssetEvent.IMPLEMENTED, evidence=[_impl_evidence()])
    assert done.disposition is Disposition.IMPLEMENTED


@pytest.mark.unit
def test_validated_requires_acceptance_evidence(registry):
    """Refuse validated until acceptance evidence with a revision and time is attached."""
    asset = registry.create_asset(NS, AssetSpec(AssetType.CODE, "Sandbox fix"), "travis")
    asset = _move(registry, asset, AssetEvent.IMPLEMENTED, evidence=[_impl_evidence()])
    impl_only = [_impl_evidence()]
    with pytest.raises(EvidenceGateError):
        _move(registry, asset, AssetEvent.VALIDATED, evidence=impl_only)
    accept = Evidence(EvidenceKind.ACCEPTANCE, "Owner accepted", revision="acd1857b", timestamp=NOW)
    assert _move(registry, asset, AssetEvent.VALIDATED, evidence=[accept]).disposition is Disposition.VALIDATED


@pytest.mark.unit
def test_naive_evidence_timestamp_is_rejected(registry):
    """Refuse evidence whose timestamp has no timezone."""
    asset = registry.create_asset(NS, AssetSpec(AssetType.CODE, "x"), "travis")
    naive = [_impl_evidence(timestamp=datetime(2026, 12, 13))]
    with pytest.raises(IdentifierError):
        _move(registry, asset, AssetEvent.IMPLEMENTED, evidence=naive)


@pytest.mark.unit
def test_disallowed_transition_is_rejected(registry):
    """Refuse moving a validated asset back to proposed."""
    asset = registry.create_asset(NS, AssetSpec(AssetType.CODE, "x"), "travis")
    asset = _move(registry, asset, AssetEvent.IMPLEMENTED, evidence=[_impl_evidence()])
    accept = Evidence(EvidenceKind.ACCEPTANCE, "ok", revision="r1", timestamp=NOW)
    asset = _move(registry, asset, AssetEvent.VALIDATED, evidence=[accept])
    with pytest.raises(AssetRegistryError):
        _move(registry, asset, AssetEvent.PROPOSED)


@pytest.mark.unit
def test_archived_asset_can_be_revived(registry):
    """Allow a lost or archived asset to be proposed again."""
    asset = registry.create_asset(NS, AssetSpec(AssetType.REQUIREMENT, "Lost spec"), "travis")
    asset = _move(registry, asset, AssetEvent.ARCHIVED)
    assert _move(registry, asset, AssetEvent.PROPOSED).disposition is Disposition.PROPOSED


@pytest.mark.unit
def test_stale_revision_is_rejected(registry):
    """Apply optimistic concurrency: a writer on an old revision loses."""
    asset = registry.create_asset(NS, AssetSpec(AssetType.RISK, "r"), "travis")
    _move(registry, asset, AssetEvent.PROPOSED)
    with pytest.raises(ConcurrencyError):
        registry.record_event(NS, asset.asset_id, AssetChange(AssetEvent.DEFERRED, asset.revision), "codex")


@pytest.mark.unit
def test_supersession_needs_replacement_and_rejects_cycles(registry):
    """Require superseded_by in the same namespace, and refuse self-reference and cycles."""
    a = registry.create_asset(NS, AssetSpec(AssetType.DESIGN, "A"), "travis")
    b = registry.create_asset(NS, AssetSpec(AssetType.DESIGN, "B"), "travis")
    foreign = registry.create_asset("other-tenant", AssetSpec(AssetType.DESIGN, "F"), "travis")
    with pytest.raises(AssetRegistryError):
        _move(registry, a, AssetEvent.SUPERSEDED)
    with pytest.raises(AssetRegistryError):
        _move(registry, a, AssetEvent.SUPERSEDED, superseded_by=a.asset_id)
    with pytest.raises(AssetRegistryError):
        _move(registry, a, AssetEvent.SUPERSEDED, superseded_by=foreign.asset_id)
    a = _move(registry, a, AssetEvent.SUPERSEDED, superseded_by=b.asset_id)
    assert a.superseded_by == b.asset_id
    with pytest.raises(AssetRegistryError):
        _move(registry, b, AssetEvent.SUPERSEDED, superseded_by=a.asset_id)


@pytest.mark.unit
def test_history_is_in_ledger_and_projection_rebuilds(registry, ledger_dir):
    """Rebuild the same projection from the ledger alone, with an intact hash chain."""
    asset = registry.create_asset(
        NS,
        AssetSpec(
            AssetType.DECISION,
            "Hosting decision",
            classification=StateClassification.from_dict({"canon_status": "proposed_design", "layer": "L3"}),
        ),
        "travis",
    )
    asset = _move(registry, asset, AssetEvent.REVIEW_STARTED)
    asset = _move(registry, asset, AssetEvent.DEFERRED, review_date=NOW + timedelta(days=14))
    fresh = ContinuityAssetRegistry(InsightLedger(storage_path=ledger_dir, auto_checkpoint=0))
    rebuilt = fresh.get(NS, asset.asset_id)
    assert rebuilt == asset
    assert rebuilt.classification.to_dict() == {"canon_status": "proposed_design", "layer": "L3"}
    ledger = InsightLedger(storage_path=ledger_dir)
    assert ledger.verify_integrity()["chain_intact"]
    events = [e for e in ledger.query_history() if e.source == LEDGER_SOURCE]
    assert [e.context["event"] for e in events] == ["asset.created", "asset.review_started", "asset.deferred"]


@pytest.mark.unit
def test_cross_namespace_access_is_refused(registry):
    """Report another namespace's asset as not found."""
    asset = registry.create_asset("tenant-a", AssetSpec(AssetType.FILE, "f"), "travis")
    with pytest.raises(AssetRegistryError):
        registry.get("tenant-b", asset.asset_id)
    assert registry.list_assets("tenant-b") == []


@pytest.mark.unit
def test_open_counts_and_warnings(registry):
    """Count open dispositions per object and flag unowned, undated and overdue assets."""
    obj = "0193c0de-0000-7000-8000-000000000001"
    unowned = registry.create_asset(NS, AssetSpec(AssetType.QUESTION, "q", object_id=obj), "travis")
    deferred = registry.create_asset(NS, AssetSpec(AssetType.QUESTION, "d", object_id=obj, owner="olivia"), "travis")
    _move(registry, deferred, AssetEvent.DEFERRED)
    overdue = registry.create_asset(NS, AssetSpec(AssetType.RISK, "o", owner="olivia"), "travis")
    _move(registry, overdue, AssetEvent.DEFERRED, review_date=NOW - timedelta(days=1))
    counts = registry.open_counts(NS, obj)
    assert counts["unresolved"] == 1
    assert counts["deferred"] == 1
    codes = {(w.asset_id, w.code) for w in registry.warnings(NS, now=NOW)}
    assert (unowned.asset_id, "unowned") in codes
    assert (deferred.asset_id, "deferred_without_review") in codes
    assert (overdue.asset_id, "review_overdue") in codes
    later = {w.code for w in registry.warnings(NS, now=datetime.now(timezone.utc) + timedelta(days=91))}
    assert "stale_unresolved" in later
