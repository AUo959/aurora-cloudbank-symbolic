# Velar remnant drafts (exploratory only)

Nothing here is canon. These records exist so GUMAS can run battles where each
side has its own authority, fleet and doctrine, starting with a Galactic Union
task force against a Velar Imperial Loyalist house fleet.

Owner decision (Travis, 2026-11-28): DRAFT Velar classes for exploratory runs
only. Imperial Loyalists fight first.

## Contents

| File | What it is |
| --- | --- |
| `ship_classes/cls_draft_velar_*.json` | Five DRAFT legacy-hull classes bound to `velar_imperium`. Canon has no Velar ship class. No proper names, hull figures or performance numbers are asserted; capability comes from the unchanged resolver reading `division` and `key_features`. |
| `DRAFT__DOCTRINE__VELAR_IMPERIAL_LOYALIST__v0.1__2026-11-28.json` | Side doctrine record for `org_imperial_loyalists`: 8 Q1000 axes and a standing-guidance block, each value tagged `CANON_CITED`, `INFERRED_FROM_CANON`, `DRAFT` or `GAP` with its canon basis. |
| `SCENARIO__P17_UNION_VS_VELAR_LOYALIST__v0.1__2026-11-28.json` | Union (loyalist side, control fleet, derived doctrine) against the Velar house fleet (rebel side, DRAFT hulls, record doctrine) on the frozen P17 geometry, 19 hulls a side. |

## Rules

- DRAFT classes resolve only in exploratory mode. Evidence mode refuses any
  DRAFT class or DRAFT-tagged doctrine value.
- Runs are `non_canon_simulation_instance` and record `evidence_grade: false`
  with the reasons in `run_meta.json`.
- Before any of this lands in CanonRec, run the aurora-canon-reconciler
  conflict scan and promote only what survives.

## Run

```bash
python -m simulation.runtime.gumas_asymmetric.cli \
  --canonrec-root <CanonRec checkout at the pinned source-set commit> \
  --scenario simulation/drafts/velar_remnant/SCENARIO__P17_UNION_VS_VELAR_LOYALIST__v0.1__2026-11-28.json \
  --out <dir>
# Compare against keyword-derived Velar doctrine:
#   add --doctrine rebel=derived
```

The canon survey and design behind these records are summarised in the PR
that introduced them (CloudBank #1746).
