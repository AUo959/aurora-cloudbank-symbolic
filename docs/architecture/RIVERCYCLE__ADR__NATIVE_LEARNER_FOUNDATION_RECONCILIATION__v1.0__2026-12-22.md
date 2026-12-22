# ADR: The Native Learner Foundation Is the Aurora State Model

| Field | Value |
| --- | --- |
| Issue | #1468 (research: define the Aurora native learner foundation) |
| Status | Accepted for CloudBank: no parallel learner authority |
| Date | 2026-12-22 |
| Root revision read | Aurora_ORIONCORE_Directory_Main `25649ea` (main) |
| CloudBank change | `modules/rivercycle/asm_evaluation.py` (read-only evaluation interface) |

## Decision

CloudBank does not define a new learner. #1468 asked first for an inventory of existing state-model and learner designs in the root workspace, with this rule: "do not create a parallel learner/state-model authority in CloudBank." That inventory finds the Aurora State Model (ASM), owned by the root repository. Its contract already adopts this issue's constraints as invariants ASM-INV-009 to ASM-INV-013, each marked `source: CloudBank #1468`.

The native learner foundation is therefore the ASM, under root authority. CloudBank adds one thing the ASM needs from it: a read-only way to hand RiverCycle telemetry to ASM evaluation.

## Acceptance criteria mapped to evidence

All root paths are at `25649ea`.

| #1468 criterion | Where it is met | Evidence |
| --- | --- | --- |
| One narrow objective and intended benefit | Root | `docs/AURORA_STATE_MODEL_SYSTEM_SPEC_v0_1.md` sections 1 and 11.1. The first learner is a small structured sequence baseline that predicts `state_delta`, `event_labels` and `belief_delta_summary` from `world_state_before`, `intervention` and `observation_view` (contract `training_contract`). |
| Approved and excluded sources, with authority and provenance | Root | Contract `authority_model` (allowed: simulation, evaluation, synthetic_fixture; prohibited: canon, operational_truth, adjudicated_real_world_outcome). Manifest `source_repositories` pins exact revisions (`catalog/schemas/aurora_dataset_manifest_v2.schema.json`). |
| Canonical, simulated, derived, generated and quarantined data machine-distinguishable | Root and CloudBank | ASM-INV-001 and ASM-INV-012. Manifest `governance.classification` and `telemetry_role: observation_only`. CloudBank RiverCycle frames carry `canon_status: run_scoped_telemetry`, and `asm_evaluation_record` labels them `classification: telemetry`, `authority: evaluation`. |
| Baselines, metrics, held-out evaluation and failure thresholds | Root | `tools/asm_eval_harness.py` (no_change, empirical_frequency and persistence baselines fitted on train only; metric version `asm-eval-metrics/0.1.1`; G3 thresholds predeclared). Splits grouped by scenario family (ASM-INV-006). |
| Deterministic, reproducible evaluation harness | Root | Gate G1 (12/12 streams byte-stable) and ASM-INV-005 (source revisions, config hash, seed scopes and RNG fingerprint on every episode). Receipt: `reports/analysis/aurora_llm/ASM_TRAINING_READINESS_GATES__2026-12-12.md` TR-06. |
| RiverCycle consumed only as read-only observation and evaluation input | Root and CloudBank | ASM-INV-009. CloudBank: `asm_evaluation_record()` returns data only, with `training_signal: false` and `reward_for_measured_run: false`. Nothing in it can set those fields. RiverCycle itself was shown not to change the run (#1875). |
| No uncontrolled self-modification or online feedback path | Root | ASM-INV-010 (offline, frozen sealed manifest only). Manifest `governance.training_mode: offline_frozen_manifest`. |
| Learner output has no memory, canon, runtime or governance write authority | Root | ASM-INV-003, ASM-INV-007 and ASM-INV-011. `learner_output_authority: simulation`, `promotion_default: ineligible`. |
| Ethics, privacy, security, rollback and human review gates explicit | Root | ASM-INV-008 and ASM-INV-013 (Picard_Delta_3 and human review before any run). Spec section 15 (security, privacy and disclosure) and gate G5 (rollback and disable path tested). Implementation plan section 7 (risk register with stop conditions). |
| A separate training issue only if the design passes review | Root | The training readiness receipt records each run as an owner gate. Each run needs Travis's explicit go, given with the gate evidence, compute host and cost (TR-13). Run 1 went ahead on his go and failed G3. Later runs each have their own config and go request (`catalog/asm_run2_config.json` to `catalog/asm_run4_config.json`). |

## What CloudBank adds

`asm_evaluation_record(frame)` wraps one RiverCycle frame for ASM evaluation:

| Field | Value | Rule |
| --- | --- | --- |
| `authority` | `evaluation` | Contract `allowed_episode_authorities` |
| `classification` | `telemetry` | ASM-INV-012 |
| `provenance` | frame id, run id, seed, tick, schema, CloudBank and CanonRec revisions | ASM-INV-001 |
| `promotion_eligibility` | `ineligible` | Contract `promotion_default` |
| `telemetry_role` | `observation_only` | ASM-INV-009, manifest governance |
| `training_signal`, `reward_for_measured_run` | `false` | ASM-INV-009 |

It writes nothing and calls nothing. Using it in an ASM evaluation is a root-repository change, kept out of this PR as the issue requires.

## Go / no-go

- No-go on a new CloudBank learner. It would duplicate the ASM's authority.
- No new training issue is proposed from CloudBank. Training stays on the ASM track in the root repository, where each run is an owner gate.

## Not changed

- No root control-plane or CanonRec change.
- No training, deployment or online feedback.
- No learner output written anywhere.

*Built for consistency, clarity, and care.*
