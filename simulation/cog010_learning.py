"""Offline institutional learning. No station state or canonical personnel.

Freeze: 3 successive cohorts, each 8 parity, 8 majority, 12 conditional,
4 five-input thresholds. No truth table repeats across cohorts. Four fresh
replication measurements per arm after the same COG-009 full board.
Two false releases trigger proposals. Pilot on cohort two, confirm once
on cohort three. Require fewer errors and no loss of correct releases.
Break ties by errors, then correct, then proposal order. No retuning.
"""
from dataclasses import dataclass, field
from itertools import combinations

from .cog009_dissent import forecast, replicate

BASE = "blind"
TARGET = "stress"
CAUTION = "hold referrals"


@dataclass
class Investigator:
    name: str
    prior: dict
    notebook: list = field(default_factory=list)
    unfinished: list = field(default_factory=list)
    colleagues: dict = field(default_factory=dict)

    def record(self, case, other, filing, seat):
        exchanges = self.colleagues.setdefault(other.name, [])
        for step, minute in enumerate(filing["minutes"]):
            if minute[3]:
                exchanges.append((case, step, minute[seat], minute[1-seat]))
        self.notebook.append((case, filing["decision"], tuple(filing["notes"])))
        if not filing["released"]:
            self.unfinished.append(case)


def proposals(failures, chair, peer):
    if len(failures) < 2:
        return []
    # The rival family is available by design. Its actual parameters are hidden.
    return [
        (TARGET, chair.name, "Probe where a compatible threshold disagrees",
         peer.name, "This sacrifices blind sampling and assumes a rival family"),
        (CAUTION, peer.name, "Hold specialist findings for further review",
         chair.name, "This may suppress valid specialist work"),
    ]


def revise(policy, filing, reserve, observe):
    rule = filing["finding"]
    points = list(reserve)
    if policy == TARGET and rule:
        rivals = [(indices, flip) for indices in combinations(range(6), 5)
                  for flip in (0, 1)]

        def rival(x, model):
            indices, flip = model
            return int(sum(x[i] for i in indices) >= 3) ^ flip

        compatible = [m for m in rivals if all(
            rival(x, m) == y for x, y in filing["notes"])]
        points.sort(key=lambda x: -sum(rival(x, m) != forecast(rule, x)
                                       for m in compatible))
    repeat = [(x, observe(x)) for x in points[:4]]
    result = replicate(filing, repeat)
    if policy == CAUTION and filing["referral"] and result["released"]:
        result.update(released=None, decision="deferred")
    return dict(result, repeat=repeat)


def improves(candidate, baseline):
    return (candidate["wrong"] < baseline["wrong"]
            and candidate["correct"] >= baseline["correct"])


def select(options, scores):
    eligible = [p for p in options if improves(scores[p], scores[BASE])]
    return min(eligible, key=lambda p: (scores[p]["wrong"], -scores[p]["correct"]),
               default=BASE)
