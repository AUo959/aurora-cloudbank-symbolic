# GUMAS run expectations

An expectation holds what the same battle or galaxy gave on other seeds. Aurora compares it with the
[run record](../records/README.md) of the same `run_id`, and tells the Pilot when the recorded result was surprising.
Expectations are L2 results and never canon.

**What counts as surprising.** Every run, the recorded one included, gets one score: how many standard deviations its
most extreme measure lies from the average. The recorded run is surprising when at most 5% of the runs score as high.
Scoring all runs alike keeps false alarms at or below 1 in 20, however many things were measured.

**What it does not show.** A surprising result can be luck, and the comparison never says what caused it. It also says
nothing about a setup nobody ran on other seeds.

## Writing one

- **One battle:** add `--expect 39` to `python -m simulation.runtime.gumas_asymmetric.cli ... --publish`. Each other
  battle takes about three minutes on one processor. The seeds follow from the run's name, so they can't be picked to
  suit.
- **A galaxy run in ORIONCORE:** `--publish` writes `run_expectation.json` beside the record.

The battle runtime and the galaxy engine are different simulations, so each run is compared only with its own kind.
The contract is `simulation/runtime/gumas_run_expectation.py`. An expectation reaches Aurora once it is on `main`, and it
stops counting when the record's measured result changes.
