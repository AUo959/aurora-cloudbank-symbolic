"""COG-003/004: exercise real L1 receipts across interruption boundaries."""
import sys
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

SIM = str(Path(__file__).resolve().parents[1] / "simulation")
if SIM not in sys.path:
    sys.path.insert(0, SIM)

from l1_runtime import OrionL1Runtime  # noqa: E402

BASE_REVISION = "f5ea15bcaea26bb702be75a6a53103989abac0fb"


def trace(state, actor):
    """Keep direct testimony and beliefs separate from independent station review."""
    return [
        asdict(item)
        for item in state.character_knowledge.get(actor, [])
        if item.subject == "clock_check" or (
            item.subject.startswith("communication:") and item.epistemic_class == "testimony"
        )
    ]


class KnowledgeContinuity(unittest.TestCase):
    def exercise(self, restart):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = OrionL1Runtime()
            state = runtime.init_run(cloudbank_revision=BASE_REVISION, seed=42, run_root=root)
            run_id = state.manifest.run_id
            actors = ("CMD_001", "CMD_002")

            def checkpoint():
                nonlocal runtime, state
                if restart:
                    before = [trace(state, a) for a in actors]
                    runtime = OrionL1Runtime()
                    state = runtime.load_run(run_id, run_root=root)
                    self.assertEqual(before, [trace(state, a) for a in actors])

            for actor in actors:
                runtime.send_communication("R1: late signal", target=actor)
            checkpoint()
            self.assertEqual([trace(state, a) for a in actors], [[], []])
            runtime.advance(elapsed_minutes=1)
            for actor, hypothesis in zip(actors, ("clock", "queue")):
                (receipt,) = trace(state, actor)
                self.assertEqual(receipt["epistemic_class"], "testimony")
                self.assertEqual(receipt["value"]["content"], "R1: late signal")
                runtime.record_character_belief(
                    actor, "clock_check", hypothesis, confidence=0.6,
                    provenance=receipt["record_id"],
                )
            checkpoint()
            reviews = [
                item for item in state.character_knowledge[actors[0]]
                if item.epistemic_class == "station_record"
                and item.subject.startswith("communication:")
                and item.value["target"] == actors[1]
            ]
            self.assertTrue(reviews)
            self.assertTrue(reviews[0].provenance.startswith("character_review:"))
            prior = trace(state, actors[1])
            correction = runtime.send_communication("R2: clock offset", target=actors[0])
            checkpoint()
            self.assertEqual(len(trace(state, actors[0])), 2)
            runtime.advance(elapsed_minutes=1)
            checkpoint()
            received = trace(state, actors[0])
            self.assertEqual(len(received), 3)
            self.assertEqual(
                received[-1]["subject"], "communication:" + correction["message"]["message_id"]
            )
            self.assertEqual(received[-1]["epistemic_class"], "testimony")
            self.assertEqual(trace(state, actors[1]), prior)
            runtime.record_character_belief(
                actors[0], "clock_check", "recalibrate", confidence=0.8,
                provenance=received[-1]["record_id"],
            )
            runtime.send_communication("R2: clock offset", target=actors[1])
            checkpoint()
            self.assertEqual(trace(state, actors[1]), prior)
            runtime.advance(elapsed_minutes=1)
            checkpoint()
            other = trace(state, actors[1])
            self.assertEqual(other[:-1], prior)
            self.assertEqual(prior[-1]["value"], "queue")
            self.assertEqual(prior[-1]["confidence"], 0.6)
            self.assertEqual(other[-1]["value"]["content"], "R2: clock offset")
            self.assertGreater(other[-1]["tick"], received[-1]["tick"])
            self.assertEqual(trace(state, actors[0])[:3], received)
            result = []
            for actor in actors:
                records = trace(state, actor)
                known = set()
                for item in records:
                    if item["epistemic_class"] == "character_belief":
                        self.assertIn(item["provenance"], known)
                    self.assertNotIn(item["record_id"], known)
                    known.add(item["record_id"])
                    value = item["value"]
                    result.append((actor, item["tick"], item["epistemic_class"],
                                   value["content"] if isinstance(value, dict) else value,
                                   item["confidence"]))
            return result

    def test_interrupted_trace_matches_continuous_control(self):
        self.assertEqual(self.exercise(True), self.exercise(False))
