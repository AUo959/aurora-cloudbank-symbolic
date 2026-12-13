"""Tests for continuity object identity and the alias registry (issue #1368, phase 1)."""

import json
import threading
from datetime import datetime
from pathlib import Path

import pytest

from src.collab.continuity.classification import (
    CanonStatus,
    ClassificationError,
    ExecutionMode,
    StateClassification,
)
from src.collab.continuity.identity import (
    AliasConflictError,
    AliasGeneration,
    ContinuityIdentityRegistry,
    NotFoundError,
    ObjectKind,
)
from src.collab.continuity.ids import IdentifierError, is_object_id, new_object_id, normalize_alias

CONTRACT = Path(__file__).resolve().parents[1] / (
    "docs/security/contracts/AURORA_L1__CONTRACT__INSTITUTIONAL_ASSURANCE_EVENT__v1.0__2026-07-27.json"
)
NS = "aurora-project"


@pytest.fixture
def registry():
    """Return an in-memory registry."""
    reg = ContinuityIdentityRegistry()
    yield reg
    reg.close()


@pytest.mark.unit
def test_object_ids_are_uuid7_and_unique():
    """Generate time-ordered UUIDv7 strings without collisions."""
    ids = [new_object_id() for _ in range(2000)]
    assert len(set(ids)) == len(ids)
    assert all(is_object_id(i) for i in ids)
    assert not is_object_id("LUMEN-PRESERVATION")


@pytest.mark.unit
def test_object_identity_is_independent_of_title(registry):
    """Give two objects with the same title different identities."""
    a = registry.create_object(NS, ObjectKind.THREAD, "Preservation Review")
    b = registry.create_object(NS, ObjectKind.THREAD, "Preservation Review")
    assert a.object_id != b.object_id
    assert registry.get_object(NS, a.object_id) == a


@pytest.mark.unit
def test_naive_timestamp_is_rejected(registry):
    """Refuse a created_at without timezone information."""
    with pytest.raises(IdentifierError):
        registry.create_object(NS, ObjectKind.SESSION, "naive", created_at=datetime(2026, 12, 13, 12, 0))


@pytest.mark.unit
def test_parent_must_exist_in_same_namespace(registry):
    """Reject a malformed parent and a parent from another namespace."""
    other = registry.create_object("other-tenant", ObjectKind.WORKSPACE, "Other")
    with pytest.raises(IdentifierError):
        registry.create_object(NS, ObjectKind.THREAD, "child", parent_id="not-an-id")
    with pytest.raises(NotFoundError):
        registry.create_object(NS, ObjectKind.THREAD, "child", parent_id=other.object_id)
    root = registry.create_object(NS, ObjectKind.WORKSPACE, "Root")
    child = registry.create_object(NS, ObjectKind.THREAD, "Child", parent_id=root.object_id)
    leaf = registry.create_object(NS, ObjectKind.SESSION, "Leaf", parent_id=child.object_id)
    assert registry.ancestors(NS, leaf.object_id) == [child.object_id, root.object_id]


@pytest.mark.unit
def test_alias_normalization_separates_display_typography(registry):
    """Store a machine-safe alias apart from its display form."""
    obj = registry.create_object(NS, ObjectKind.WORKSTREAM, "LUMENNODE Preservation Review")
    rec = registry.register_alias(NS, obj.object_id, "LUMEN-PRESERVATION", obj.title, AliasGeneration.PURPOSE_DERIVED)
    assert rec.alias == "lumen-preservation"
    assert rec.display_alias == "LUMEN-PRESERVATION"
    assert normalize_alias("  Lumen  Preservation!! ") == "lumen-preservation"


@pytest.mark.unit
def test_alias_cannot_masquerade_as_machine_id(registry):
    """Refuse an alias that parses as a UUIDv7."""
    obj = registry.create_object(NS, ObjectKind.THREAD, "t")
    with pytest.raises(IdentifierError):
        registry.register_alias(NS, obj.object_id, new_object_id(), "t")


@pytest.mark.unit
def test_duplicate_alias_in_namespace_is_rejected(registry):
    """Allow one holder per alias per namespace, and the same alias in another namespace."""
    a = registry.create_object(NS, ObjectKind.THREAD, "A")
    b = registry.create_object(NS, ObjectKind.THREAD, "B")
    registry.register_alias(NS, a.object_id, "shared-name", "A")
    with pytest.raises(AliasConflictError):
        registry.register_alias(NS, b.object_id, "Shared Name", "B")
    c = registry.create_object("other-tenant", ObjectKind.THREAD, "C")
    assert registry.register_alias("other-tenant", c.object_id, "shared-name", "C").alias == "shared-name"


@pytest.mark.unit
def test_concurrent_alias_registration_has_one_winner(registry):
    """Let exactly one of many concurrent claims on an alias succeed."""
    objs = [registry.create_object(NS, ObjectKind.THREAD, f"T{i}") for i in range(16)]
    wins, conflicts = [], []
    barrier = threading.Barrier(len(objs))

    def claim(obj):
        barrier.wait()
        try:
            wins.append(registry.register_alias(NS, obj.object_id, "contested", obj.title))
        except AliasConflictError:
            conflicts.append(obj.object_id)

    threads = [threading.Thread(target=claim, args=(o,)) for o in objs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(wins) == 1
    assert len(conflicts) == len(objs) - 1


@pytest.mark.unit
def test_rename_preserves_history_and_old_alias_resolves(registry):
    """Keep old aliases resolvable, reserved, and listed in history after renames."""
    obj = registry.create_object(NS, ObjectKind.CAPSULE, "Capsule")
    registry.register_alias(NS, obj.object_id, "first-name", "Capsule")
    registry.rename_alias(NS, "first-name", "second-name")
    third = registry.rename_alias(NS, "second-name", "Third Name", title="Capsule v3")
    assert third.previous_aliases == ("first-name", "second-name")
    old = registry.resolve(NS, "first-name")
    assert old.object_id == obj.object_id
    assert old.via_previous_alias
    assert old.current.alias == "third-name"
    assert not registry.resolve(NS, "third-name").via_previous_alias
    assert [r.alias for r in registry.alias_history(NS, obj.object_id)] == ["first-name", "second-name", "third-name"]
    other = registry.create_object(NS, ObjectKind.CAPSULE, "Other")
    with pytest.raises(AliasConflictError):
        registry.register_alias(NS, other.object_id, "first-name", "Other")


@pytest.mark.unit
def test_one_active_alias_per_object(registry):
    """Require a rename, not a second registration, to change an object's alias."""
    obj = registry.create_object(NS, ObjectKind.THREAD, "t")
    registry.register_alias(NS, obj.object_id, "one", "t")
    with pytest.raises(AliasConflictError):
        registry.register_alias(NS, obj.object_id, "two", "t")


@pytest.mark.unit
def test_cross_tenant_resolution_is_refused(registry):
    """Report another namespace's alias and object as not found."""
    obj = registry.create_object("tenant-a", ObjectKind.THREAD, "t")
    registry.register_alias("tenant-a", obj.object_id, "private-alias", "t")
    with pytest.raises(NotFoundError):
        registry.resolve("tenant-b", "private-alias")
    with pytest.raises(NotFoundError):
        registry.get_object("tenant-b", obj.object_id)


@pytest.mark.unit
def test_template_instances_get_collision_safe_aliases(registry):
    """Give every instance of a template its own alias rather than copying the template name."""
    pairs = [registry.instantiate_from_template(NS, "Daily Standup", ObjectKind.SESSION, "Standup") for _ in range(5)]
    aliases = {rec.alias for _, rec in pairs}
    assert len(aliases) == 5
    assert all(a.startswith("daily-standup-") for a in aliases)


@pytest.mark.unit
def test_legacy_capsule_ids_stay_readable(registry):
    """Map an existing capsule_id to one continuity object without rewriting it."""
    first = registry.adopt_capsule(NS, "capsule_1700000000_ab12", "Legacy capsule")
    again = registry.adopt_capsule(NS, "capsule_1700000000_ab12", "Legacy capsule")
    assert first.object_id == again.object_id
    assert registry.object_for_capsule(NS, "capsule_1700000000_ab12").legacy_capsule_id == "capsule_1700000000_ab12"


@pytest.mark.unit
def test_registry_persists_to_file(tmp_path):
    """Reopen a file-backed registry and resolve the same alias."""
    db = str(tmp_path / "continuity.sqlite3")
    reg = ContinuityIdentityRegistry(db)
    obj = reg.create_object(NS, ObjectKind.WORKSPACE, "W")
    reg.register_alias(NS, obj.object_id, "workspace-w", "W")
    reg.close()
    reopened = ContinuityIdentityRegistry(db)
    assert reopened.resolve(NS, "workspace-w").object_id == obj.object_id
    reopened.close()


@pytest.mark.unit
def test_canon_status_matches_control_plane_contract():
    """Reuse the governance canon-status enum exactly, and keep the other dimensions a superset."""
    enums = json.loads(CONTRACT.read_text(encoding="utf-8"))["enums"]
    assert {c.value for c in CanonStatus} == set(enums["canon_status"])
    assert set(enums["execution_mode"]) <= {m.value for m in ExecutionMode}


@pytest.mark.unit
def test_classification_rejects_unknown_values_unless_migrating():
    """Reject silent coercion; preserve unknown historical values only when strict is off."""
    with pytest.raises(ClassificationError):
        StateClassification.from_dict({"canon_status": "canon"})
    with pytest.raises(ClassificationError):
        StateClassification.from_dict({"status": "current_canon"})
    migrated = StateClassification.from_dict({"canon_status": "canon", "layer": "L3"}, strict=False)
    assert migrated.canon_status is None
    assert migrated.legacy_values == {"canon_status": "canon"}
    assert migrated.to_dict() == {"layer": "L3", "legacy_values": {"canon_status": "canon"}}


@pytest.mark.unit
def test_classification_dimensions_are_independent():
    """Leave every dimension unset unless given; none is inferred from another."""
    only_canon = StateClassification.from_dict({"canon_status": "current_canon"})
    assert only_canon.to_dict() == {"canon_status": "current_canon"}
