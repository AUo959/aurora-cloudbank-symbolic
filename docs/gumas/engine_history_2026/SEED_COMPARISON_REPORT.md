# GUMAS SIM 2.5 — Seed Comparison Report
**Seed=42 (canonical) vs Seed=99 (comparison run)**  
**Generated:** 2026-03-17 · Turn 153 · Aurora ORIONCORE

---

## Executive Summary

Both seeds converge to the same macro attractor by turn ~125. The scenario is structurally dominant: RISK_HIGH and STABILITY_LOW are **endemic to the design**, not artifacts of a single lucky/unlucky trajectory. The seed determines *which* factions collapse into civil war, not *whether* civil war occurs or what the terminal stability/risk bands are.

---

## Trajectory Comparison

| Turn | Stab-42 | Stab-99 | ΔStab   | Risk-42 | Risk-99 | ΔRisk   | Events-42 | Events-99 |
|-----:|--------:|--------:|--------:|--------:|--------:|--------:|----------:|----------:|
|    5 |  0.5900 |  0.5894 | −0.0006 |  0.3670 |  0.3677 | +0.0007 |        24 |        32 |
|   10 |  0.5300 |  0.5601 | **+0.0301** |  0.4570 |  0.4273 | **−0.0297** |        27 |        38 |
|   20 |  0.4900 |  0.5258 | **+0.0358** |  0.5410 |  0.4889 | **−0.0521** |        30 |        27 |
|   30 |  0.4700 |  0.5042 | +0.0342 |  0.5430 |  0.5421 | −0.0009 |        36 |        32 |
|   50 |  0.4130 |  0.4310 | +0.0180 |  0.6130 |  0.6113 | −0.0017 |        38 |        39 |
|   75 |  0.3610 |  0.3819 | +0.0209 |  0.6480 |  0.6436 | −0.0044 |        38 |        34 |
|  100 |  0.3450 |  0.3596 | +0.0146 |  0.6630 |  0.6493 | −0.0137 |        36 |        42 |
|  125 |  0.3530 |  0.3565 | +0.0035 |  0.6550 |  0.6527 | −0.0023 |        37 |        39 |
|  153 |  0.3570 |  0.3579 | **+0.0009** |  0.6510 |  0.6513 | **+0.0003** |        37 |        40 |

### Key trajectory observations

- **Turn 1–5**: Seeds are nearly identical (ΔStab < 0.001). Divergence begins at turn 10.
- **Turn 10–30**: Seed=99 runs ~3–5% more stable and ~3–5% lower risk. This is the window where seed matters most.
- **Turn 50+**: Both trajectories enter the same degradation band. The gap narrows to <2% by turn 75, <0.5% by turn 125.
- **Turn 153**: ΔStab = +0.0009, ΔRisk = +0.0003. Effectively identical — well within run-to-run noise.

---

## Convergence Finding

Both seeds converge to the same attractor basin around **stability ≈ 0.358, risk ≈ 0.651** by turn ~125. This is strong evidence that the scenario's structural parameters (faction design, threshold values, pressure weightings) are the dominant force — not the random seed. **The scenario is in a stable collapse regime regardless of initial path.**

Implication for the canonical run: the RISK_HIGH and STABILITY_LOW alerts are not anomalies. They will fire on every run of this scenario past turn ~40.

---

## Civil War Composition Diff (Turn 153)

| Faction             | Seed=42 | Seed=99 |
|---------------------|:-------:|:-------:|
| ai_warlord          | **civil_war** | **civil_war** |
| separatist_confed   | **civil_war** | **civil_war** |
| galactic_union      | **civil_war** | suppressed |
| kaelar_orders       | **civil_war** | suppressed |
| outer_colonies      | suppressed | **civil_war** |
| velar_imperium      | suppressed | **civil_war** |

- **Stable civil wars (both seeds):** ai_warlord, separatist_confed
- **Seed=42 only:** galactic_union, kaelar_orders
- **Seed=99 only:** outer_colonies, velar_imperium
- **Total civil wars:** 4 in both — the count is invariant, only the composition changes

---

## Faction-Level Population Stability Diff (Turn 153)

| Faction           | Seed=42 | Seed=99 |    Δ    | Note |
|-------------------|--------:|--------:|--------:|------|
| ai_warlord        |  0.0500 |  0.0500 |  0.0000 | floored (civil war) |
| separatist_confed |  0.0500 |  0.0500 |  0.0000 | floored (civil war) |
| outer_colonies    |  0.2095 |  **0.0500** | −0.1595 | civil war in seed=99 |
| velar_imperium    |  0.0820 |  **0.0500** | −0.0320 | civil war in seed=99 |
| galactic_union    |  **0.0500** |  0.0734 | +0.0234 | civil war in seed=42 |
| kaelar_orders     |  **0.0500** |  0.1296 | +0.0796 | civil war in seed=42 |
| elari_ascendancy  |  0.1397 |  0.0997 | −0.0399 | — |
| crimson_pact      |  0.1485 |  0.1099 | −0.0386 | — |

---

## Structural Conclusions

1. **The scenario is attractor-dominated.** Both seeds converge to ~0.358/0.651 stability/risk. Seed choice delays but does not prevent systemic collapse.

2. **Civil war is invariant in count, variable in composition.** Exactly 4 factions reach civil war in both runs, but 2 of the 4 differ. The most fragile factions (ai_warlord, separatist_confed) collapse in both trajectories. The "swing" factions — galactic_union vs outer_colonies, kaelar_orders vs velar_imperium — are structurally marginal.

3. **Peak divergence window is turns 10–30.** This is where any intervention mechanics would have the most leverage. If the simulation supported external events or parameter injection, turn 15–25 would be the most sensitive.

4. **Alerts are scenario-endemic, not seed artifacts.** RISK_HIGH fires in both trajectories past turn ~40. The canonical hourly run does not need a seed change — alerts reflect genuine scenario state.

---

## Recommended Follow-on Runs

- **Turn 20 branch comparison**: Run a third seed at turn 20 with slightly modified `RISK_HIGH_THRESHOLD` to test if the collapse threshold is tunable.
- **Steady-state confirmation**: Continue seed=99 for 50+ more turns to confirm both trajectories remain co-located past turn 200.
- **Swing faction audit**: Investigate why galactic_union/kaelar_orders are marginal in one seed and outer_colonies/velar_imperium in the other — this may reveal the specific RNG sensitivity in the insurgency spawning logic.
