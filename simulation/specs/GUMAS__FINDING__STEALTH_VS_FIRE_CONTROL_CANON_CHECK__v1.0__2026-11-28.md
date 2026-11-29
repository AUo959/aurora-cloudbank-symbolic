# GUMAS Finding — Stealth vs Fire Control, Canon Check v1.0

- **Date:** 2026-11-28
- **Status:** simulation calibration finding (non-canon; nothing is promoted)
- **CanonRec pin:** `dc629a5`
- **Queue item:** ORIONCORE `gumas-stealth-fire-threshold-calibration`

## Question

Run 0 (and every control) ended in a standoff. The surviving Sentinel- and Obsidian-class ships never fired at each other again after about macrostep 245. The question was whether canon intends stealth ships to be untargetable, or whether the simulation's calibration produced that result.

## Simulation facts

| Item | Value | Source |
| --- | --- | --- |
| Sentinel resolved stealth | 1000 (special_operations base 880 + "stealth" feature 120) | `canonrec_tactical/resolver.py` derivation v1.2 |
| Obsidian resolved stealth | 1000 (stealth_combatant base 930 + "cloaking" feature 120, clamped) | same |
| Raw contact, survivor vs survivor at ~3,500 km | about 445–453 | Run-0 trace |
| Raw contact ceiling at zero range | about 492 | `raw = (4·sensors + 3·range_quality + 3·readiness − 5·stealth)/10` with range_quality 1000 |
| Identity needed for `hostile_confirmed` | ≥ 600 | Phase-6 spec |
| Phase-6 v1.0 targeting rule | `hostile_confirmed` only | Phase-6 spec |

So under v1.0 rules, a stealth-saturated ship can never be confirmed hostile by another, at any range. Passive tracking (+75) raises track quality only, not identity, and confirmation memory never triggers because the pair was never confirmed.

## Canon evidence

| Source | Certainty | What it says |
| --- | --- | --- |
| `canon/L2/entities/ship_classes/cls_obsidian.json` | CANON | Quantum cloaking, advanced ECM, low-profile heat signature masking. Nothing about being unengageable. |
| `canon/L2/fleet/L2_GUMAS_SHIP_REGISTRY__v1.0.md` (Sentinel) | STAGING | Stealth capabilities, electronic warfare suites. |
| `canon/L2/events/event_dark_star_incident_4718_224.json` | CANON, concluded | The Judicator Prime Task Group "fought an unidentified cloaked fleet". The cloaked ships were exposed only later, by a sensor flare. |
| `canon/L2/operations/GUMAS_L2__SPEC__JUDICATOR_PRIME_COMBAT_DEFENSE__v1.0__2026-07-21.md` | STAGING | Doctrine puts "detection and classification" first; firing creates a detectable prefire signature. |

## Conclusion

Canon does not support a rule that cloaked or stealth ships cannot be engaged. The concluded Dark Star Incident directly records combat against hostiles that had not been identified. The standoff came from two simulation choices together:

1. the derivation clamps both classes to stealth 1000, which is a calibration ceiling and not a canon number;
2. the v1.0 Phase-6 rule allowed fire only on `hostile_confirmed` contacts.

## Resolution (owner-selected 2026-11-28)

- Phase-6 v1.1.0 versioned ROE: `MAX_EFFECT_FIRE` may engage `suspected_hostile` contacts. `CONTROLLED_FIRE` still requires `hostile_confirmed`, and `unknown` is never engaged.
- Also in the same change set:
  - hostile-ID track memory (Phase 6);
  - EW adaptation, where officers go passive when that restores a fire-quality track (Phase 4 v1.1.0).

Result: Run 0 resolves at macrostep 263 as `combat_incapacity`: the loyalists are incapacitated and the rebels are victor (committed evidence `053698b4…`). Before the change it was a standoff at 605. An earlier trial of this change, before it was rebased onto the side-local threat filter from #1743, ended at 266 with a loyalist victory. The winner of these equal-fleet battles is sensitive to small code changes, because the hit draws are seeded from source hashes.

## Open follow-ups (not changed here)

- The stealth clamp makes Sentinel and Obsidian indistinguishable (both 1000). A derivation that keeps headroom would preserve the difference between classes.
- The canon "prefire signature" (STAGING, Judicator-specific) suggests a general mechanic where firing exposes the shooter. It is not modeled.
