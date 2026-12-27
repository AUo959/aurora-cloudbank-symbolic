# COG-007 • How does an unfinished explanation become a testable hypothesis?

CloudBank | 2026-12-26 | Exploratory offline methods study following #1929

A unique surviving explanation failed on fresh evidence in 21 of 24 runs with a hidden nonlinear interaction. Allowing a change in how observations are represented produced a verified revised explanation in 19 of 24 runs. The researchers here are algorithmic roles. No live crew history or station procedure changed.

## Reproduce

Run `python -m simulation.cog007_discovery` and `python -m unittest discover -s tests -p 'test_cog*.py'`. Output contains the starting seed, interaction flag and cohort results. The two batches use 1–12 and 101–112. This was iterative exploration. Both batches informed the design of the revision stage.

## The problem

Three coupled detectors compete. Each responds to the magnitude of a sum or difference of two sensor values. Random wiring and signs are hidden from the investigator. Opposite input vectors have the same label. With paired calibration observations every class centroid is zero, so the COG-005 nearest-centroid method and every COG-006 reordering of those recalibrated centers tie. More generally a nearest-centroid class region is convex. A region containing opposite points contains their midpoint, so several classes cannot each win strictly at both points. The benchmark deliberately violates that assumption.

The search composes nine squared expressions from individual signals, pair sums and differences, assigning distinct expressions to clock, buffer and link in 504 ways. Each hypothesis predicts the largest score. From 16 available inputs the investigator selects the one minimizing the sum of squared vote counts, favoring disagreement. Only the chosen input returns an observation. Each trace records predictions by count, one discarded rule and its counterexample, and the remaining population. Search stops at zero or one candidate or the probe limit. An ambiguous result is withheld.

## What survives interruption?

Three probes precede interruption and four more are available afterward. Each strategy receives the same input pools. Success requires one rule and correct classification of all 64 fresh points and their opposites. The 128 checks are correlated pairs.

| Condition | Verified first / repeat | Total probes |
|---|---:|---:|
| Random probes across both stages | 4 / 2 | 163 |
| Discard first investigator's work | 0 / 0 | 168 |
| Reconstruct from observations | 11 / 11 | 145 |
| Serialize and restore surviving rules | 11 / 11 | 145 |
| Continue uninterrupted | 11 / 11 | 145 |

The recalibrated baseline classified 992 of 3,072 individual checks correctly. The restart arm spends the same maximum budget but loses access to three observations. Reconstruction and restoration are equivalent under the same deterministic search assumptions. There is no evidence here that a different mind contributed unique insight. The handoff is an in-memory JSON round trip.

In seed 1 the initial investigator narrowed 504 possibilities to 168, 55 and 18. The successor reduced those to 7, 3 and 1. The winning scores were (x+z)², (y−z)² and (x+y)². Seeds 2 and 110 still had two explanations after seven probes.

## When the original vocabulary fails

Replacing the first sensor value with x times y inside the apparatus breaks the original model. In the handoff arm, 21 unique answers failed the paired checks, two searches remained ambiguous and one exhausted its candidates. None passed.

For both environments the revision policy sees only the first six fresh inputs and their labels. A contradiction or absence of a unique rule triggers expansion. It substitutes any product of two channels, including squares, into any one channel, then tests 18 × 504 expressions against the trace and six checks. Up to four further disagreement probes are allowed. Verification uses 128 separately generated inputs per revised rule. The paired checks overlap the revision trigger and must never be counted as independent verification of a revision.

| Interaction result | First | Repeat |
|---|---:|---:|
| Revision triggered | 9 | 12 |
| Verified on fresh audit | 8 | 11 |
| Additional probes beyond six checks per run | 8 | 8 |

Seeds 4, 6 and 10 passed the small screen despite an incorrect rule. Seeds 9 and 108 reopened inquiry without a unique revision. No extra probes or retries were granted. In the original environment neither unresolved case benefited from expansion.

## Research implications

Preserve failed predictions and the exact observations that eliminated alternatives. A successor can reconstruct the search if the original assumptions and expression vocabulary remain available. Record the version of both. Do not treat uniqueness as a release criterion.

The designer provided the multiplication operator after observing the failure. The algorithm chose where and how to apply it. This demonstrates bounded composition, with no claim of designer-independent invention. The expanded search also receives more evidence and compute. A follow-up should freeze the vocabulary before a separate investigator supplies blind mechanisms, compare equal observation budgets, and test researchers with different prior methods. Keep all outcomes provisional.
