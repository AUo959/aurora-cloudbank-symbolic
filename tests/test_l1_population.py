"""Typed Orion population counts and unnamed crew (issues #1449, #1452, #1455)."""

from __future__ import annotations

import copy
import hashlib
import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "simulation") not in sys.path:
    sys.path.insert(0, str(ROOT / "simulation"))

import l1_population as population  # noqa: E402
from l1_runtime import OrionL1Runtime  # noqa: E402
from l1_runtime_support import GovernanceError  # noqa: E402
from l1_runtime_types import GovernanceReceipt, PopulationSnapshot  # noqa: E402
from l1_staffing import StaffingDemand  # noqa: E402

pytestmark = pytest.mark.unit

BASELINE = json.loads((ROOT / "config" / "l1_runtime_baseline.json").read_text(encoding="utf-8"))
STATE = json.loads((ROOT / ".aurora" / "SIMULATION_STATE.json").read_text(encoding="utf-8"))


@pytest.fixture(name="sources")
def sources_fixture():
    """Load the committed model, registry and canon index."""
    return population.load_sources()


def _snapshot(**changes) -> PopulationSnapshot:
    return replace(PopulationSnapshot.from_baseline(BASELINE), **changes)


def _runtime(snapshot=None, run_root=None) -> OrionL1Runtime:
    runtime = OrionL1Runtime()
    if snapshot is not None:
        runtime.population = snapshot
    runtime.init_run(cloudbank_revision="a" * 40, seed=1452, persist=run_root is not None, run_root=run_root)
    return runtime


def _receipt(name: str, complete: bool = True) -> GovernanceReceipt:
    return GovernanceReceipt(
        l3_glyph_arbitration=True,
        continuity_and_relay_verification=True,
        l1_human_consent=complete,
        receipt_id=name,
        provenance="issue-1452-test",
    )


def _post(number: int = 1, **changes) -> StaffingDemand:
    values = {
        "demand_id": f"observation-{number}",
        "department": "Engineering",
        "role": "Night-shift technician",
        "staffing_seat": f"ENG-NIGHT-{number}",
        "provenance": "runtime:observation:tick-0",
    }
    return StaffingDemand(**{**values, **changes})


def test_counts_come_from_the_records(sources):
    counts = population.derive_counts(sources)
    assert counts["identified_human_records"] == len(sources["registry"]["human_staff"])
    assert counts["persona_resolved_humans"] + counts["partially_resolved_humans"] == 42
    assert counts["partially_resolved_humans"] == 6
    assert population.baseline_disagreements(BASELINE["population"], counts) == []


def test_systems_are_never_counted_as_crew(sources):
    before = population.derive_counts(sources)
    changed = copy.deepcopy(sources)
    changed["registry"]["l1_relay_agents"].append({"id": "L2_TEST"})
    after = population.derive_counts(changed)
    assert after["identified_human_records"] == before["identified_human_records"]
    assert after["system_entities"]["l1_relay_agents"] == before["system_entities"]["l1_relay_agents"] + 1


def test_every_resolution_names_its_canon_record(sources):
    revision = sources["index"]["authority"]["revision"]
    for person in population.persona_resolution(sources):
        assert person["provenance"].startswith(f"CanonRec@{revision}:canon/L1/characters/{person['canon_entity_id']}")


def test_a_new_record_status_must_be_classified(sources):
    sources["index"]["characters"][0]["record_status"] = "RUMOURED"
    with pytest.raises(ValueError, match="unclassified record status"):
        population.derive_counts(sources)


def test_a_wrong_baseline_count_blocks_preflight(tmp_path):
    baseline = copy.deepcopy(BASELINE)
    baseline["population"]["persona_resolved_humans"] = 30
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(baseline), encoding="utf-8")
    report = OrionL1Runtime(baseline_path=path).preflight()
    assert report["ready"] is False
    assert any("persona_resolved_humans" in blocker for blocker in report["blockers"])


def test_81_is_rejected_and_the_complement_stays_unknown(sources):
    model = sources["model"]
    claims = {claim["id"]: claim for claim in model["claims"]}
    chart_path = ROOT / claims["P-SEATS-73"]["source"]
    departments = json.loads(chart_path.read_text(encoding="utf-8"))["departments"]
    assert sum(unit["staff_count"] for unit in departments.values()) == claims["P-SEATS-73"]["value"]
    assert hashlib.sha256(chart_path.read_bytes()).hexdigest() == claims["P-SEATS-73"]["sha256"]
    assert claims["P-CREW-81"]["status"] == "rejected"
    assert model["decisions"]["current_complement"]["outcome"] == "unknown"
    assert BASELINE["population"]["current_human_crew_complement"] is None


def test_station_state_publishes_the_derived_counts(sources):
    assert STATE["population"] == population.state_population(BASELINE, sources)
    for old, new in STATE["population"]["deprecated_fields"].items():
        section, key = old.split(".")
        assert STATE[section][key] == STATE["population"][new]


def test_complement_of_81_with_a_smaller_named_subset():
    snapshot = _snapshot(current_human_crew_complement=81)
    snapshot.validate()
    assert snapshot.unresolved_or_background_crew == 39
    assert snapshot.persona_resolved_humans < snapshot.identified_human_records < 81


@pytest.mark.parametrize(
    "changes",
    [{"current_visitors": -1}, {"staffing_plan_seats": -1}, {"partially_resolved_humans": 7}],
)
def test_impossible_counts_are_refused(changes):
    with pytest.raises(ValueError):
        _snapshot(**changes).validate()


def test_unnamed_crew_cover_a_requirement_as_counts_only():
    runtime = _runtime(_snapshot(current_human_crew_complement=81))
    report = runtime.staffing_coverage({"Engineering": 30, "Medical": 20}, {"Engineering": 5, "Medical": 1})
    assert report.filled_by_background == {"Engineering": 25, "Medical": 14}
    assert report.uncovered == {"Engineering": 0, "Medical": 5}
    assert runtime.state.staffing.personnel == {}


def test_an_unknown_complement_claims_no_unnamed_cover():
    report = _runtime().staffing_coverage({"Medical": 3}, {"Medical": 1})
    assert report.background_known is False
    assert report.uncovered == {"Medical": 2}


def test_noticing_someone_does_not_add_them_to_the_station(tmp_path):
    runtime = _runtime(run_root=tmp_path)
    action = runtime.identify_background_crew(_post(), receipt=_receipt("notice-1"))
    record = runtime.state.staffing.personnel[action["personnel_id"]]
    assert runtime.state.staffing.human_complement_delta == 0
    assert record.arrival_provenance == "existing_complement:runtime:observation:tick-0"
    assert record.persona_resolution == "minimal"
    assert not hasattr(record, "name")

    runtime.observe_personnel(record.personnel_id, {"demonstrated_skill": "valve repair"}, provenance="log:1")
    runtime.resolve_personnel_persona(record.personnel_id, receipt=_receipt("resolve-1"))
    restored = OrionL1Runtime().load_run(runtime.state.manifest.run_id, run_root=tmp_path)
    assert restored.staffing.personnel[record.personnel_id].persona_resolution == "persona_resolved_run_state"
    assert restored.world_state["population"]["run_staffing"]["background_crew_identified"] == 1


def test_noticed_crew_are_not_counted_twice():
    runtime = _runtime(_snapshot(current_human_crew_complement=44))
    runtime.identify_background_crew(_post(), receipt=_receipt("notice-1"))
    report = runtime.staffing_coverage({"Engineering": 5}, {})
    assert report.filled_by_identified == {"Engineering": 1}
    assert report.filled_by_background == {"Engineering": 1}


def test_no_more_people_are_found_than_the_station_holds():
    runtime = _runtime(_snapshot(current_human_crew_complement=43))
    runtime.identify_background_crew(_post(1), receipt=_receipt("notice-1"))
    with pytest.raises(ValueError, match="no unidentified crew remain"):
        runtime.identify_background_crew(_post(2), receipt=_receipt("notice-2"))
    assert len(runtime.state.staffing.personnel) == 1


def test_identification_needs_authority_and_a_crew_post():
    runtime = _runtime()
    with pytest.raises(GovernanceError):
        runtime.identify_background_crew(_post(), receipt=_receipt("notice-1", complete=False))
    with pytest.raises(ValueError, match="not part of the crew complement"):
        runtime.identify_background_crew(_post(engagement_class="visitor"), receipt=_receipt("notice-2"))
    assert runtime.state.staffing.personnel == {}
