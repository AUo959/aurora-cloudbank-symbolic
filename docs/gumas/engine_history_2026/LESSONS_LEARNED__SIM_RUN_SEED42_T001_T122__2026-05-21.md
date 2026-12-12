# GUMAS SIM 2.5 — Lessons Learned
## Run: Seed 42 · Turns 1–122 · Closed 2026-05-21

---

## Run Summary

| Field | Value |
|---|---|
| Seed | 42 |
| Final turn | 122 |
| Final stability | 0.358 (threshold 0.480) |
| Final risk | 0.651 (threshold 0.540) |
| Active insurgencies at close | 4 (all in civil\_war phase) |
| Ledger records | 4,378 |
| Run duration | Hourly automation, unattended |
| Closure reason | Design review — lessons learned before next run |

---

## 1. Simulation Design

### 1.1 Turn 1 Initialization Anomaly

Turn 1 produced 141 events — 84% technology — compared to a stable per-turn baseline of 28–37 events in every subsequent turn. This is a seeding artifact, not a meaningful simulation turn. The engine bulk-populates technology state on init, which contaminates the event ledger and inflates the total record count.

**Lesson:** Initialization should be separated from turn 1. Either suppress T1 from the ledger, mark it with a distinct phase tag (`init`), or run it as a pre-game bootstrap that does not emit events. The current design makes T1 unusable for analysis and must be excluded manually.

### 1.2 The Civil War Attractor — No Exit Condition Reachable

The system entered a multi-faction civil war attractor at turn 16 (first CIVIL\_WAR\_ONSET) and never exited it. By turn 50 the attractor was fully locked. The four factions that entered civil war — ai\_warlord, galactic\_union, kaelar\_orders, separatist\_confed — held max insurgent strength (1.0) and 0.80 territory for the entire back half of the run, with popular support stable in the 0.41–0.43 range.

This means the insurgency resolution condition was never triggered across 107 turns of civil war. Whatever threshold governs resolution (popular support floor, insurgent strength decay, or external pressure), none of the natural simulation dynamics pushed any faction past it.

**Lesson:** The next run needs a reachable resolution path. This means either lowering the civil war resolution threshold, adding scenario events that apply external pressure to insurgencies, or introducing a resource-exhaustion mechanic that forces insurgency phases to decay over time. A simulation that can enter civil war but never exit it will always produce the same attractor.

### 1.3 No Interstate Conflict Ignited

`conflict_pressure` remained 0.000 for the entire run despite severe fragmentation. The system generated state fragmentation at 3/turn from T70 onward — but never crossed whatever threshold would trigger faction-vs-faction conventional war. All pressure was insurgency-driven.

**Lesson:** The faction tension or conflict escalation pathway needs review. It may require either a lower threshold for interstate conflict onset, explicit inter-faction grievance mechanics, or a scenario parameter that seeds initial inter-faction hostility. A run with zero interstate conflict and four permanent civil wars is narratively impoverished and mechanically stuck.

### 1.4 Technology Diffusion Collapsed and Stayed Down

Technology events were 84% of T1 (init), then 5% of events in Pre-Conflict (T2–15), and declined to 3% in Late Crisis (T101–122). The game world stopped innovating early and never recovered. No technology event broke through as a meaningful signal after T35.

**Lesson:** Technology diffusion needs a floor or a resilience mechanic. A world in sustained civil war should still produce technology transfer between non-combatant factions or via black-market channels. Consider a minimum technology rate tied to factions not in civil war.

### 1.5 Faction Population Stability Is Near Zero

`avg_population_stability` at T122 was 0.093 — effectively collapse-level. Yet no regime collapse events appeared. The population layer is under extreme stress that never cascades into structural outcomes.

**Lesson:** The population-to-collapse pathway is either gated too high or absent. The galactic\_union refugee population reached 0.89 at T122 with stress=0.500 and nothing happened. Define and implement a regime collapse trigger with observable consequences.

### 1.6 Legitimacy Is the Weakest Stability Contributor

At T122, stability contributions were: trust (0.132) > conflict relief (0.100) > legitimacy (0.093) > population (0.033). Leader legitimacy averaged 0.310 — low but stable. Legitimacy is the component most connected to long-run governance capacity, but its contribution to stability is smaller than passive conflict-relief credit.

**Lesson:** Reconsider legitimacy weighting. A world where 30% average legitimacy is not the primary driver of instability is one where governance failure doesn't register correctly. Legitimacy decay from sustained civil war should be steeper and its stability contribution should be higher.

---

## 2. Engine / Mechanics

### 2.1 Intelligence Compromise Is Structurally Dominant and Never Resolves

Intelligence compromise averaged 10.4/turn in Pre-Conflict and 12.3/turn in Late Crisis — the most consistent signal in the entire 122-turn run. It appeared before rebellion, before civil war, before state fragmentation. It was never resolved, never counteracted, and never produced observable downstream consequences beyond the event count.

**Lesson:** Intelligence compromise mechanics need a response surface. Either defending factions should be able to reduce their compromise exposure over time (counter-intelligence events), or sustained compromise should cascade into named consequences (asset loss, faction capability degradation). As-is, INTELLIGENCE\_COMPROMISE is noise — it fires constantly and does nothing visible.

### 2.2 Civil War Onset Rate Exceeded Resolution Rate Throughout

Civil war onset rate climbed from 0.80/turn (T16–35) to 2.45/turn (T101–122) — the highest of any era. This means the engine is continuously spawning new civil wars faster than it can resolve existing ones, even when the active insurgency count is already at 4. The system has no ceiling on simultaneous civil wars and no pressure that slows onset once a faction is already embattled.

**Lesson:** Add a civil war onset dampener tied to current active insurgency count or faction resource availability. A faction that is already fighting a civil war should be harder to destabilize further in the same turn, not easier.

### 2.3 State Fragmentation Averaged 3/Turn With No Structural Outcome

STATE\_FRAGMENTATION events averaged 2.49/turn in Escalation and 3.00/turn in Late Crisis — consistent background pressure — but produced no observable split, secession, or new entity in 122 turns. The events fire but the fragmentation mechanic has no completion state.

**Lesson:** Either implement a fragmentation completion event (territory split → new faction entity spawned) or remove STATE\_FRAGMENTATION as a distinct event type and fold its signal into existing instability scoring. Fragmentation that never fragments is confusing and wastes event budget.

### 2.4 Mass Conscription Surged Late With No Visible Effect

MASS\_CONSCRIPTION events began appearing at T11 but peaked at 2/turn in T118–122 — the highest rate of any era. Yet faction capabilities, insurgent strength, and territory figures were unchanged throughout. Conscription fired but connected to nothing.

**Lesson:** Conscription needs a downstream effect — either boosting faction military capacity, accelerating insurgency strength decay via manpower cost, or triggering population stress events. Currently it is a diagnostic signal with no mechanical consequence.

### 2.5 Popular Support for Insurgencies Was Stable and Low — Never Resolving

All four civil war insurgencies held popular support in the 0.41–0.43 range throughout the back half of the run. This is low enough that resolution should theoretically be possible, yet it never triggered. The resolution threshold may be set below the natural floor of the support dynamics.

**Lesson:** Audit the insurgency resolution formula. If popular support below ~0.40 is required for resolution and the natural floor under current mechanics is ~0.41, resolution is structurally unreachable. Either lower the support floor (via sustained population pressure or external intervention) or lower the resolution threshold.

---

## 3. Operational / Tooling

### 3.1 The Hourly Retrospective Pipeline Worked Cleanly

Lock management, turn advancement, report writing, evidence JSON generation, and archive rotation all functioned correctly across 122 turns. The `/tmp` lock path was the right call — no permission issues in unattended runs. Archive rotation correctly preserved 22 historical reports before the current run was active.

**Lesson:** No structural changes needed to the pipeline. The foundation is solid.

### 3.2 Alert Threshold Fatigue

RISK\_HIGH and STABILITY\_LOW have been firing on every run since roughly T50. After 70+ turns of continuous high alerts, these signals carry no actionable information — they confirm the system is in crisis, which is already known. The alert system has become background noise.

**Lesson for next run:** Add alert severity tiers or rate-limiting. Consider:
- A "persistent alert" state that fires once and stays latched rather than re-firing every turn
- Turn-delta thresholds (alert only when stability drops more than X in N turns) rather than absolute-value thresholds
- A "new alert" vs "sustained alert" distinction in the report header

### 3.3 Named Operational Context Was Empty for 122 Turns

Every retrospective report showed named actors, organizations, locations, mobile assets, logistics hotspots, and pressure hotspots as `none`. The L2 enrichment layer that was designed to populate this section never produced output.

**Lesson:** This is the single largest gap between the retrospective report's design intent and its actual output. The next run should either implement the named context enrichment pipeline or remove those fields from the report template to reduce false expectations. An empty "named actors" section for 122 turns of civil war is a clear signal the enrichment layer is not wired in.

### 3.4 Narrative Summaries Became Repetitive

The L2 narrative summary section produced formulaic output by the Late Crisis era. Phrases like "intelligence activity dominated" and "civil war state persisted" were essentially constants. The summary generator appears to template from phase counts rather than detecting what changed relative to prior turns.

**Lesson:** Wire the narrative generator to delta signals, not absolute counts. A narrative that says "intelligence compromise reached its highest single-turn count since T75" is more useful than "intelligence activity dominated." The evidence JSON already tracks the data needed to support this.

### 3.5 Single-Turn Cadence Is Slow for Long-Arc Analysis

At one turn per hour, 122 turns required 122 hours (~5 days) of unattended operation. The attractor was clearly established by T70. The back 50 turns confirmed the plateau but did not produce new information.

**Lesson for next run:** Consider a variable cadence — faster advancement during stable or predictable states, single-turn precision during phase transitions or high-alert periods. Alternatively, run a batch catch-up mode (N turns) when the system is in a confirmed attractor state, reserving hourly single-turn advancement for the volatile early phase.

---

## 4. Narrative / Worldbuilding

### 4.1 The Arc Is Complete but Has No Resolution Layer

Seed 42 produced a coherent three-act structure:

- **Act 1 (T1–35):** World initialization → first insurgency onset → escalation begins
- **Act 2 (T36–100):** Full civil war across four factions → sustained crisis plateau
- **Act 3 (T101–122):** Late crisis grinding → conscription surge → no resolution

This is a complete destabilization arc. What it lacks is any resolution arc — no ceasefire, no faction collapse, no political settlement, no external intervention. The story ends mid-sentence.

**Lesson:** The next run should be set up with at least one designed resolution pathway. This could be a scenario event seeded at a specific turn, a faction designed to be resolvable (low insurgent strength ceiling), or an external mediator mechanic. A simulation run should be designable to have a narrative shape, not just a trajectory that runs until manually closed.

### 4.2 The Five Civil War Factions Have No Narrative Identity

ai\_warlord, galactic\_union, kaelar\_orders, separatist\_confed — these factions were in civil war for 70–100 turns and generated thousands of events, but nothing was produced about who they are, what they want, or what the insurgencies represent. The sim knows their territory (0.80) and insurgent strength (1.0) but not their goals, grievances, or leaders.

**Lesson:** Faction canon needs to be established before the run begins, not derived from it. The next run should start with faction profiles in the L2 layer — even minimal ones — so that events like CIVIL\_WAR\_ONSET and STATE\_FRAGMENTATION attach to named entities with known context. This is what the named operational context section was designed to hold.

### 4.3 Intelligence Compromise Touched 10 Factions but Named None

At T122, 15 intelligence compromise events touched 10 defending factions — a systemically broad penetration of every major actor in the simulation. Yet none of this produced a named asset lost, a named agent burned, or a named operation compromised. The intelligence layer generated volume without content.

**Lesson:** The next run needs at least placeholder named assets in the intelligence layer so that INTELLIGENCE\_COMPROMISE events can reference them. Even a thin asset registry (faction → 2–3 named assets/networks) would transform the intelligence phase from noise into narrative.

### 4.4 Population Migration Was Constant but Directionless

POPULATION\_MIGRATION averaged 13/turn in the Late Crisis era, with factions exchanging population in small magnitudes (typical migration magnitude ~0.01). The constant churn produced no memorable event — no mass displacement, no faction demographic shift, no named destination that became a pressure point.

**Lesson:** Population migration needs narrative anchors. Named refugee destinations, faction demographic thresholds, or migration magnitude floors for notable events would allow the population layer to produce story. The galactic\_union refugee population of 0.89 at T122 is the most dramatic figure in the entire run and generated exactly one REFUGEE\_CRISIS event with no follow-on.

---

## 5. Priority Actions for Next Run

Ranked by expected impact:

| Priority | Area | Action |
|---|---|---|
| 1 | Engine | Implement insurgency resolution pathway with reachable threshold |
| 2 | Design | Establish faction canon and named assets before run begins |
| 3 | Engine | Add civil war onset dampener tied to active insurgency count |
| 4 | Design | Seed at least one designed resolution scenario event |
| 5 | Engine | Implement STATE\_FRAGMENTATION completion (split → new entity) or remove |
| 6 | Tooling | Add delta-based narrative generation to retrospective summaries |
| 7 | Design | Add inter-faction tension mechanic to enable interstate conflict |
| 8 | Engine | Wire MASS\_CONSCRIPTION to a downstream capability effect |
| 9 | Tooling | Implement named context enrichment pipeline or remove empty fields |
| 10 | Tooling | Add persistent-alert vs new-alert distinction to reduce threshold fatigue |
| 11 | Design | Separate T1 init from ledger turn sequence |
| 12 | Tooling | Variable cadence support (batch catch-up during confirmed attractor states) |

---

## 6. What Worked Well — Preserve for Next Run

- Lock management and hourly automation pipeline — solid, no changes needed
- Evidence JSON with falsifiable claims and ledger checkpoint hashes — strong design, keep as-is
- Per-turn event ledger with phase + event type tagging — the data is there; the analysis layer just needs to use it better
- Era-level trajectory analysis is readable and useful from the raw ledger
- The 3-turn slope and 6-turn volatility metrics in the trend block are the right signals; they just need calibrated thresholds

---

*Generated: 2026-05-21 | Seed: 42 | Turn range: 1–122 | Status: Run closed, lessons captured*
