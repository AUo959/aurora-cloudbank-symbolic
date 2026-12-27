"""Final bounded preparatory experiment. No runtime or canon mutations.

One historical institution (first extended COG-010 seed), ten watches,
then one successor cohort of 32 distinct held-out mechanisms. No retuning.
All arms share the retained investigator and equal observation budgets.
Only past audited records may guide inheritance; future labels stay with
the evaluator. Inheritance models are deliberately simple proxies.
"""
import json
import random
from collections import Counter
from dataclasses import asdict

from .cog008_challenge import histories
from .cog009_dissent import review
from .cog010_evaluation import audit, cohort, watch_series
from .cog010_learning import BASE, TARGET, Investigator, revise

ARMS = ("control", "documentation", "mentorship", "critical")
SEED = int("e422834ef7f66e7169eb38b5cb4e9675ee7bcbb3", 16)
FAMILIES = ("odd", "majority")


def inherit(arm, mentor, records):
    """Return a newcomer prior and review practice, without changing the mentor."""
    if arm not in ARMS:
        raise ValueError(arm)
    prior = Counter(dict.fromkeys(FAMILIES, 6))
    policy = BASE
    notes = []
    objections = []
    if arm != "control":
        notes = [r["case"] for r in records]
        prior.update(r["rule"][0] for r in records
                     if r["rule"] and r["rule"][0] in FAMILIES)
    # Demonstrated reliability in past audited releases, not seniority.
    taught = [r for r in records if r["chair"] == mentor.name and r["rule"]]
    reliable = bool(taught) and sum(r["outcome"] == "correct" for r in taught) >= 0.8 * len(taught)
    if arm in ("mentorship", "critical") and reliable:
        prior.update(mentor.prior)
    if arm == "critical":
        objections = [(r["case"], r["dissent"], r["witness"]) for r in records
                      if r["dissent"] or r["witness"]]
        # COG-010's existing reform trigger; no invention of new method.
        if sum(r["witness"] is not None for r in records) >= 2:
            policy = TARGET
    return dict(prior=prior, policy=policy, records=notes, objections=objections,
                mentor_used=arm in ("mentorship", "critical") and reliable)


def run():
    rng = random.Random(SEED + 21)
    departing, retained = [Investigator(n, dict(p)) for n, p in
                           zip(("A", "B"), histories(rng))]
    seen = set()
    records = []
    for i, (_, observe, points, _) in enumerate(watch_series(rng, cohort(rng, seen), 10)):
        seats = (departing, retained) if i % 2 == 0 else (retained, departing)
        filing = review([(x, observe(x)) for x in points[:5]], points[5:36],
                        observe, [p.prior for p in seats], "full")
        result = revise(BASE, filing, points[36:], observe)
        case = f"pre-{i}"
        for seat, person in enumerate(seats):
            person.record(case, seats[1-seat], result, seat)
        outcome, witness = audit(result, observe)
        records.append(dict(case=case, chair=seats[0].name, rule=result["released"],
                            outcome=outcome, witness=witness,
                            dissent=[m for m in result["minutes"] if m[3]]))
    profiles = {a: inherit(a, departing, records) for a in ARMS}
    # All arms start from the same retained researcher. His/her records are
    # unchanged; only access to the departed colleague's transfer differs.
    scores = {a: Counter() for a in ARMS}
    cases = []
    for i, (kind, observe, points, _) in enumerate(cohort(rng, seen)):
        row = {}
        for arm, profile in profiles.items():
            priors = [profile["prior"], retained.prior]
            initial = [(x, observe(x)) for x in points[:5]]
            filing = review(initial, points[5:36], observe, priors, "full")
            result = revise(profile["policy"], filing, points[36:], observe)
            outcome, witness = audit(result, observe)
            scores[arm][outcome] += 1
            scores[arm][f"{kind}:{outcome}"] += 1
            row[arm] = dict(outcome=outcome, witness=witness, decision=result["decision"],
                            finding=result["released"], measurements=len(result["notes"])+len(result["repeat"]))
        cases.append(dict(case=f"post-{i}", family=kind, results=row))
    return dict(prior_records=records, departing=asdict(departing), retained=asdict(retained),
                profiles=profiles, scores=scores, cases=cases)


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True))
