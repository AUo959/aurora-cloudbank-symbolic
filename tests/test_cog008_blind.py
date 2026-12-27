"""Guards for blind discovery and its matched controls."""
import random
import unittest

from simulation.cog008_challenge import FREEZE, histories, instrument, run
from simulation.cog008_investigators import (
    ARMS, AUDIT, BUDGET, INITIAL, POINTS, RULES, fit, investigate, predict,
)


class BlindTests(unittest.TestCase):
    def test_experience_changes_ties_only(self):
        priors = histories(random.Random(9))
        self.assertEqual([p["odd"] for p in priors], [10, 2])
        self.assertNotEqual(fit([], priors[0])[0][0], fit([], priors[1])[0][0])
        notes = [(x, predict(RULES[-1], x)) for x in POINTS]
        for p in priors:
            self.assertEqual(fit(notes, p), ([RULES[-1]], 0))

    def test_gate_cannot_be_represented(self):
        measure = instrument(random.Random(10), "gate")
        self.assertTrue(all(any(measure(x) != predict(rule, x) for x in POINTS)
                            for rule in RULES))

    def test_oracle_budget(self):
        priors = histories(random.Random(2))
        for arm in ("first", "second", "exchange", "passive"):
            calls = []

            def measure(x):
                calls.append(x)
                return x[0]

            trace, _ = investigate([(x, x[0]) for x in POINTS[:INITIAL]],
                                   POINTS[INITIAL:-AUDIT], measure, priors, arm)
            self.assertEqual(calls, [entry[3] for entry in trace])
            self.assertEqual(len(set(calls)), BUDGET)
            self.assertFalse(set(calls).intersection(POINTS[-AUDIT:]))

    def test_frozen_replay(self):
        rng = random.Random(int(FREEZE, 16))
        histories(rng)
        rows = list(run())
        self.assertEqual(len(rows), 48)
        for kind, row in rows:
            instrument(rng, kind)
            points = rng.sample(POINTS, len(POINTS))
            for arm in ARMS:
                for entry in row[arm]["trace"]:
                    self.assertIn(entry[3], points[INITIAL:-AUDIT])
            self.assertFalse(row["duplicate"]["scores"]["distinct"])
        self.assertEqual(sum(row["different"] for _, row in rows), 26)
