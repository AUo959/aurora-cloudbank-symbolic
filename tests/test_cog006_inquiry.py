"""Regression tests for the bounded inquiry experiment."""
import unittest

from simulation.cog006_inquiry import (
    CHECKS, IDEAL, MODES, Case, Investigator, instruments, learn, trial,
)


def models(seed):
    return learn(instruments(seed, 8)), learn(instruments(seed + 500, 8))


class InquiryTests(unittest.TestCase):
    def test_no_announcement_or_anticipation(self):
        for mode in MODES:
            stable = trial(4, models(4), mode, False)
            shifted = trial(4, models(4), mode, True)
            t = shifted["onset"]
            self.assertEqual(stable["hits"][:t - 1], shifted["hits"][:t - 1])
            self.assertEqual([e for e in stable["events"] if e["t"] < t],
                             [e for e in shifted["events"] if e["t"] < t])
            self.assertEqual(shifted, trial(4, models(4), mode, True))

    def test_no_probe_without_contradiction(self):
        agent = Investigator(IDEAL, "peer")
        for _ in range(12):
            agent.feedback(Case(IDEAL[0], CHECKS[0]), self.fail, self.fail, self.fail)
        self.assertFalse(agent.events)

    def test_validation_can_veto(self):
        agent = Investigator(IDEAL, "solo")
        clean = [Case(v, label) for v, label in zip(IDEAL, CHECKS)]
        for _ in range(6):
            agent.feedback(Case(IDEAL[0], CHECKS[1]), self.fail,
                           lambda: clean, lambda: clean)
        self.assertEqual(agent.events[0]["action"], "retain")
        self.assertEqual(agent.model, IDEAL)

    def test_ambiguous_incident(self):
        runs = {mode: trial(4, models(4), mode, True) for mode in MODES}
        self.assertFalse(runs["fixed"]["events"])
        self.assertIsNone(runs["fixed"]["recovery"])
        self.assertEqual(runs["solo"]["recovery"], 11)
        self.assertEqual(runs["solo"]["events"][1]["action"], "recalibrate")
        for mode in ("peer", "records", "selective"):
            event = runs[mode]["events"][0]
            self.assertEqual(event["misses"], [16, 17, 18, 19])
            self.assertEqual(event["action"], mode)
            self.assertEqual(runs[mode]["recovery"], 4)

    def test_selective_can_work_alone(self):
        events = [e for seed in range(1, 13)
                  for e in trial(seed, models(seed), "selective", True)["events"]]
        self.assertTrue(any("selective" not in e["scores"] for e in events))
        for event in events:
            self.assertEqual("selective" in event["scores"], event["margin"] <= 1)
