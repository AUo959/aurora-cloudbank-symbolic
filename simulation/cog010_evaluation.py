"""Run python -m simulation.cog010_evaluation. Use --trace for full JSON."""
import json
import random
import sys
from collections import Counter
from dataclasses import asdict

from .cog008_challenge import histories
from .cog008_investigators import POINTS
from .cog009_dissent import forecast, review
from .cog009_evaluation import mechanism
from .cog010_learning import BASE, Investigator, improves, proposals, revise, select

FREEZE = "81e5d9f8fc38f1eb424944b9aa36229bbc812bbc"


def cohort(rng, seen):
    for kind in ["odd", "majority"] * 8 + ["gate"] * 12 + ["novel"] * 4:
        for _ in range(1000):
            observe = mechanism(rng, kind)
            signature = bytes(map(observe, POINTS))
            if signature not in seen:
                seen.add(signature)
                break
        else:
            raise ValueError("distinct mechanisms exhausted")
        yield kind, observe, rng.sample(POINTS, 64), signature.hex()


def audit(result, observe):
    rule = result["released"]
    if not rule:
        return "open", None
    for x in POINTS:
        if forecast(rule, x) != observe(x):
            return "wrong", (x, forecast(rule, x), observe(x))
    return "correct", None


def run(index=0, watches=1):
    rng = random.Random(int(FREEZE, 16) + index)
    staff = [Investigator(name, dict(prior)) for name, prior in
             zip(("A", "B"), histories(rng))]
    seen, archive, motions = set(), [], []
    adopted = BASE
    batches = iter(cohort(rng, seen) for _ in range(3))
    for phase in ("review", "pilot", "confirmation"):
        options = [m[0] for m in motions] if phase == "pilot" else []
        active = adopted if phase == "confirmation" else BASE
        arms = list(dict.fromkeys([BASE, *options, active]))
        scores = {p: Counter() for p in arms}
        cases, failures = [], []
        for i, (kind, observe, points, signature) in enumerate(watch_series(rng, next(batches), watches)):
            case = f"{phase}-{i:02}"
            # Rotate chair based on completed work, keeping each person's prior.
            seats = staff[::-1] if len(staff[0].notebook) % 2 else staff
            initial = [(x, observe(x)) for x in points[:5]]
            filing = review(initial, points[5:36], observe,
                            [s.prior for s in seats], "full")
            results = {p: revise(p, filing, points[36:], observe) for p in arms}
            for seat, person in enumerate(seats):
                person.record(case, seats[1-seat], results[active], seat)
            for p, result in results.items():
                outcome, witness = audit(result, observe)
                scores[p][outcome] += 1
                result.update(outcome=outcome, counterexample=witness)
                if p == active and witness:
                    failures.append((case, witness))
                    for person in staff:
                        person.unfinished.append(case)
            cases.append(dict(case=case, family=kind, truth=signature,
                              chair=seats[0].name, results=results))
        retired = []
        if phase == "review":
            motions = proposals(failures, *staff)
        elif phase == "pilot":
            adopted = select(options, scores)
            retired = [p for p in options if p != adopted]
        elif active != BASE and not improves(scores[active], scores[BASE]):
            retired.append(active)
            adopted = BASE
        archive.append(dict(debate=list(debate(motions, scores)) if phase == "pilot" else [],
                            phase=phase, active=active, scores=scores,
                            failures=failures, retired=retired, next_policy=adopted,
                            cases=cases))
    return dict(freeze=FREEZE, index=index, watches=watches, motions=motions, archive=archive,
                staff=[asdict(s) for s in staff])


# Index 0 was inconclusive. Run 20 additional fixed seeds without exclusion.
# Each history starts independently. Within each, the same people persist.
def panel():
    counts = Counter()
    for index in range(1, 21):
        report = run(index)
        review_stage, pilot, final = report["archive"]
        counts["triggered"] += bool(report["motions"])
        counts["adopted"] += final["active"] != BASE
        counts["retained"] += final["next_policy"] != BASE
        for arm, policy in (("control", BASE), ("institution", final["active"])):
            for key, n in final["scores"][policy].items():
                counts[arm, key] += n
        yield index, pilot["scores"], final["active"], final["scores"], final["retired"]
    yield dict(counts)


def watch_series(rng, batch, watches):
    # First watch draws 32 distinct mechanisms. Later watches revisit these
    # with new measurement orders. No mechanism transfers to another phase.
    if watches < 1:
        raise ValueError("empty watch series")
    bank = list(batch)
    yield from bank
    for _ in range(watches - 1):
        for kind, observe, _, signature in bank:
            yield kind, observe, rng.sample(POINTS, 64), signature


def debate(motions, scores):
    for policy, author, argument, critic, objection in motions:
        delta = {k: scores[policy][k] - scores[BASE][k]
                 for k in ("correct", "wrong", "open")}
        yield dict(policy=policy, author=author, argument=argument,
                   critic=critic, objection=objection, delta=delta,
                   safety_vote=delta["wrong"] < 0,
                   yield_vote=delta["correct"] >= 0)


# Extension after zero triggers. Independent seeds 21..25. Ten watches
# per phase, same criteria, include all runs, report clustered outcomes.
if __name__ == "__main__":
    if "--panel" in sys.argv:
        print(*panel(), sep="\n")
    else:
        index, watches = (map(int, sys.argv[1:3]) if len(sys.argv) >= 3 else (0, 1))
        report = run(index, watches)
        if "--trace" in sys.argv:
            print(json.dumps(report))
        else:
            for stage in report["archive"]:
                print(stage["phase"], stage["scores"], stage["retired"], stage["next_policy"])
