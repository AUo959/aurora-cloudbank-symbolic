"""COG-006 offline inquiry pilot. Run python -m simulation.cog006_inquiry."""
import json
import random
from itertools import permutations

from .cog005_transfer import CHECKS, Case, choose, instruments, learn, practice

IDEAL = ((1.6, 0, 0), (0, 1.6, 0), (0, 0, 1.6))
MODES = ("fixed", "solo", "records", "peer", "selective")
ORDERS = tuple(permutations(range(3)))


def reorder(values, order):
    return tuple(values[i] for i in order)


def score(model, cases):
    return sum(choose(model, c.readings) == c.fault for c in cases)


def proposal(model, cases):
    """Prefer the incumbent ordering on ties."""
    candidates = [(order, tuple(reorder(row, order) for row in model))
                  for order in ORDERS]
    return max(candidates, key=lambda pair: score(pair[1], cases))


class Investigator:
    def __init__(self, model, mode, threshold=4):
        if mode not in MODES:
            raise ValueError(mode)
        self.model = model
        self.mode = mode
        self.threshold = threshold
        self.history = []
        self.events = []

    def predict(self, readings):
        return choose(self.model, readings)

    def feedback(self, case, consult, calibrate, validate):
        self.history.append(case)
        t = len(self.history)
        recent = self.history[-6:]
        if self.mode == "fixed" or t < 6 or (self.events and t - self.events[-1]["t"] < 6):
            return
        misses = [t - 5 + i for i, c in enumerate(recent)
                  if self.predict(c.readings) != c.fault]
        if len(misses) < self.threshold:
            return
        order, alternative = proposal(self.model, recent)
        choices = [("retain", self.model), ("reorder", alternative)]
        # Request help when multiple explanations fit the local record about equally.
        ranking = sorted((score(tuple(reorder(row, p) for row in self.model), recent)
                          for p in ORDERS), reverse=True)
        margin = ranking[0] - ranking[1]
        if self.mode in ("records", "peer") or (self.mode == "selective" and margin <= 1):
            other, records = consult()
            reference = self.model if self.mode == "records" else other
            choices.append((self.mode, proposal(reference, records)[1]))
        choices.append(("recalibrate", learn(calibrate())))
        fresh = validate()
        scores = {name: score(candidate, fresh) for name, candidate in choices}
        action, winner = max(choices, key=lambda pair: scores[pair[0]])
        if scores[action] - scores["retain"] < 2:
            action = "retain"
        else:
            self.model = winner
        self.events.append(dict(t=t, misses=misses, order=order, margin=margin,
                                scores=scores, action=action))


def trial(seed, models, mode, changed, threshold=4):
    rng = random.Random(seed)
    onset = rng.randrange(13, 25)
    wiring = rng.choice(ORDERS[1:]) if changed else ORDERS[0]
    agent = Investigator(models[0], mode, threshold)
    notebook = []
    hits = []
    aligned = []
    for t in range(1, 61):
        order = wiring if t >= onset else ORDERS[0]

        def sample(offset, count=1):
            raw = instruments(seed * 10000 + t * 10 + offset, count)
            return [Case(reorder(c.readings, order), c.fault) for c in raw]

        case = sample(0)[0]
        prediction = agent.predict(case.readings)
        hits.append(int(prediction == case.fault))
        notebook.append(sample(1)[0])
        agent.feedback(case, lambda: (models[1], notebook[-6:]),
                       lambda: sample(2, 4), lambda: sample(3, 4))
        # Evaluator only. Decode predicted labels on the three noiseless signals.
        aligned.append(all(agent.predict(reorder(row, order)) == label
                           for row, label in zip(IDEAL, CHECKS)))
    start = onset - 1
    delays = [e["t"] - onset + 1 for e in agent.events if e["t"] >= onset]
    recovery = next((i - start + 1 for i in range(start, len(hits) - 4)
                     if all(aligned[i:i + 5])), None)
    return dict(onset=onset, hits=hits, events=agent.events,
                inquiry=delays[0] if delays else None, recovery=recovery)


def cohort(first, threshold=4):
    rows = {}
    for seed in range(first, first + 12):
        models = (practice(instruments(seed, 8)), practice(instruments(seed + 500, 8), "CMD_001"))
        for changed in (False, True):
            for mode in MODES:
                run = trial(seed, models, mode, changed, threshold)
                row = rows.setdefault(("shift " if changed else "stable ") + mode,
                                      dict(hits=0, tests=0, requests=0, changes=0, inquiry=[], recovery=[]))
                row["hits"] += sum(run["hits"])
                row["tests"] += len(run["events"])
                row["requests"] += sum(mode in e["scores"] for e in run["events"])
                row["changes"] += sum(e["action"] != "retain" for e in run["events"])
                for key in ("inquiry", "recovery"):
                    if changed and run[key] is not None:
                        row[key].append(run[key])
    return rows


if __name__ == "__main__":
    for first in (1, 101):
        print(json.dumps(cohort(first)))
