"""Offline COG-007 checks."""
import json
import unittest
from itertools import permutations

from simulation.cog007_discovery import apparatus, grammar, investigate, predict, trial


class DiscoveryTests(unittest.TestCase):
    def test_probes_are_charged_and_rejections_witnessed(self):
        calls = []
        oracle = apparatus(1)

        def measure(point):
            calls.append(point)
            return oracle(point)

        pool = [(1, 2, 3), (3, 2, 1), (1, 4, 2)]
        _, trace = investigate(pool, measure, list(permutations(grammar(), 3)), 2)
        self.assertEqual(calls, [e["point"] for e in trace])
        self.assertEqual(len(calls), 2)
        for event in trace:
            self.assertNotEqual(predict(event["rejected"], event["point"]), event["observed"])
            self.assertEqual(event["after"], event["votes"][event["observed"]])

    def test_interruption_and_reconstruction(self):
        run = trial(1)
        self.assertEqual(json.dumps(run), json.dumps(trial(1)))
        for arm in ("continuous", "records"):
            self.assertEqual(json.dumps(run[arm]), json.dumps(run["handoff"]))
        self.assertEqual(run["handoff"]["hits"], 128)
        self.assertEqual(run["handoff"]["trace"][2]["after"], 18)

    def test_abstain_on_ambiguity(self):
        run = trial(2)["handoff"]
        self.assertEqual(run["remaining"], 2)
        self.assertIsNone(run["rule"])

    def test_unique_explanation_can_fail_and_be_revised(self):
        run = trial(1, True)
        self.assertEqual(run["handoff"]["remaining"], 1)
        self.assertFalse(run["handoff"]["perfect"])
        self.assertTrue(run["revision"]["verified"])
        self.assertEqual(run["revision"]["rule"][0], (0, 0, 1))

    def test_no_revision_of_successful_case(self):
        self.assertNotIn("revision", trial(1))
