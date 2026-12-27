import unittest
from collections import Counter

from simulation.cog010_learning import Investigator, BASE, TARGET
from simulation.cog011_turnover import ARMS, inherit, run


class TurnoverTests(unittest.TestCase):
    def test_transfer_boundaries(self):
        mentor = Investigator("A", {"odd": 10, "majority": 2})
        records = [
            dict(case=str(i), chair="A", rule=("odd", (0, 1, 2), 0),
                 outcome="correct" if i < 8 else "wrong",
                 witness=None if i < 8 else ((0,) * 6, 0, 1), dissent=["challenge"])
            for i in range(10)
        ]
        a, b, c, d = [inherit(arm, mentor, records) for arm in ARMS]
        self.assertEqual(a["prior"], Counter(odd=6, majority=6))
        self.assertFalse(a["records"])
        self.assertEqual(len(b["records"]), 10)
        self.assertTrue(c["mentor_used"])
        self.assertEqual(c["policy"], BASE)
        self.assertEqual(d["policy"], TARGET)
        self.assertEqual(len(d["objections"]), 10)
        self.assertEqual(mentor.prior, {"odd": 10, "majority": 2})
        self.assertFalse(inherit("mentorship", mentor, [])["mentor_used"])

    def test_paired_budget_and_counts(self):
        result = run()
        self.assertEqual(len(result["prior_records"]), 320)
        self.assertEqual(len(result["cases"]), 32)
        for arm in ARMS:
            self.assertEqual(sum(result["scores"][arm][k] for k in ("correct", "wrong", "open")), 32)
        for case in result["cases"]:
            self.assertEqual({v["measurements"] for v in case["results"].values()}, {19})
        self.assertNotEqual(result["departing"]["prior"], result["retained"]["prior"])
        self.assertEqual(len(result["retained"]["notebook"]), 320)


if __name__ == "__main__":
    unittest.main()
