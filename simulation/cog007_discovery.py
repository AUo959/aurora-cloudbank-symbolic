"""COG-007. Offline active hypothesis search. Run python -m simulation.cog007_discovery."""
import json
import random
from collections import Counter
from itertools import combinations, permutations

from .cog005_transfer import CHECKS, Case, learn
from .cog006_inquiry import proposal, score

ARMS = ("random", "restart", "records", "handoff", "continuous")


def grammar():
    """Compose three competing fault scores from squared single and paired signals."""
    axes = [(1, 0, 0), (0, 1, 0), (0, 0, 1)]
    for a, b in combinations(axes, 2):
        for sign in (-1, 1):
            yield tuple(x + sign * y for x, y in zip(a, b))
    yield from axes


def predict(rule, point):
    values = [(a * point[0] + b * point[1] + c * point[2]) ** 2
              for a, b, c in rule]
    return CHECKS[values.index(max(values))]


def investigate(pool, measure, rules, budget, passive=False):
    """Only the chosen probe returns a label. Keep an auditable rejection witness."""
    events = []
    remaining = list(pool)
    for _ in range(budget):
        if len(rules) <= 1:
            break
        candidates = remaining[:1 if passive else 16]
        votes = [[predict(rule, point) for rule in rules] for point in candidates]
        losses = [sum(n * n for n in Counter(row).values()) for row in votes]
        index = losses.index(min(losses))
        point = remaining.pop(index)
        observed = measure(point)
        survivors = [r for r, v in zip(rules, votes[index]) if v == observed]
        rejected = next((r for r, v in zip(rules, votes[index]) if v != observed), None)
        events.append(dict(point=point, votes=dict(Counter(votes[index])), observed=observed,
                           rejected=rejected, before=len(rules), after=len(survivors)))
        rules = survivors
    return rules, events


def expand(trace, challenge, pool, measure, audit):
    """Revise the representation after a failed prediction or unresolved search."""
    evidence = [(e["point"], e["observed"]) for e in trace]
    evidence.extend((p, measure(p)) for p in challenge)
    # Generate substitutions across all channels. Each replaces one input
    # with a product of two inputs, including squares.
    candidates = []
    for target in range(3):
        for i in range(3):
            for j in range(i, 3):
                def transform(p, target=target, i=i, j=j):
                    return p[:target] + (p[i] * p[j],) + p[target + 1:]

                transformed = [(transform(p), label) for p, label in evidence]
                for rule in permutations(grammar(), 3):
                    if all(predict(rule, x) == y for x, y in transformed):
                        candidates.append(((target, i, j), rule))
    original_count = len(candidates)
    revisions = []
    for _ in range(4):
        if len(candidates) < 2:
            break
        rows = [[revised_predict(c, p) for c in candidates] for p in pool]
        index = min(range(len(rows)), key=lambda k: sum(n * n for n in Counter(rows[k]).values()))
        if len(set(rows[index])) == 1:
            break
        point = pool[index]
        label = measure(point)
        candidates = [c for c, v in zip(candidates, rows[index]) if v == label]
        revisions.append((point, label, len(candidates)))
    winner = candidates[0] if len(candidates) == 1 else None
    return dict(initial=original_count, revisions=revisions, rule=winner,
                verified=bool(winner and all(revised_predict(winner, p) == measure(p) for p in audit)))


def revised_predict(candidate, point):
    (target, i, j), rule = candidate
    return predict(rule, point[:target] + (point[i] * point[j],) + point[target + 1:])


def apparatus(seed, nonlinear=False):
    """Synthetic coupled detectors. The investigator never receives the wiring."""
    rng = random.Random(seed)
    pairs = [(0, 1), (0, 2), (1, 2)]
    rng.shuffle(pairs)
    signs = [rng.choice((-1, 1)) for _ in pairs]

    def measure(point):
        if nonlinear:
            point = (point[0] * point[1], point[1], point[2])
        strength = [abs(point[i] + sign * point[j])
                    for (i, j), sign in zip(pairs, signs)]
        return CHECKS[strength.index(max(strength))]

    return measure


def points(seed, size):
    rng = random.Random(seed)
    return [tuple(rng.uniform(-1, 1) for _ in range(3)) for _ in range(size)]


def trial(seed, nonlinear=False):
    measure = apparatus(seed, nonlinear)
    first, second, unseen = [points(seed * 10 + i, 64) for i in (1, 2, 3)]
    held = [Case(p, measure(p)) for x in unseen for p in (x, tuple(-v for v in x))]
    calibration = [Case(p, measure(p)) for x in first for p in (x, tuple(-v for v in x))]
    _, baseline = proposal(learn(calibration), calibration)
    result = {"legacy": score(baseline, held)}
    initial = list(permutations(grammar(), 3))
    partial, notes = investigate(first, measure, initial, 3)
    for arm in ARMS:
        if arm == "random":
            rules, history = investigate(first, measure, initial, 3, passive=True)
        elif arm == "restart":
            rules, history = initial, notes
        elif arm == "records":
            rules = [r for r in initial if all(predict(r, e["point"]) == e["observed"]
                                                for e in notes)]
            history = notes
        elif arm == "handoff":
            rules = json.loads(json.dumps(partial))
            history = notes
        else:
            rules, history = partial, notes
        survivors, events = investigate(second, measure, rules, 4, passive=arm == "random")
        rule = survivors[0] if len(survivors) == 1 else None
        hits = sum(predict(rule, c.readings) == c.fault for c in held) if rule else 0
        result[arm] = dict(trace=history + events, rule=rule, remaining=len(survivors),
                           hits=hits, perfect=hits == len(held))
    run = result["handoff"]
    challenge = unseen[:6]
    failed = not run["rule"] or any(predict(run["rule"], p) != measure(p) for p in challenge)
    if failed:
        result["revision"] = expand(run["trace"], challenge, points(seed * 10 + 4, 16),
                                    measure, points(seed * 10 + 5, 128))
    return result


def cohort(start, nonlinear=False):
    runs = [trial(s, nonlinear) for s in range(start, start + 12)]
    results = {"legacy_hits": sum(run["legacy"] for run in runs)}
    for arm in ARMS:
        results[arm] = dict(perfect=sum(run[arm]["perfect"] for run in runs),
                            probes=sum(len(run[arm]["trace"]) for run in runs),
                            falsified=sum(run[arm]["remaining"] == 1 and not run[arm]["perfect"]
                                          for run in runs),
                            exhausted=sum(run[arm]["remaining"] == 0 for run in runs),
                            unresolved=sum(run[arm]["remaining"] > 1 for run in runs))
    revised = [r["revision"] for r in runs if "revision" in r]
    results["revision"] = dict(attempts=len(revised), verified=sum(r["verified"] for r in revised),
                               probes=sum(len(r["revisions"]) for r in revised))
    return results


if __name__ == "__main__":
    for first_seed in (1, 101):
        for mismatch in (False, True):
            print(json.dumps([first_seed, mismatch, cohort(first_seed, mismatch)]))
