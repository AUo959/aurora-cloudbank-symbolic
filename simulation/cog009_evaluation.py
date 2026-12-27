"""Run python -m simulation.cog009_evaluation."""
import random
from collections import Counter

from .cog008_challenge import histories, instrument
from .cog008_investigators import POINTS
from .cog009_dissent import POLICIES, forecast, replicate, review

FREEZE = "ffb80dfc5b999d6a619933ffe5a2e40971bee359"


def mechanism(rng, kind):
    if kind != "novel":
        return instrument(rng, kind)
    indices = rng.sample(range(6), 5)
    flip = rng.randrange(2)
    return lambda x: int(sum(x[i] for i in indices) >= 3) ^ flip


def trial(rng, priors, kind):
    observe = mechanism(rng, kind)
    points = rng.sample(POINTS, 64)
    initial = [(x, observe(x)) for x in points[:5]]
    repeat = [(x, observe(x)) for x in points[36:40]]
    filings = [review(initial, points[5:36], observe, priors, p) for p in POLICIES]
    for filing in filings:
        record = replicate(filing, repeat)
        rule = record["released"]
        misses = [x for x in points if rule and forecast(rule, x) != observe(x)]
        outcome = "open" if not rule else "wrong" if misses else "correct"
        yield dict(record, outcome=outcome, repeat=repeat,
                   audit_error=bool(set(misses).intersection(points[40:])))


def run():
    rng = random.Random(int(FREEZE, 16))
    priors = histories(rng)
    for kind in ["odd", "majority"] * 12 + ["gate"] * 24 + ["novel"] * 24:
        for record in trial(rng, priors, kind):
            yield ("standard" if kind in ("odd", "majority") else kind), record


def summary():
    rows = {}
    for kind, row in run():
        counts = rows.setdefault((kind, row["policy"]), Counter())
        counts[row["outcome"]] += 1
        counts[row["decision"]] += 1
        counts["referrals"] += int(row["referral"])
        counts["audit_error"] += int(row["audit_error"])
        counts["challenges"] += sum(m[3] for m in row["minutes"])
    return rows


if __name__ == "__main__":
    for key, values in summary().items():
        print(*key, dict(values))
