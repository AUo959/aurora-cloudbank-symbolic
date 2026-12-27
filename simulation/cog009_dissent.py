"""COG-009. Offline review board with an append-only record for each trial."""
from itertools import permutations

from .cog008_investigators import fit, predict, propose

POLICIES = ("forced", "defer", "dissent", "replicate", "refer", "full")
SPECIALISTS = tuple(("conditional", (a, b, c, d), flip)
                    for a, b, c, d in permutations(range(6), 4)
                    if c < d for flip in (0, 1))


def forecast(rule, x):
    if rule[0] != "conditional":
        return predict(rule, x)
    _, (a, b, c, d), flip = rule
    return (x[b] if x[a] else x[c] ^ x[d]) ^ flip


def review(initial, pool, observe, priors, policy):
    if policy not in POLICIES:
        raise ValueError(policy)
    notes = list(initial)
    available = list(pool)
    minutes = []
    for _ in range(4):
        left, errors = fit(notes, priors[0])
        right, _ = fit(notes, priors[1])
        chair, minority = left[0], right[0]
        witness = next((x for x in available if predict(chair, x) != predict(minority, x)), None)
        challenge = witness is not None and policy in ("dissent", "replicate", "full")
        x = witness if challenge else propose(left, priors[0], available)
        available.remove(x)
        y = observe(x)
        minutes.append((chair, minority, errors, challenge, x, y))
        notes.append((x, y))

    candidates, errors = fit(notes, priors[0])
    referral = errors > 0 and policy in ("refer", "full")
    if referral:
        candidates = [r for r in SPECIALISTS if all(forecast(r, x) == y for x, y in notes)]
    elif errors and policy != "forced":
        candidates = []
    for _ in range(6):
        if referral and len(candidates) > 1:
            def imbalance(point):
                return abs(2 * sum(forecast(r, point) for r in candidates) - len(candidates))

            x = min(available, key=imbalance)
        else:
            x = available[0]
        available.remove(x)
        y = observe(x)
        notes.append((x, y))
        if referral:
            candidates = [r for r in candidates if forecast(r, x) == y]
    if not referral:
        candidates, errors = fit(notes, priors[0])
        if errors and policy != "forced":
            candidates = []
    reason = "exhausted" if not candidates else "ambiguous"
    finding = None
    if len(candidates) == 1 or policy == "forced":
        finding = candidates[0]
        reason = "provisional"
    return dict(minutes=minutes, notes=notes, referral=referral, errors=errors,
                finding=finding, reason=reason, policy=policy)


def replicate(filing, observations):
    """Separate blind observations are collected before revealing the filed prediction."""
    rule = filing["finding"]
    failures = [(x, y) for x, y in observations if rule and forecast(rule, x) != y]
    veto = bool(failures) and filing["policy"] in ("replicate", "refer", "full")
    return dict(filing, failures=failures, decision="reopened" if veto else filing["reason"],
                released=None if veto else rule)


# Frozen evaluation. Seed from this commit. 24 standard (alternating odd and
# majority), 24 conditional and 24 novel mechanisms outside both vocabularies.
# Matched shuffled states: 5 initial, pool of 31 for 4+6 probes, 4 reserved for
# blinded repetition, 24 final audit. Score released findings against all 64
# states and separately record audit mistakes. Preserve unresolved cases.
# All arms get identical budgets. Only replicate/refer/full can veto.
# Compare full vs refer for minority challenges, full vs replicate for referral.
