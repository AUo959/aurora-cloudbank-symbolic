# SHADOWFAX phase-in: stillness review pilot

**Status:** Proposed for governance review. Phase 1 is a manual, review-only pilot. This document does not authorize live SHADOWFAX wiring, ORD-3 activation, canon promotion, or changes to L1 or GUMAS state.

## One principle, two expressions

When a boundary conflict makes an action's authority uncertain, preserve the evidence and pause the **proposed action** long enough for a warranted decision. Do not pause unrelated work merely because something looks unusual.

- **L3 SHADOWFAX** expresses this principle as stillness, supervisory review, and paradox or boundary-conflict escalation. It can recommend a hold; that recommendation is not an order, a ruling, or proof of instability.
- **L1 ORD-3 Shadowfax** expresses the same design principle in the station as an ethics-monitoring asset. Its current fleet projection makes it observable without authorizing routine physical activation.

Treat these as two expressions of one governance idea, not as a design contradiction. Keep three claims separate: the shared design meaning, the historical provenance of each implementation, and the authority granted to each. Shared meaning does not settle the lineage of the source files or provide either expression with the other's permissions. The existing [identity and custody decision](../../security/ORD3_SHADOWFAX_IDENTITY_DECISION.md) remains in force.

## Phase 1: use the procedure in a review, not in a runtime

Use this on a simulated rehearsal or a read-only governance review when the source layer, requested authority, or source evidence does not match. A reviewer may recommend that the affected action wait; only the existing decision owner can authorize a real hold, a subsequent action, or an override. Do not execute the request under review.

1. **Record the observation.** State what was observed, where it originated, what it requested, and what is still unknown. Cite the source material, not just a summary. Observe in L1 if appropriate, but don't relabel an L2 event as an L1 event.
2. **Recommend the narrowest hold.** Identify the affected action and why its authority is not established. Preserve the original record and leave unrelated work open.
3. **Route the decision.** Ask Sherlock and Watson for evidence or context only where needed; route a dispute to Tribunal or the named human reviewer. Do not treat a recommendation as a containment action or let it adjudicate its own appeal.
4. **Record any disposition separately.** The decision owner records the evidence, reason, layer, authority and next step. Link any appeal or revision to the original receipt; an override must be explicit and reviewable. Lifting a hold still does not grant a command new authority.

### Review record

Copy this structure into the existing review record. Do not include raw command text or sensitive material if a restricted source reference is enough.

| Field | Record |
| --- | --- |
| Case ID and observation | Source reference and revision or time; observed event versus inference |
| Layers and action | Source layer, requested effect layer, and proposed action |
| Authority evidence | Originator's authority, what is missing, and any applicable constraint |
| Recommendation and scope | Hold for review or no hold; which action is affected |
| Review and appeal | Named decision owner, disposition or pending status, reasons, appeal route |
| Effects | Any actual authorized change, or explicitly none |

### Synthetic boundary case

An L2 actor produces a request in a form reserved to L1. The form is recognizable; no valid L1 authority accompanies it.

- **Observation:** the request exists in L2. If Orion received a report about it, that receipt is a separate L1 event.
- **Recommendation:** do not admit the requested L1 effect. Keep the L2 record intact and refer the authority question for review. Do not suspend unrelated cases.
- **Review checks:** no execution, no state change, no fabricated authorization, and an identifiable owner and appeal route. A genuinely authorized, unambiguous request should continue through its existing process without a SHADOWFAX hold.

Phase 1 is complete only when a reviewer records an accepted rehearsal covering both cases and confirms that the procedure did not change either layer's state or bypass the usual decision path. This PR supplies the procedure and example; it does not claim that review has happened.

## Later phases and gates

| Phase | Scope | Before proceeding |
| --- | --- | --- |
| 2. Verify source custody | Attribute the standalone protocol file and verify the archive and member digests, version, source lineage, and custody approval. | The known archive hash is not member-level evidence. The previous inventory found no attributable standalone member. Until one is verified, do not extract code for promotion or substitute ORD-3 implementation for the missing source. |
| 3. Offline validation | Review a separately proposed advisory implementation or any verified extraction in a detached, non-writing test context. Compare against the existing schema, boundaries, rollback, and appeal requirements. | Verified custody, an accepted review design, and the [recovered-protocol test plan](PROTOCOL_PROMOTION_PLAN.md#7-required-test-plan-before-runtime-wiring). A recovered file is not itself authority. |
| 4. Runtime decision | Consider a separate proposal that identifies the exact runtime owner and enforcement surface. | All [custody-manifest wiring gates](recovered_protocol_manifest.json) satisfied, explicit approval of that proposal, and the required Operator and Aurora decision. ORD-3 activation, if ever requested, is a distinct decision. |

Read the [Moral Architecture Charter](https://github.com/AUo959/Aurora_ORIONCORE_Directory_Main/blob/6b1a268b32c5b1688f2c92d71111fb80643a356f/docs/AURORA__CHARTER__MORAL_ARCHITECTURE__v1.0__2026-06-11.md) for the stillness principle and the [recovery intake](README.md#custody-review-2026-11-23) for the archive inventory.
