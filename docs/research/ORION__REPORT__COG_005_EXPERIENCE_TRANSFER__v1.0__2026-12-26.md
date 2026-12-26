# COG-005 · When experience changes the first diagnostic check

26 December 2026 · L1 offline feasibility study · CloudBank baseline f5ea15bcaea26bb702be75a6a53103989abac0fb

**Finding.** With identical new measurements, changing prior calibration experience changed the selected diagnostic check in 544 of 576 pilot cases and 534 of 576 follow-up cases. In both sets the more accurate history depended on instrument wiring. The same learning rule could help or seriously mislead.

## What actually learned

An external nearest-centroid classifier learned three sensor patterns from confirmed faults. The real OrionL1Runtime queued and delivered practice evidence, stored a derived belief with a link to its testimony record and restored that belief after restart. The classifier then chose one check using only the restored centers and the new readings. No profile text, identity, privileged wiring map or evaluation answer is an input to the classifier. The runtime did not invent this algorithm or initiate the investigation. The mechanism is intentionally narrow.

Each practice run used a separate temporary directory and the same starting runtime seed 42. Each run reloaded before delivery, after delivery and after belief recording. Receipt and belief equality checks include IDs within a run. Leave-one-out practice accuracy supplies a diagnostic confidence value. It is neither a calibrated posterior nor a measure of personnel performance. The main comparison reused CMD_002 as a test address. CMD_001 was a recipient control. No operator, staffing, canon or persistent station changes occur.

## Design and results

A clock, buffer or link fault raises a particular sensor value above independent noise. A second wiring layout rotates the affected channel by one. Each seed supplies 24 practice examples and 48 new evaluation cases, balanced by fault. Practice and evaluation use distinct random streams. Normal and rotated worlds share the underlying faults, amplitudes and noise. A correct first check matches the hidden fault. This measures selection, not a completed repair.

For each seed, fit five models from matched practice, rotated practice, shuffled feedback, an exact repeat and the same matched evidence delivered to another recipient. Shuffling preserves measurements, task count and label frequency while disrupting the feedback relationship. It is a narrower control than a different field of professional experience. A separate reference selects the strongest signal with the correct wiring known in advance. No persona prompts or paid inference are involved.

| Measurement | Pilot seeds 1–12 | Follow-up seeds 101–112 |
|---|---:|---:|
| Normal layout, matched practice | 463 / 576 (80.4%) | 460 / 576 (79.9%) |
| Normal layout, shuffled feedback | 185 / 576 (32.1%) | 221 / 576 (38.4%) |
| Normal layout, rotated practice | 50 / 576 (8.7%) | 56 / 576 (9.7%) |
| Rotated layout, rotated practice | 455 / 576 (79.0%) | 471 / 576 (81.8%) |
| Rotated layout, normal practice | 54 / 576 (9.4%) | 53 / 576 (9.2%) |
| Normal layout, known wiring reference | 476 / 576 (82.6%) | 472 / 576 (81.9%) |
| Choice changed after practice layout swap | 544 / 576 (94.4%) | 534 / 576 (92.7%) |
| Choice changed after repeat | 0 / 576 (0.0%) | 0 / 576 (0.0%) |
| Choice changed after recipient swap | 0 / 576 (0.0%) | 0 / 576 (0.0%) |

The paired matched-minus-shuffled gain was 48.3 percentage points in the pilot and 41.5 in the follow-up. All 24 paired seeds favored matched practice. Follow-up gains ranged from one to 40 correct choices out of 48. Treat a seed as a paired unit because 48 cases share a fitted model. The follow-up used fresh seeds after fixing the procedure. It is an internal repeat with the same simulator, not independent validation.

In both sets the known-wiring rule outperformed learned normal-layout diagnosis. The classifier earns its value only where the mapping must be inferred. A changed wiring map systematically invalidates what used to be reliable. For an institution, this makes the conditions under which a method was learned worth preserving alongside its result.

## Reproduction

From the CloudBank root with Python 3.12 and the runtime dependencies installed, run

```sh
python -m unittest discover -s tests -p test_cog005_transfer.py
python -m simulation.cog005_transfer
python - <<'PY'
from simulation.cog005_transfer import trial
rows = [trial(seed) for seed in range(101, 113)]
print({key: sum(row[key] for row in rows) for key in rows[0]})
PY
```

[Experiment](../../simulation/cog005_transfer.py) · [Mechanics tests](../../tests/test_cog005_transfer.py) · [Earlier delivery study](https://github.com/AUo959/aurora-cloudbank-symbolic/pull/1920) · [Root acceptance criteria](https://github.com/AUo959/Aurora_ORIONCORE_Directory_Main/pull/420)

## Interpretation and next test

This is evidence of experience-dependent behavior in a bounded model. The dramatic reversal is partly built into the environment's cyclic wiring change. Identical results after a recipient swap are expected because identity is excluded. No result establishes autonomous discovery, human-like thought, or intellectual differences between actual crew members. The experiment supplies both the representation and the possible checks.

For the next test, let a researcher choose whether to request calibration, consult a colleague, change methods or keep diagnosing. Change the wiring without announcing the change. Include unchanged instruments so needless recalibration costs time. Compare recovery delay, total wrong checks and time spent against always-recalibrate and never-recalibrate controls. Require a fresh case and independently authored evaluation before claiming adaptive judgment.
