"""Run python -m simulation.cog008_challenge. Evaluator owns all hidden labels."""
import json
import random
from collections import Counter
from itertools import combinations

from .cog008_investigators import (
    ARMS, AUDIT, INITIAL, POINTS, TRIALS, audit, fit, investigate, train,
)

FREEZE = "e8d9f2fd9f5da7d3df450c231f412a9b5264d5ff"


def instrument(rng, kind):
    channels = rng.sample(range(6), 4 if kind == "gate" else 3)
    reverse = rng.randrange(2)

    def observe(x):
        values = [x[i] for i in channels]
        if kind == "gate":
            a, b, c, d = values
            return (b if a else (c ^ d)) ^ reverse
        if kind == "odd":
            return (values[0] ^ values[1] ^ values[2]) ^ reverse
        return int(any(a and b for a, b in combinations(values, 2))) ^ reverse

    return observe


def histories(rng):
    priors = []
    for count in (10, 2):
        tasks = []
        for kind in ["odd"] * count + ["majority"] * (12 - count):
            measure = instrument(rng, kind)
            tasks.append([(x, measure(x)) for x in POINTS])
        priors.append(train(tasks))
    return priors


def trial(rng, kind, priors):
    measure = instrument(rng, kind)
    points = rng.sample(POINTS, len(POINTS))
    initial = [(x, measure(x)) for x in points[:INITIAL]]
    pool = points[INITIAL:-AUDIT]
    result = {"different": len({fit(initial, p)[0][0] for p in priors}) == 2}
    finished = {}
    for arm in ARMS:
        duplicate = arm == "duplicate"
        finished[arm] = investigate(initial, pool, measure,
                                    [priors[0]] * 2 if duplicate else priors,
                                    "exchange" if duplicate else arm)
    held = [(x, measure(x)) for x in points[-AUDIT:]]
    for arm, (trace, fits) in finished.items():
        result[arm] = dict(trace=trace, scores=audit(fits, held))
    return result


def run():
    rng = random.Random(int(FREEZE, 16))
    priors = histories(rng)
    for kind in ["odd", "majority"] * (TRIALS // 4) + ["gate"] * (TRIALS // 2):
        yield kind, trial(rng, kind, priors)


if __name__ == "__main__":
    rows = list(run())
    for gate in (False, True):
        subset = [row for kind, row in rows if (kind == "gate") == gate]
        print("gate", gate, "initial disagreement", sum(row["different"] for row in subset))
        for arm in ARMS:
            totals = Counter()
            for row in subset:
                totals.update(row[arm]["scores"])
            print(arm, json.dumps(totals), totals["correct"] / (2 * AUDIT * len(subset)))
