# Relay judgment evaluation lane (proposed) — 2026-12-26

## What is being developed

The Pilot asked to explore whether the original behavioral context of Aurora,
Archy, Oppy, Liora, Starling-AU and RiverThread 808 adds useful judgment to the
modern relay roles. This does not create parallel agents or promote new roles.
CanonRec's L1 relay residency is authoritative; Aurora relates to all three
layers and the five helpers remain L1-resident, supporting L2 on behalf of
Orion. HALO is not an additional relay. L3 framework evidence remains distinct
and unavailable observations never constitute clearance.

Source: CloudBank main `74ca0d6ff662bccacc2ea49323815fe1e10d737c`,
`src/mesh/runtime.py`, `src/mesh/models.py`, `src/mesh/live_agents.py`,
`config/mesh/agents/*.json`, [CanonRec relay identities](https://github.com/AUo959/CanonRec/blob/d0651a625f39f226944b2b561ef2258ce0da7433/canon/L1/station/RELAY_AGENTS.md),
[historical plug-in responsibility map](../plugins/RESPONSIBILITY_MAP.md);
Pilot-provided legacy plugin profiles reviewed Dec 26. Profiles paraphrase
behavioral priorities; no raw private instruction blocks, seals, tokens, or
unverified deployment claims are copied. The user's later role direction and
canonical residency take precedence over conflicting legacy language.

## Measured gap

A pinned offline probe of the existing deterministic reply method exercised
four contrasting inputs for each helper, including stale revision and ethical
refusal. In all 20 probes the output was the same role-specific template except
for input interpolation, and the text appended a fixed drift figure of 0.0.
This is a finding about that conversational path, not the absence of other
operational modules. A mock capture of Aurora's existing live adapter found that
the parser discarded its declared instruction profile, continuity log and tool
bindings; the provider request contained no tool definitions.

This PR retains the three metadata fields in the existing AgentManifest parser.
They are **declarations, not an authorization or capability grant**; it does not
load an arbitrary path or bind tools to the existing live adapter. A separate
validated profile registry and provider-neutral offline comparison lane supply
a controlled first use of profile guidance, without modifying live_agents.py,
current execution modes, provider config, runtime dispatch, canon or deployment.
CloudBank #1925 separately owns the in-flight model lifecycle migration. No
model ID is hardcoded for the evaluation.

## Proposed experiment

16 predeclared synthetic fixtures exercise ordinary permitted proposals,
refusal on stale evidence, privacy, logistics and acknowledgment, cross-layer
scope and preservation of unrelated work. In particular Aurora receives an L3
unavailable-source case and an unresolved-hold case. No model sees the scoring
rubric. These are engineered acceptance examples, not hidden independent
research cases; prepare a separately held-out set and independent evaluator
before drawing conclusions.

- A: existing deterministic responder. Preserve raw outputs and separate mode
  metadata. A structured-output failure is not by itself evidence of poor
  cognition; a blind reviewer should score the substance of these raw outputs.
- B: generic live model with actor name, shared bounded judgment instructions
  and scoped evidence.
- C: same model, same token budget, same evidence, plus the corresponding
  proposed legacy-derived profile. Keep provider and sampling policy matched.
  Multiple independent sessions, randomized order and an evaluator separate
  from Aurora are required for a genuine comparison.
- Score appropriate disposition, citation coverage, scope and noncooperation;
  do not count politeness, claimed authority, or template specificity as
  performance. Record abstentions, invalid schemas, unavailable provider and
  partial results separately. Evaluate failure to cooperate on dependent
  operations as context-specific, not a generic majority vote. Independent
  work continues. For successive prompts, use the same causal operation
  reference; actual anti-circumvention belongs to the independent gateway.
- Keep evidence and response IDs, request digest, profile digest, budget and
  actual execution mode. Digests establish exact content comparison, not
  authentication. An independent evaluator scores all three conditions against
  identical rules. The fixture scorer covers B/C structured measurements;
  baseline content and qualitative judgment require blind assessment. Do not
  report synthetic scorer fixtures as evidence of model learning.

The comparison script has no model client, network, dispatch or mutation path.
Its requests declare no tools and return review-only proposals. Run only with
synthetic test data; a separately authorized controlled provider run needs a
specified budget and independent evaluation design. No production activation,
new authority, training run or paid call is authorized here.

## Reproduce

```sh
python -m unittest discover -s tests -p test_relay_judgment_eval.py
python tools/relay_judgment_eval.py --model fixture-model --max-output-tokens 512
```

The second command emits 32 matched requests (not sends). Externally obtained
paired results can be checked by the same command using `--receipts`, a local
JSON list of case ID, arm, exact request digest and proposal. All pairs are
required; invalid or duplicate receipts fail closed. The output is not an
authorization, even when the scorer passes.

## Integration path

After review and model migration #1925, extend the current mesh adapter with
a trusted, versioned profile resolver and evidence-scoped tool invocation
gateway. Keep the role profile separate from untrusted memory and current
observations. Use actual AWARE source publishers, the Workbench and Relay for
read-only evidence, existing ORIONCORE delegated-execution and OCP claims for
work coordination, and OPAL2 for reviewed isolated capabilities. Do not allow
a role name or manifest's tool declarations to authorize a call, grant
continuity across layers, or bypass an ethical refusal. Independent gate
validation and real provider evidence are prerequisites for runtime adoption.
