"""Tests for the canonical entity contract and read-only reconciliation (issue #1370, phase 1)."""

import hashlib
import json
from pathlib import Path

import jsonschema
import pytest

from src.collab.continuity.entities import (
    EntityLayer,
    EntityNature,
    EntityRecord,
    EntityRecordError,
    EvidenceRef,
    SourceRef,
    VerificationStatus,
    layer_from_signals,
)
from src.collab.continuity.entity_cli import main as cli_main
from src.collab.continuity.entity_reconcile import build_report, reconcile_repository
from src.collab.continuity.entity_sources import (
    SourceLoadError,
    contained_path,
    load_character_identity,
    load_legacy_staff,
    load_nexus_anchors,
    load_staff_registry,
    load_terminal_registry,
)
from src.collab.continuity.ids import IdentifierError, new_object_id

REPO = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((REPO / "schemas/continuity/continuity_entity_record.v0.1.schema.json").read_text())
DIGEST = "0" * 64


def _staff():
    """Return a staff registry with a duplicate ID, a nameless slot and mixed layer signals."""
    return {
        "human_staff": [
            {
                "id": "CMD_001",
                "name": "Alex Thorne",
                "division": "Command",
                "identity_confidence": "HIGH",
                "source": "simulation/P1.json",
            },
            {"id": "CMD_001", "name": "Maya Shepard", "identity_confidence": "HIGH", "source": "simulation/P1.json"},
            {"id": None, "name": "Varya Lin", "identity_confidence": "LEGACY_SEED", "source": "notes.md"},
            {"id": "SIM_002", "name": "Tobias Qin", "source": "simulation/P3.json"},
        ],
        "ai_core": [
            {"id": "AI_AURORA", "name": "Aurora (AU)", "source": "simulation/P1.json"},
            {"id": "L2_PROBE", "name": "Probe", "entity_type": "L2_SIM_AGENT", "source": "p6.json"},
            {"id": "L2_WARDEN", "name": "Warden", "entity_type": "L1_CONTINUITY_SYSTEM_ENTITY", "source": "p6.json"},
        ],
        "l2_relay_agents": [{"id": "L2_OPPY", "name": "OPPY", "entity_type": "L2_RELAY", "source": "p6.json"}],
        "halo_system_entities": [
            {"id": "L2_HALO", "name": "HALO", "entity_type": "L1_CONTINUITY_SYSTEM_ENTITY", "source": "p6.json"},
        ],
        "l3_framework_systems": [{"id": "L3_AXIOMERA", "name": "Axiomera", "entity_type": "L3_FRAMEWORK"}],
        "unresolved_entries": [{"registry_slot": "UNRESOLVED_HUMAN_001", "entity_type": "HUMAN", "reason": "gap"}],
    }


def _identity():
    """Return an identity overlay that joins Tobias by key and quarantines one name."""
    return {
        "entities": [
            {
                "entity_key": "ORION.ENTITY.0039",
                "entity_type": "human",
                "preferred_name": "Tobias Qin",
                "name_aliases": ["Tobias Qin"],
                "identity_confidence": "HIGH",
                "identity_authority": {"repository": "AUo959/CanonRec", "path": "canon/L1/0039.md"},
                "identifiers": [
                    {"identifier": "ENG_010", "status": "historical", "sources": [{"path": "a.md"}]},
                    {"identifier": "SIM_002", "status": "current", "sources": [{"path": "b.json"}]},
                ],
            }
        ],
        "quarantined_references": [
            {"reference": "Prof. Karl Sorensen", "reason": "no record", "possible_referent": "ORION.ENTITY.0010"}
        ],
    }


def profile(**kw):
    """Return one terminal profile with defaults."""
    base = {"aliases": [], "source_pointers": ["scan.md"], "owner_class": "human_l1", "station_context": {}}
    base.update(kw)
    return base


def _crew_terminals():
    """Return crew terminals with a layer disagreement and a shared handle."""
    return [
        profile(
            owner_display_name="Tobias Qin",
            canon_entity_id="ORION.ENTITY.0039",
            canon_layer="L2",
            l1_station_layer="L2",
            terminal_id="t_tobias",
            aliases=["l1.shared.term"],
        ),
        profile(
            owner_display_name="Alex Thorne",
            canon_entity_id="ORION.ENTITY.0001",
            canon_layer="L1",
            l1_station_layer="L1",
            terminal_id="t_alex",
            aliases=["l1.shared.term"],
        ),
        profile(
            owner_display_name="Tobias Qin",
            canon_entity_id="ORION.ENTITY.0039",
            canon_layer="L1",
            l1_station_layer="L1",
            terminal_id="t_tobias_alt",
        ),
    ]


def _terminals():
    """Return terminals with a layer disagreement, a shared handle and an unresolved slot."""
    return {
        "profiles": _crew_terminals()
        + [
            profile(
                owner_display_name="Axiomera",
                canon_entity_id="ORION.ENTITY.0049",
                canon_layer="L2",
                owner_class="l3_framework",
                terminal_id="t_axiomera",
            ),
            profile(
                owner_display_name="OPPY",
                canon_entity_id="ORION.ENTITY.0045",
                canon_layer="L2",
                owner_class="l2_relay",
                terminal_id="t_oppy",
            ),
            profile(
                owner_display_name="Aurora",
                canon_entity_id="ORION.ENTITY.0048",
                canon_layer="ALL",
                l1_station_layer="L1",
                owner_class="ai_core",
                terminal_id="t_aurora",
            ),
            profile(
                owner_display_name="Unresolved slot",
                canon_entity_id=None,
                owner_class="unresolved",
                terminal_id="t_slot",
            ),
        ]
    }


def _legacy():
    """Return a legacy registry with one software agent and one proposed human operator."""
    return {
        "crew_registry": {
            "agents": {"copilot": {"id": "copilot", "name": "GitHub Copilot", "type": "AI_AGENT", "status": "ACTIVE"}},
            "human_staff": {
                "dev": {"id": "dev_001", "name": "Dev Lead", "type": "HUMAN_OPERATOR", "status": "PENDING_ONBOARD"}
            },
        }
    }


@pytest.fixture
def fixture_repo(tmp_path):
    """Write the five registry surfaces into a temporary checkout."""
    root = tmp_path / "repo"
    files = {
        "ORION_STATION_CANONICAL_STAFF_REGISTRY.json": _staff(),
        "config/l1_character_identity_registry.json": _identity(),
        "config/mesh/terminals/l1_terminal_registry.v1.json": _terminals(),
        "staff_registry.json": _legacy(),
        ".nexus/anchors/registry.json": {"seed": "EOS", "anchors": [{"id": "NEXUS-1"}]},
    }
    for rel, data in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
    return root


def _codes(report):
    """Return finding codes mapped to their subjects."""
    out = {}
    for finding in report["findings"]:
        out.setdefault(finding["code"], set()).add(finding["subject"])
    return out


def _snapshot(root):
    """Return the SHA-256 of every file under root."""
    return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(root).rglob("*")) if p.is_file()}


@pytest.mark.unit
def test_record_dimensions_are_independent_and_unverified_by_default():
    """A record defaults to unverified, unknown layer and no canon status, whatever its name says."""
    record = EntityRecord(source=SourceRef("s", "p", "/0", DIGEST), display_name="Verified Canon L1 Person")
    assert record.verification_status is VerificationStatus.UNVERIFIED
    assert record.layer is EntityLayer.UNKNOWN
    assert record.canon_status is None
    assert record.lifecycle_status is None
    jsonschema.validate(record.to_dict(), SCHEMA)


@pytest.mark.unit
def test_verified_needs_evidence_and_entity_id_must_be_uuid7():
    """Verification cannot be asserted bare, and entity_id reuses the #1368 identity format."""
    src = SourceRef("s", "p", "/0", DIGEST)
    with pytest.raises(EntityRecordError):
        EntityRecord(source=src, display_name="x", verification_status=VerificationStatus.VERIFIED)
    with pytest.raises(IdentifierError):
        EntityRecord(source=src, display_name="x", entity_id="CMD_001")
    ok = EntityRecord(
        source=src,
        display_name="x",
        entity_id=new_object_id(),
        verification_status=VerificationStatus.VERIFIED,
        evidence=(EvidenceRef(path="e.md"),),
    )
    jsonschema.validate(ok.to_dict(), SCHEMA)


@pytest.mark.unit
def test_schema_rejects_verified_without_evidence():
    """The JSON schema mirrors the evidence rule for verified records."""
    record = EntityRecord(source=SourceRef("s", "p", "/0", DIGEST), display_name="x").to_dict()
    record["verification_status"] = "verified"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(record, SCHEMA)


@pytest.mark.unit
@pytest.mark.parametrize(
    "signals,expected",
    [(["L1"], "L1"), (["L2", "L2"], "L2"), (["L1", "L2"], "unknown"), ([], "unknown"), (["L4"], "unknown")],
)
def test_layer_only_from_agreeing_signals(signals, expected):
    """A layer is set only when every stated signal agrees."""
    assert layer_from_signals(signals).value == expected


@pytest.mark.unit
def test_adapters_keep_layers_and_natures_distinct(fixture_repo):
    """L1, L2 and L3 records and human, software and unknown natures stay distinguishable."""
    staff = {r.display_name: r for r in load_staff_registry(str(fixture_repo)).records}
    assert staff["Probe"].layer is EntityLayer.L2
    assert staff["OPPY"].layer is EntityLayer.L1
    assert staff["Axiomera"].layer is EntityLayer.L3
    assert staff["Axiomera"].entity_nature is EntityNature.SOFTWARE
    assert staff["Alex Thorne"].layer is EntityLayer.UNKNOWN
    assert staff["Alex Thorne"].entity_nature is EntityNature.HUMAN
    assert staff["Aurora (AU)"].entity_nature is EntityNature.SOFTWARE
    assert staff["HALO"].layer is EntityLayer.L1
    assert any(e.path == "CanonRec:canon/AURORA.md" for e in staff["HALO"].evidence)
    assert staff["Warden"].layer is EntityLayer.UNKNOWN
    legacy = {r.display_name: r for r in load_legacy_staff(str(fixture_repo)).records}
    assert legacy["GitHub Copilot"].entity_nature is EntityNature.SOFTWARE
    assert legacy["Dev Lead"].lifecycle_status.value == "proposed"


@pytest.mark.unit
def test_aurora_spans_all_layers(fixture_repo):
    """A source that says ALL (canon/AURORA.md) yields all_layers, not L1 or L2."""
    terminals = {r.display_name: r for r in load_terminal_registry(str(fixture_repo)).records}
    assert terminals["Aurora"].layer is EntityLayer.ALL_LAYERS


@pytest.mark.unit
def test_confidence_is_not_verification(fixture_repo):
    """HIGH source confidence leaves every record unverified."""
    records = load_character_identity(str(fixture_repo)).records + load_staff_registry(str(fixture_repo)).records
    assert {r.verification_status for r in records} == {VerificationStatus.UNVERIFIED}
    assert "HIGH" in {r.source_confidence for r in records}


@pytest.mark.unit
def test_report_finds_every_conflict_class(fixture_repo):
    """Duplicates, alias conflicts, orphans, gaps, layer conflicts and quarantines are all reported."""
    codes = _codes(reconcile_repository(str(fixture_repo)))
    assert "CMD_001" in codes["duplicate_id"]
    assert "l1-shared-term" in codes["conflicting_alias"]
    assert {"t_slot", "NEXUS-1"} <= codes["orphaned_anchor"]
    assert "Varya Lin" in codes["missing_identifier"]
    assert "Axiomera" in codes["missing_provenance"]
    assert "Warden" in codes["layer_signals_conflict"]
    assert not {"HALO", "OPPY"} & codes["layer_signals_conflict"]
    assert {"ORION.ENTITY.0039", "axiomera"} <= codes["layer_disagreement"]
    assert "Prof. Karl Sorensen" in codes["quarantined_reference"]
    assert codes["unresolved_slot"]


@pytest.mark.unit
def test_names_never_join_records(fixture_repo):
    """Alex Thorne in two surfaces stays two clusters, linked only as a candidate for review."""
    report = reconcile_repository(str(fixture_repo))
    links = {link["alias"]: link for link in report["candidate_links"]}
    assert links["alex-thorne"]["basis"] == "display_name_only"
    actions = {m["label"]: m["proposed_action"] for m in report["migration_mapping"]}
    assert actions["ORION.ENTITY.0039"] == "hold_for_reconciliation"
    assert actions["Varya Lin"] == "resolve_canonical_ref"


@pytest.mark.unit
def test_identifier_history_joins_by_strong_key(fixture_repo):
    """SIM_002 joins the staff record to the identity overlay, which joins the terminal by CanonRec key."""
    report = reconcile_repository(str(fixture_repo))
    cluster = next(m for m in report["migration_mapping"] if m["label"] == "ORION.ENTITY.0039")
    surfaces = {ref["surface"] for ref in cluster["source_refs"]}
    assert surfaces == {"l1_character_identity", "l1_terminal_registry", "orion_staff_registry"}


@pytest.mark.unit
def test_mapping_preserves_every_source_reference(fixture_repo):
    """Every loaded record appears exactly once in the migration mapping, with its digest."""
    report = reconcile_repository(str(fixture_repo))
    mapped = [ref["surface"] + ":" + ref["pointer"] for m in report["migration_mapping"] for ref in m["source_refs"]]
    assert sorted(mapped) == sorted(r["record_key"] for r in report["records"])
    assert all(len(ref["record_digest"]) == 64 for m in report["migration_mapping"] for ref in m["source_refs"])
    assert all(m["entity_id"] is None for m in report["migration_mapping"])


@pytest.mark.unit
def test_reconciliation_mutates_nothing(fixture_repo, tmp_path):
    """Running the tool and CLI leaves every source byte unchanged."""
    before = _snapshot(fixture_repo)
    out = tmp_path / "report.json"
    assert cli_main(["--root", str(fixture_repo), "--out", str(out)]) == 0
    assert _snapshot(fixture_repo) == before
    assert json.loads(out.read_text())["sources_unchanged"] is True


@pytest.mark.unit
def test_cli_reports_unreadable_source(tmp_path, capsys):
    """A missing surface exits 2 without a traceback."""
    assert cli_main(["--root", str(tmp_path)]) == 2
    assert "cannot load sources" in capsys.readouterr().err


@pytest.mark.unit
def test_contained_path_refuses_escape(tmp_path):
    """Source paths stay inside the checkout."""
    with pytest.raises(SourceLoadError):
        contained_path(str(tmp_path), "../outside.json")


@pytest.mark.unit
def test_build_report_is_pure(fixture_repo):
    """The same loads give the same report."""
    loads = [f(str(fixture_repo)) for f in (load_staff_registry, load_terminal_registry, load_nexus_anchors)]
    first = build_report(loads)
    second = build_report(loads)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert first["counts"]["records"] == sum(len(load.records) for load in loads)


@pytest.mark.unit
def test_live_repository_records_match_schema():
    """Every record built from this checkout validates, and no source file changes."""
    report = reconcile_repository(str(REPO))
    assert report["sources_unchanged"] is True
    assert report["counts"]["records"] > 50
    for record in report["records"]:
        jsonschema.validate(record, SCHEMA)
    assert "duplicate_id" not in report["counts"]["findings"]


@pytest.mark.unit
def test_staff_relay_group_loads_under_current_and_legacy_keys(tmp_path):
    """The relay group key is l1_relay_agents; a registry still using l2_relay_agents loads the same agents."""
    relay = {"id": "L2_OPPY", "name": "OPPY", "entity_type": "L1_RELAY", "source": "p6.json"}
    pointers = {}
    for key in ("l1_relay_agents", "l2_relay_agents"):
        root = tmp_path / key
        root.mkdir()
        (root / "ORION_STATION_CANONICAL_STAFF_REGISTRY.json").write_text(json.dumps({key: [relay]}), encoding="utf-8")
        records = load_staff_registry(str(root)).records
        assert [r.display_name for r in records] == ["OPPY"]
        pointers[key] = records[0].source.pointer
    assert pointers == {"l1_relay_agents": "/l1_relay_agents/0", "l2_relay_agents": "/l2_relay_agents/0"}


@pytest.mark.unit
def test_live_staff_registry_has_no_unresolved_human_slot():
    """Issue #1454: the 36th human slot was a Phase-1 off-by-one, so the registry carries no such slot."""
    loaded = load_staff_registry(str(REPO))
    assert not [r for r in loaded.records if "unresolved_slot" in r.notes]
