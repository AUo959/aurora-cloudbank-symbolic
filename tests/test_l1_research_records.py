"""ORI-R03 contract fixtures; no live run, model, or canon mutation."""

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "simulation"))

from l1_research_records import ResearchHistory, append_research_record  # noqa: E402
from l1_runtime_support import export_run_state, persist_run_state  # noqa: E402
from l1_runtime_types import (  # noqa: E402
    L1RunState, PopulationSnapshot, RunManifest, l1_run_state_from_payload,
)


class ResearchRecordTests(unittest.TestCase):
    def setUp(self):
        self.state = L1RunState(
            manifest=RunManifest(
                schema_version=1, runtime_contract_version="1.3.0", run_id="synthetic-l1",
                created_at="2026-12-27T00:00:00Z", cloudbank_revision="a" * 40,
                canonrec_revision="b" * 40, fleet_authority_receipt_sha256=None,
                embodiment_registry_sha256=None, seed=1, station_cycle_length_minutes=1440,
                station_cycle_minute=0, tick=2, status="active", canon_status="run_state",
                active_quarantines=[], population=PopulationSnapshot(
                    crew_capacity=250, current_human_crew_complement=None,
                    identified_human_records=0, persona_resolved_humans=0,
                    missing_named_human_claim=False, system_entities={},
                ),
            ),
            world_state={"synthetic": True},
        )

    def event(self, eid, kind, data, actor="fixture-a", **overrides):
        history = ResearchHistory(self.state)
        return {
            "schema_version": 1, "layer": "L1", "source_layer": "L1",
            "station_run_id": self.state.manifest.run_id, "event_id": eid,
            "previous": history.last, "kind": kind, "actor": actor,
            "recorded_at": "2026-12-27T00:00:00Z", "source_ref": "fixture:" + eid,
            "data": data, **overrides,
        }

    def add(self, eid, kind, data, actor="fixture-a", **overrides):
        return append_research_record(self.state, self.event(eid, kind, data, actor, **overrides),
                                      confidence=0.5)

    def question(self):
        self.add("q", "question", dict(observation="Clock disagreement", source_ref="obs:1",
                                     alternatives=["Clock mismatch", "Measurement effect"], next_action="Verify"))

    def plan(self, eid="p", actor="fixture-a", **overrides):
        self.add(eid, "plan", dict(question_id="q", supersedes=None, investigator="fixture-a",
                                  contributors=[], objective="Compare clocks", controls=["shared event"],
                                  sampling_and_analysis="paired observations", budget_ref="budget:fixture",
                                  authority_ref="authority:fixture", review_refs=[], stop_rules=["invalid clock"],
                                  mode="exploratory") | overrides, actor)

    def start(self, eid="r", actor="fixture-a", **overrides):
        self.add(eid, "run_started", dict(plan_id="p", environment_ref="env:fixture",
                                        code_revision="sha:fixture", model_revision="none",
                                        tool_refs=["clock"], input_refs=["obs:1"], seed=1,
                                        retry_of=None) | overrides, actor)

    def end(self, eid="e", actor="fixture-a", **overrides):
        self.add(eid, "run_ended", dict(run_id="r", result="failed", deviations=["wrong clock"],
                                      resource_use_ref="cost:fixture", output_refs=["trace:1"],
                                      checkpoint_ref="checkpoint:1", next_action="Verify clocks") | overrides, actor)

    def handoff(self, **overrides):
        self.add("h", "handoff", dict(plan_id="p", checkpoint_id="e", recipient="fixture-b",
                                     release_ref="release:1", ack_ref="ack:1", relief_ref="qualification:1",
                                     acknowledged_by="fixture-b", acknowledged_checkpoint="e",
                                     next_action="Retry with verified clock") | overrides)

    def finding(self, **overrides):
        self.add("f", "finding", dict(plan_id="p", claim="Instrument fault", scope="fixture only",
                                     run_end_ids=["e"], contrary_evidence=[], limitations=["one test"],
                                     replication_class="not_replicated", disposition="unresolved",
                                     review_refs=[]) | overrides)

    def restart(self):
        with tempfile.TemporaryDirectory() as directory:
            persist_run_state(self.state, Path(directory))
            payload = json.loads((Path(directory) / self.state.manifest.run_id / "state.json").read_text())
            self.state = l1_run_state_from_payload(payload)
        return ResearchHistory(self.state)

    def test_failed_run_handoff_restart_retry_and_dissent(self):
        self.question()
        self.plan()
        self.start()
        self.end()
        self.handoff()
        history = self.restart()
        self.assertEqual(history.events["e"]["data"]["result"], "failed")
        self.assertEqual(history.custodian["p"], "fixture-b")
        self.start("r2", "fixture-b", retry_of="e")
        self.end("e2", "fixture-b", run_id="r2", result="completed")
        self.finding(run_end_ids=["e", "e2"], disposition="provisional")
        self.add("d", "dissent", dict(finding_id="f", objection="Alternative remains",
                                      evidence_refs=["trace:1"]), "fixture-c")
        history = self.restart()
        self.assertEqual(history.events["f"]["data"]["run_end_ids"], ["e", "e2"])
        self.assertEqual(history.events["d"]["actor"], "fixture-c")
        self.assertEqual(history.pending_runs(), [])

    def test_handoff_cannot_transfer_a_pending_retry(self):
        self.question()
        self.plan()
        self.start()
        self.end()
        self.start("r2", retry_of="e")
        with self.assertRaisesRegex(ValueError, "terminal receipts"):
            self.handoff()
        history = self.restart()
        self.assertEqual(history.custodian["p"], "fixture-a")
        self.assertEqual(history.pending_runs(), ["r2"])
        self.end("e2", run_id="r2", result="interrupted")
        self.handoff(checkpoint_id="e2", acknowledged_checkpoint="e2")
        self.assertEqual(self.restart().custodian["p"], "fixture-b")

    def test_interruption_survives_without_invented_completion(self):
        self.question()
        self.plan()
        self.start()
        self.assertEqual(self.restart().pending_runs(), ["r"])
        self.end(result="interrupted")
        self.assertEqual(self.restart().events["e"]["data"]["result"], "interrupted")

    def test_confirmatory_pending_and_plan_revision(self):
        self.question()
        self.plan(mode="confirmatory")
        with self.assertRaisesRegex(ValueError, "review pending"):
            self.start()
        review = {"plan_id": "p", "review_refs": ["review:fixture"]}
        with self.assertRaisesRegex(ValueError, "independent"):
            self.add("review", "plan_review", review)
        self.add("review", "plan_review", review, "reviewer")
        self.start()
        self.plan("p2", supersedes="p", mode="confirmatory", review_refs=["review:fixture"])
        with self.assertRaisesRegex(ValueError, "review pending"):
            self.start("r2", plan_id="p2")
        with self.assertRaisesRegex(ValueError, "stale plan"):
            self.add("late-review", "plan_review", review, "reviewer")
        self.add("review2", "plan_review", review | {"plan_id": "p2"}, "reviewer")
        self.restart()
        self.start("r2", plan_id="p2")
        with self.assertRaisesRegex(ValueError, "stale plan"):
            self.plan("p3", supersedes="p")

    def test_plan_revision_cannot_bypass_custody(self):
        self.question()
        self.plan()
        with self.assertRaisesRegex(ValueError, "custodian"):
            self.plan("p2", "stranger", supersedes="p", investigator="stranger")
        self.start()
        self.end()
        self.handoff()
        with self.assertRaisesRegex(ValueError, "custodian"):
            self.plan("p2", supersedes="p")
        self.plan("p2", "fixture-b", supersedes="p", investigator="fixture-b")
        self.assertEqual(self.restart().custodian["p2"], "fixture-b")

    def test_replication_vocabulary_and_layer_qualified_evidence(self):
        self.question()
        self.plan()
        with self.assertRaisesRegex(ValueError, "layer-qualified"):
            self.start(input_refs=["L2:gumas"])
        self.start(input_refs=["L2:gumas:run-1"])
        self.end()
        with self.assertRaisesRegex(ValueError, "replication class"):
            self.finding(replication_class="independently replicated 9x")
        self.finding()
        history = self.restart()
        self.assertEqual(history.events["r"]["data"]["input_refs"], ["L2:gumas:run-1"])
        self.assertEqual(history.events["r"]["source_layer"], "L1")

    def test_failed_run_not_provisional(self):
        self.question()
        self.plan()
        self.start()
        self.end()
        with self.assertRaisesRegex(ValueError, "failed or interrupted"):
            self.finding(disposition="provisional")
        self.finding()
        with self.assertRaisesRegex(ValueError, "provisional status"):
            self.add("s", "status", dict(question_id="q", disposition="provisional", reason="test",
                                         next_action="Review", finding_id="f"))
        self.add("s", "status", dict(question_id="q", disposition="methodologically_exhausted",
                                     reason="clock failed", next_action="refer", finding_id="f"))
        self.assertEqual(self.restart().disposition["q"], "methodologically_exhausted")

    def test_reject_cross_layer_run_and_bad_chain(self):
        self.question()
        for change in ({"source_layer": "L2"}, {"layer": "L3"}, {"station_run_id": "other"},
                       {"previous": None}):
            with self.assertRaises(ValueError):
                self.add("s", "status", dict(question_id="q", disposition="unresolved", reason="test",
                                             next_action="test", finding_id=None), **change)
        self.assertEqual(len(self.state.station_records), 1)

    def test_acknowledgment_and_wrong_custodian(self):
        self.question()
        self.plan()
        self.start()
        self.end()
        with self.assertRaisesRegex(ValueError, "acknowledgment"):
            self.handoff(acknowledged_by="fixture-c")
        self.handoff()
        with self.assertRaisesRegex(ValueError, "custodian"):
            self.start("r2", retry_of="e")

    def test_tampered_persisted_chain_is_rejected_by_research_reader(self):
        self.question()
        self.plan()
        self.start()
        payload = copy.deepcopy(export_run_state(self.state))
        del payload["station_records"][1]
        restored = l1_run_state_from_payload(payload)
        with self.assertRaises(ValueError):
            ResearchHistory(restored)

    def test_other_epistemic_containers_unchanged_and_inputs_detached(self):
        before = copy.deepcopy(export_run_state(self.state))
        question = self.add("q", "question", dict(observation="Clock disagreement", source_ref="obs:1",
                                                alternatives=["clock"], next_action="Verify"))
        question.value["actor"] = "changed"
        after = export_run_state(self.state)
        self.assertEqual(ResearchHistory(self.state).events["q"]["actor"], "fixture-a")
        self.assertEqual({k: v for k, v in before.items() if k != "station_records"},
                         {k: v for k, v in after.items() if k != "station_records"})


if __name__ == "__main__":
    unittest.main()
