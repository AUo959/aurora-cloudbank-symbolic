import json
import random
import unittest
from collections import Counter

from simulation.cog010_evaluation import cohort, run
from simulation.cog010_learning import BASE, CAUTION, TARGET, select


class LearningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.history = run(21, 10)
        cls.stages = cls.history["archive"]

    def test_no_invented_motions(self):
        original = run()
        self.assertFalse(original["motions"])
        self.assertEqual(len(original["archive"][0]["failures"]), 1)

    def test_bounded_sampling(self):
        rng, seen = random.Random(5), set()
        for _ in range(3):
            list(cohort(rng, seen))
        with self.assertRaises(ValueError):
            list(cohort(rng, seen))

    def test_no_transfer_or_extra_observations(self):
        seen = set()
        for stage in self.stages:
            bank = Counter(c["truth"] for c in stage["cases"])
            self.assertEqual(set(bank.values()), {10})
            self.assertEqual(len(bank), 32)
            self.assertTrue(seen.isdisjoint(bank))
            seen.update(bank)
            for case in stage["cases"]:
                for row in case["results"].values():
                    self.assertEqual(row["notes"], case["results"][BASE]["notes"])
                    self.assertEqual(len({x for x, _ in row["notes"] + row["repeat"]}), 19)

    def test_continuity(self):
        a, b = self.history["staff"]
        self.assertNotEqual(a["prior"], b["prior"])
        self.assertEqual(sum(a["prior"].values()), 12)
        for person, peer in ((a, b), (b, a)):
            self.assertEqual(len(person["notebook"]), 960)
            self.assertTrue(person["colleagues"][peer["name"]])
            for stage in self.stages:
                for case, _ in stage["failures"]:
                    self.assertIn(case, person["unfinished"])
        self.assertTrue(json.dumps(self.history))

    def test_no_reward_for_silence(self):
        scores = {BASE: Counter(correct=8, wrong=2),
                  CAUTION: Counter(correct=1),
                  TARGET: Counter(correct=8, wrong=1)}
        self.assertEqual(select([CAUTION], scores), BASE)
        self.assertEqual(select([CAUTION, TARGET], scores), TARGET)

    def test_dissent_survives_outcome(self):
        pilot = self.stages[1]
        self.assertEqual(len(pilot["debate"]), 2)
        for motion in pilot["debate"]:
            self.assertNotEqual(motion["author"], motion["critic"])
            self.assertTrue(motion["objection"])
        self.assertEqual(self.stages[2]["active"], pilot["next_policy"])
