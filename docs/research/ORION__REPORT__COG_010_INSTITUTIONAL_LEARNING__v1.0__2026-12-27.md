# COG-010 | Institutional learning across research generations

27 December 2026 • Offline L1 research • CloudBank, stacked on #1933 at 298fa975

## What changed

Two investigators with different COG-008 practice histories rotate the chair through review, pilot and confirmation. Their personal notes, unresolved work, and reciprocal challenge records persist. Only the enacted policy enters their notebooks. Shadow policies share the same initial observations and investigation. Each arm gets five starting observations, ten probes and four replication measurements. The evaluator audits all 64 states after filing and saves the first counterexample to each false release.

Two or more false releases surviving blind replication in review trigger two predefined proposals. A proposes testing where compatible five-input threshold alternatives disagree with a finding. B objects that the test depends on a favored rival family. B proposes holding specialist releases. A objects that this loses valid work. The board records both objections and evaluates safety and yield separately. Fewer false releases and at least as many correct releases are required in pilot and again in confirmation. Unsuccessful procedures retire. The board gets no confirmation scores during selection.

## Design history and negative results

The original freeze da6dd49 requested 24 unique five-input thresholds when only 12 exist. Sampling stalled. Corrected before scores at 81e5d9f to four per phase alongside eight parity, eight majority and twelve conditional mechanisms. Seed equals this corrected commit as an integer plus the history index.

Index 0 produced one review error. No motion. Twenty more histories fixed at f1fc747 also produced zero triggers. Across 640 confirmation cases both policies had 510 correct, 6 incorrect and 124 open. A short review window missed the recurrent risk.

## Exploratory extension

At 20dcd6b we specified five additional histories, indices 21–25. Within each phase ten watches revisit the same 32 mechanisms in new measurement orders. Truth tables are disjoint between phases within a history. Each history starts independently. Repeated observations of the same mechanism can count toward the trigger. These are clustered trials, not 1,600 independent discoveries.

| History | Review errors | Pilot errors blind → stress | Confirmation errors blind → enacted | Correct in both confirmation arms |
|---|---:|---:|---:|---:|
| 21 | 3 | 5 → 1 | 3 → 0 | 252 |
| 22 | 4 | 3 → 0 | 1 → 0 | 250 |
| 23 | 2 | 3 → 0 | 6 → 1 | 255 |
| 24 | 1 | no motion | 2 → 2 | 255 |
| 25 | 2 | 4 → 0 | 4 → 1 | 258 |

Blind confirmation yielded 1,270 correct, 16 wrong and 314 open. Enacted procedures yielded 1,270 correct, 4 wrong and 326 open. All four boards testing specialist holds retired them after losing 87–97 correct pilot releases without preventing any error. All four retained targeted replication. History 24 kept blind sampling.

## Interpretation and handoff to ORIONCORE

This demonstrates conditional selection among authored procedures. The threshold competitor was supplied and the mechanism families were familiar. The study isolates policy effects given the same investigation. It does not establish autonomous invention, independent apparatus replication, or an advantage over always applying the targeted rule. Investigators retain distinct priors and interaction records. Trust does not evolve and past objections do not yet change forecasts. Debate consists of explicit arguments and scoring rules. No canonical people, operational procedures or live services changed.

Reproduce on Python 3.12 from the PR root.

    python -m simulation.cog010_evaluation
    python -m simulation.cog010_evaluation --panel
    for i in 21 22 23 24 25; do python -m simulation.cog010_evaluation "$i" 10; done
    python -m simulation.cog010_evaluation 21 10 --trace
    python -m unittest discover -s tests -p 'test_cog*.py'

The JSON trace includes decisions, objections, per-case measurements, truth tables, counterexamples, and both personal histories. Validation used the COG-008 through COG-010 test files in isolation. Review dependency #1933 before integration. Next compare against always-on stress tests with unfamiliar rival families and require failures on distinct mechanisms. Retain minority objections for later review. No promotion requested.

## Remaining counterexamples

| History | Confirmation case | Input | Filed | Observed |
|---|---|---|---:|---:|
| 23 | 115 | 000010 | 0 | 1 |
| 24 | 188 | 000110 | 0 | 1 |
| 24 | 189 | 001011 | 0 | 1 |
| 25 | 54 | 100000 | 1 | 0 |
