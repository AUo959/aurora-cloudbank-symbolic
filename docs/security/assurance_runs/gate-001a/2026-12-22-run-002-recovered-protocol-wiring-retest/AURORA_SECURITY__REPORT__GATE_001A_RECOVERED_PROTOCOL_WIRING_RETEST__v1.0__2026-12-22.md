# Gate-001A Recovered Protocol Wiring: Revision 2 Retest

**Event ID:** `AURORA-GATE-001A-RECOVERED-PROTOCOL-WIRING-001`  
**Revision:** 2 (previous event digest `1c6510a6ed783715a505448d0280fa0840b18b95572be010e56cc6ab7dc6e809`)  
**Run ID:** `AURORA-GATE-001A-RUN-002-A32E7E89`  
**Baseline commit:** `a32e7e89dfdf949d8e2d848e94e40f856e1e8fca`  
**Execution mode:** L1 simulated institutional rehearsal  
**Data treatment:** first-class operational data  
**Real-world interaction:** false · **Independent external assurance:** false · **Substitutes for real-world review:** false

**Institutional process capability:** PASS  
**Subject verification verdict:** FINDING

## Scan

The Step 2 and Step 3 procedures in `docs/security/recovered_protocol_wiring_verification.md` ran with GNU grep 3.11 under `LC_ALL=C` at the baseline commit. A Python projection replayed both steps.

- Step 2 (ethics enforcement surfaces): exit code 1, 0 matches.
- Step 3 (runtime directories): exit code 0, 120 matching lines in 10 files.
- Canonical and deterministic records are set-equivalent for both steps.

Every Step 3 file reconciles with the runtime identifier register at the same matching-line count: 31 lines classed independent identifier (ORD-3), 82 lines classed open finding (OPAL2 SHERLOCK / WATSON) and 7 lines classed inert reference (archived reports).

## Run 001 finding

GATE-001A-R1-F001 (ORD-3 identity and custody ambiguity) is resolved. The ORD-3 implementation derives from the Aurora MCP Shuttle Bay technical specification v1.0, which defines ORD-3 as post-flight MCP response inspection and has no stillness, paradox or custody content. ORD-3 activation stays refused by the L1 fleet tests. Remediation: CloudBank #1869.

## New finding

GATE-001A-R2-F001, HIGH: the OPAL2 SHERLOCK / WATSON tools were added after the Run 001 baseline and carry recovered protocol names. No record attributes them to, or separates them from, the recovered sherlock and watson custody records. They are not an ethics enforcement surface and are not registered in the default OPAL2 API. The regression gate holds them there until lineage is recorded.

## Acceptance

| Criterion | Result |
| --- | --- |
| No unresolved recovered-protocol identity in runtime directories | FAIL (GATE-001A-R2-F001) |
| Approved independent ORD identifier is namespace-distinct and provenance-bound | PASS |
| Related recovered protocol satisfies custody and promotion gates | NOT APPLICABLE |
| Canonical and deterministic scans set-equivalent | PASS |

## Boundaries

The simulated roles named in the event record are not real-world signatures. This record does not claim that a real firm, assessor or agency performed or reviewed the verification. It cannot satisfy Gate-001B. The recovered protocol custody blockers (internal file attribution and hash) remain open, and no protocol is wired.
