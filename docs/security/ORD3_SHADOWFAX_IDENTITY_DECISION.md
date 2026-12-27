# ORD-3 and recovered SHADOWFAX custody decision

Tracking issue [#1361](https://github.com/AUo959/aurora-cloudbank-symbolic/issues/1361)

## Identity and authority

`ORD-3` is the L1 fleet identifier for the audit drone displayed as
Shadowfax. The CloudBank projection receipt attributes this identity to the
drone registry and fleet design. The ORD policy engine produces advisory
MCP dispatch orders. L1 mission admission requires a separate authorization
path. [Fleet authority receipt](../../config/l1_fleet_authority_receipt.json)

The recovered protocol record uses `shadowfax` as its protocol ID. Its
historical archive hash has been verified. Attribution and verification of
the internal protocol file and custody sign-off remain pending. The
available evidence leaves shared lineage undetermined. The L1 world
process continues to keep ORD-3 observable and blocks routine activation.
[Custody manifest](../ethics/recovered_protocols/recovered_protocol_manifest.json)
· [L1 fleet admission](../../simulation/l1_fleet.py)

## Arbitration configuration

The historical T12 configuration introduced the tribunal binding in
commit `43793c49`. A search of the tracked tree for the manifest basename
and binding key found the declaration and historical documentation. The
quantum Bayesian evaluator exports its own JavaScript manifest. The demo
and tests import the evaluator directly. The YAML declaration is removed.
Conflict detection and required arbitration remain in its configuration.
[Evaluator](../../src/core/quantum_bayesian.js)
· [Configuration](../../src/core/quantum_bayesian_manifest.yaml)

## Verification and open evidence

The configuration regression test requires the arbitration section to
contain only detection and arbitration requirements. The L1 fleet tests
continue to verify that ORD-3 is observable and barred from routine or
advisory-order activation. These checks address the configuration binding
and activation boundary. Gate-001A revision 2 ran against the remediation
commit and resolved the ORD-3 finding; it records the OPAL2 SHERLOCK / WATSON
lineage as the open finding.
[Revision 2 report](assurance_runs/gate-001a/2026-12-22-run-002-recovered-protocol-wiring-retest/AURORA_SECURITY__REPORT__GATE_001A_RECOVERED_PROTOCOL_WIRING_RETEST__v1.0__2026-12-22.md) Verification of the
external engagement requires Gate-001B evidence.
[Gate-001 verification](recovered_protocol_wiring_verification.md)

## Lineage evidence (2026-12-22)

The ORD-3 implementation traces to the Aurora MCP Shuttle Bay technical
specification v1.0, dated 2025-11-29, archived in ORIONCORE at
`archives/recovered_prototypes/aurora_new_11_9/02_DOCUMENTATION/Technical_Proposals/AURORA_MCP_SHUTTLE_BAY_TECHNICAL_SPEC_v1.0.md`
([source](https://github.com/AUo959/Aurora_ORIONCORE_Directory_Main/blob/78dafec5d3fb71307cd5eb2b89d1bb2b96b91db1/archives/recovered_prototypes/aurora_new_11_9/02_DOCUMENTATION/Technical_Proposals/AURORA_MCP_SHUTTLE_BAY_TECHNICAL_SPEC_v1.0.md),
git blob `e82d1a7c66d5b541432c2d48780d2a854c451b42`,
SHA-256 `96f9514dbf6e6ad19c7064ad922cddc5de6b3eb07d9b46fbe05de919e16dd12d`).
The file is in ORIONCORE, not in this repository, so CloudBank's own tests
cannot check it. Its hashes, and the absence of the words "stillness",
"paradox" and "custody" in it and in the companion proposal, were rechecked
against ORIONCORE on 2026-12-27. That specification defines
the ORD drone set (ORD-1 Gamma Swarm, ORD-2 Delta Scout, ORD-3 Shadowfax,
ORD-4 Wisp) as MCP response-validation infrastructure. It gives ORD-3 the
function "post-flight inspection", the AI pilot Aurora Lucent, and
capabilities for response integrity, drift, contamination, data-type and
size checks. The CloudBank code matches that design: `DroneType.SHADOWFAX`
is `"ORD-3 Shadowfax"`, it is assigned to post-flight inspection, and
`get_shadowfax_lucent()` binds the Lucent sub-core.

The specification and its companion proposal contain no stillness, paradox,
custody or recovered-protocol content, and they cite no SHADOWFAX bundle.
The recovered `shadowfax` protocol record describes stillness, supervisory
review and paradox escalation, and its archive
`SRB_SHADOWFAX_Stillness_v1.0.zip` predates the specification.

Decision: ORD-3 is an independent identifier. Its implementation derives
from the Shuttle Bay design, not from the recovered protocol, and the `ORD-3`
designation keeps it distinct from protocol ID `shadowfax`. This rests on the
design record and the code, not on the shared name. It does not approve or
wire the recovered protocol. The protocol custody blockers (internal file
attribution and hash) remain open, and ORD-3 physical activation stays
refused by the L1 fleet tests until the fleet admission path changes on its
own terms.

## Runtime name regression gate

Every file in `src/`, `modules/`, `api/` and `config/` that contains a
recovered protocol name is listed in the
[runtime identifier register](../ethics/recovered_protocols/runtime_identifier_register.json)
with its exact count of matching lines, its classification and the record it
relies on. ORD-3 entries are classed as independent identifiers bound to the
lineage evidence above, and cite the L1 fleet tests that refuse activation. The OPAL2 SHERLOCK / WATSON tools
were added after the Run 001 baseline and are recorded as an open finding,
because no record attributes them to or separates them from the recovered
sherlock and watson custody records. The register approves no wiring.
[`tests/ethics/test_recovered_protocol_runtime_register.py`](../../tests/ethics/test_recovered_protocol_runtime_register.py)
fails on any new, removed or changed match until a reviewer updates the
register, keeps the Step 2 enforcement surfaces at zero matches, and keeps the
SHADOWFAX custody bundle out of the repository cleanup script.

