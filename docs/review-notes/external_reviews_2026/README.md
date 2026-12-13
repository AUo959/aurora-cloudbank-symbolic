# External reviews of this repository (April–July 2026)

**Status:** historical review records. They are not current findings. Many issues they raise have since been fixed, and some were retracted by the reviewer in `review_v2`. Check each finding against the current code before acting on it.

Before this commit these reviews existed only in the owner's local `intake/` folder. They were found during the 2026-11-28 local-only sweep.

| File | Date | What it is |
|---|---|---|
| `Aurora_CloudBank_Review_R1_R10.md` | 2026-04-06 | Ten-round code review of `src/` with a phased remediation plan (6 P0 crashes, 1 P0 security issue, 9 P1, 14 P2/P3) |
| `aurora-cloudbank-symbolic_outside_review.md` | 2026-05-27 | Hostile-posture outside review of v2.1.0 |
| `aurora-cloudbank-symbolic_review_v2.md` | 2026-05-27 | The same reviewer's follow-up: what it retracts and what survives |
| `aurora-cloudbank-symbolic_README_DRAFT.md` | 2026-05-27 | Proposed README rewrite from that review |
| `aurora-cloudbank-symbolic_presentation_plan.md` | 2026-07-24 | Presentation-readiness plan |

Files are byte-identical to the originals. Hashes are in [MANIFEST_SHA256.txt](MANIFEST_SHA256.txt). `.gitattributes` turns off line-ending normalization, and `.codacy.yml` excludes this directory so lint fixes don't break the hashes. A regex secrets/PII scan found 0 hits.
