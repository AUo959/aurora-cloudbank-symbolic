"""COG-005 public mechanics checks. No canon or external model required."""
import unittest
from collections import Counter

from simulation.cog005_transfer import (
    CHECKS,
    Case,
    decisions,
    instruments,
    learn,
    practice,
    trial,
    unrelated,
)


class ExperienceTransfer(unittest.TestCase):
    def test_equal_practice_and_disjoint_new_cases(self):
        cases = instruments(10, 8)
        scrambled = unrelated(cases, 12)
        self.assertEqual([c.readings for c in cases], [c.readings for c in scrambled])
        self.assertEqual(Counter(c.fault for c in cases), Counter(c.fault for c in scrambled))
        self.assertNotEqual(cases, scrambled)
        self.assertTrue({c.readings for c in cases}.isdisjoint(
            c.readings for c in instruments(11, 16)
        ))

    def test_classification_does_not_consume_evaluation_answers(self):
        model = learn(instruments(10, 8))
        cases = instruments(11, 16)
        hidden = [Case(c.readings, "withheld") for c in cases]
        self.assertEqual(decisions(model, cases), decisions(model, hidden))

    def test_incomplete_history_is_rejected(self):
        with self.assertRaises(ValueError):
            learn([Case((1.0, 0.0, 0.0), CHECKS[0])])

    def test_real_delivery_and_reload_retain_learned_parameters(self):
        cases = instruments(20, 8)
        self.assertEqual(practice(cases), learn(cases))

    def test_recipient_and_repeat_controls(self):
        row = trial(3)
        self.assertEqual(row["recipient_changes"], 0)
        self.assertEqual(row["repeat_changes"], 0)
        self.assertGreater(row["history_changes"], 0)

    def test_opposite_histories_can_reverse_the_best_first_check(self):
        # Transparent noiseless fixture, independent of the stochastic pilot.
        signals = [(1., 0., 0.), (0., 1., 0.), (0., 0., 1.)]
        original = [Case(x, label) for x, label in zip(signals, CHECKS)]
        shifted = [Case(x, label) for x, label in zip(signals[1:] + signals[:1], CHECKS)]
        self.assertEqual(decisions(learn(original), original), list(CHECKS))
        self.assertEqual(decisions(learn(shifted), shifted), list(CHECKS))
        self.assertNotEqual(decisions(learn(shifted), original), list(CHECKS))
