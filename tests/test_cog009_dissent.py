"""COG-009 policy and replay checks."""
import random
import unittest

from simulation.cog008_challenge import histories
from simulation.cog008_investigators import POINTS
from simulation.cog009_dissent import POLICIES, forecast, replicate, review
from simulation.cog009_evaluation import run


class DissentTests(unittest.TestCase):
    def test_budget_and_shared_evidence(self):
        priors = histories(random.Random(42))
        for policy in POLICIES:
            calls = []

            def observe(x):
                calls.append(x)
                return x[0]

            initial = [(x, x[0]) for x in POINTS[:5]]
            filing = review(initial, POINTS[5:36], observe, priors, policy)
            self.assertEqual(len(calls), 10)
            self.assertEqual(len(set(calls)), 10)
            self.assertTrue(set(calls).issubset(POINTS[5:36]))
            self.assertEqual(filing["notes"][:5], initial)

    def test_replication_retains_original(self):
        rule = ("odd", (0, 1, 2), 0)
        filing = dict(finding=rule, policy="full", reason="provisional")
        result = replicate(filing, [(POINTS[0], 1)])
        self.assertEqual(result["decision"], "reopened")
        self.assertIsNone(result["released"])
        self.assertEqual(result["finding"], rule)
        self.assertEqual(filing["reason"], "provisional")

    def test_frozen_run(self):
        counts = {"correct": 0, "wrong": 0, "open": 0}
        challenges = 0
        for kind, row in run():
            if row["policy"] != "full":
                continue
            counts[row["outcome"]] += 1
            self.assertFalse(set(row["repeat"]).intersection(row["notes"]))
            for chair, minority, _, challenge, x, _ in row["minutes"]:
                if challenge:
                    challenges += 1
                    self.assertNotEqual(forecast(chair, x), forecast(minority, x))
            if kind == "novel":
                self.assertNotEqual(row["outcome"], "correct")
        self.assertEqual(challenges, 88)
        self.assertEqual(counts, {"correct": 42, "wrong": 5, "open": 25})
