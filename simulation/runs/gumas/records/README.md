# GUMAS run records

Each finished GUMAS run leaves one short record here. Aurora's always-on loop reads these files and notices
new ones. A run without a record stays unknown to Aurora. Records are L2 results and never canon.

| Part | What it holds |
| --- | --- |
| `what_happened` | The result in one or two sentences, with the main measured values |
| `what_decided_it` | Why it ended that way, and on what basis |
| `replay` | Repository, commit, command, inputs and the hashes a replay must match |
| `evidence`, `checks_passed`, `limits` | Files behind the record, whether the run's own checks passed, what it can't show |

`what_decided_it.basis` keeps the claim honest:

- `engine_rule`: the rule that ended one battle. It does not show what would change the result.
- `paired_comparison`: a study changed one thing and ran both versions over the same seeds.
- `not_established`: the run does not show what decided it.

## Writing one

- **One battle:** `python -m simulation.runtime.gumas_asymmetric.cli ...` writes `run_record.json` beside
  `run_meta.json`. Add `--publish` to put it here as well.
- **Run 0 and its controls:** when the evidence file changes, run
  `python simulation/runtime/gumas_battle_controls/controls_cli.py record <evidence file>`. A test fails until you do.
- **A study in ORIONCORE:** keep `run_record.json` in the study's `reports/analysis/gumas_*` folder.

To let Aurora tell whether a result was surprising, add an [expectation](../expectations/README.md).

A record reaches Aurora once it is on `main`. The contract is `simulation/runtime/gumas_run_record.py`. Training data
does not belong in a record.
