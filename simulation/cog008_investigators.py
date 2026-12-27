"""Frozen COG-008 learner. Input is a shared notebook of labeled six-switch states."""
from collections import Counter
from itertools import combinations, product

POINTS = tuple(product((0, 1), repeat=6))
RULES = tuple((op, indices, flip) for op in ("odd", "majority")
              for indices in combinations(range(6), 3) for flip in (0, 1))
TRIALS = 48
INITIAL = 5
BUDGET = 4
AUDIT = 24
ARMS = ("first", "second", "exchange", "duplicate", "passive")


def predict(rule, point):
    op, indices, flip = rule
    total = sum(point[i] for i in indices)
    return int(total >= 2 if op == "majority" else total % 2) ^ flip


def fit(notes, prior):
    """Empirical error first. Practice breaks ties without excluding alternatives."""
    errors = {r: sum(predict(r, x) != y for x, y in notes) for r in RULES}
    best = min(errors.values())
    return sorted((r for r in RULES if errors[r] == best),
                  key=lambda r: -prior[r[0]]), best


def train(tasks):
    return Counter(fit(task, Counter())[0][0][0] for task in tasks)


def propose(rules, prior, pool):
    """Seek a balanced split under the learned method frequencies."""
    weights = [1 + prior[r[0]] for r in rules]
    total = sum(weights)

    def imbalance(point):
        yes = sum(w * predict(r, point) for r, w in zip(rules, weights))
        return abs(total - 2 * yes)

    return min(pool, key=imbalance)


def investigate(initial, pool, measure, priors, arm):
    notes = list(initial)
    available = list(pool)
    trace = []
    for step in range(BUDGET):
        left, errors = fit(notes, priors[0])
        right, _ = fit(notes, priors[1])
        if arm == "passive":
            point = available[0]
        elif arm == "exchange" and left[0] != right[0]:
            point = next((x for x in available if predict(left[0], x) != predict(right[0], x)),
                         None)
            if point is None:
                point = propose(left, priors[step % 2], available)
        else:
            point = propose(left, priors[int(arm == "second")], available)
        available.remove(point)
        label = measure(point)
        trace.append((left[0], right[0], errors, point, label))
        notes.append((point, label))
    return trace, [fit(notes, prior) for prior in priors]


def audit(fits, held):
    (left, error), (right, _) = fits
    votes = [sum(predict(side[0], x) == y for x, y in held) for side in (left, right)]
    return dict(correct=sum(votes), distinct=int(left[0] != right[0]),
                defensible=int(error == 0 and left[0] != right[0]
                               and any(predict(left[0], x) != predict(right[0], x)
                                       for x, _ in held)),
                both_perfect=int(min(votes) == len(held)), contradicted=int(error > 0))


# Preregistered protocol. Use the freeze commit as RNG seed. Two 12-task full-table
# histories, 10 odd and 2 majority vs the reverse, shuffled triples and polarities.
# 24 hidden single rules and 24 hidden mechanisms outside the grammar. Shuffle
# POINTS once per trial, reserve the last AUDIT before any query. Same split for
# all arms. Duplicate uses two copies of first with exchange. Report all arms by
# stratum, initial disagreement, final audit counters and paired mean accuracy.
# No retuning, retries or dropping failures. Audit labels only after predictions.
