# Recovered Protocol Custody Retrieval Worklist

**Tracking:** #1233 (ethics documentation follow-ups) and #1361 (SHADOWFAX)  
**Updated:** 2026-12-22  
**Runtime posture:** planning only. Nothing here authorizes wiring.

The custody records in [`recovered_protocol_manifest.json`](recovered_protocol_manifest.json)
still carry `PENDING` package and internal-file hashes. The expected values
are already on record, and the packages are known by path, size and hash in
the ORIONCORE archive inventory. The packages themselves are not in any
repository: they sit in the local Aurora workspace. What remains is a
retrieval on that machine, then a hash comparison.

## Expected internal-file hashes

From `archives/recovered_prototypes/aurora_2_5_dev/ETHICS_LAYER_v2.5_CHECKSUMS.txt`
in ORIONCORE (git blob `d087e528`), the Aurora 2.5 ethics layer checksum list:

| Protocol | Internal file | Expected SHA-256 |
| --- | --- | --- |
| sherlock | `Sherlock_Protocol_v1.1.json` | `1c40e15fb941b682e6546bad59f70bdca9e518b0b50b0062b609a986076163e4` |
| watson | `Watson_Protocol_v1.json` | `434dab79e6df95327cbeb1556406f103e96fd97a95413f68c5def75cdae0d773` |
| moriarty | `Moriarty_Protocol_v1.json` | `ec05e2c7a07d8b3fe2d7bd7f4438e22cefd444fb52c953de3229fddd95072d2a` |
| tribunal | `Tribunal_Spec_v1.json` | `b59dafe3dc8a8dce8382ca7d973f5928e533fead6128028c7d9020f9a494b90e` |
| shadowfax | not listed | no expected internal hash on record |

The extracted `MORIARTY_PROTOCOL_v1.json` in ORIONCORE's
`archives/recovered_prototypes/cloudhub_deploy/` hashes to `02da50ca…`, so it
is a different file from `Moriarty_Protocol_v1.json` above and does not
satisfy the moriarty record.

## Candidate packages in the local workspace

Paths are relative to the local ORIONCORE workspace root, as recorded in
ORIONCORE `catalog/archive_inventory.jsonl`.

| Protocols | Package path | Bytes | Expected SHA-256 |
| --- | --- | --- | --- |
| sherlock, watson, moriarty, tribunal | `projects/Auora2.5_DEV/ETHICS_LAYER_v2.5-FINAL_BUNDLE.zip` | 3159 | `5d834848c59d33468ddbc012cd7a227c8fcc9d1ad105b4e6c6fa9a9f2808e142` |
| same | `projects/Auora2.5_DEV/ETHICS_LAYER_v2.5-FINAL_BUNDLE (1).zip` | 5576 | `c3d6c7d13f0e3df23aea0fab207302ad6b619048f0783da19f7c90d63de4d41b` |
| same | `projects/Auora2.5_DEV/ETHICS_LAYER_v2.5-FINAL_BUNDLE_UPDATED.zip` | 6450 | `83887534f1a4915a7f24df6a79eee49a0bf28bb63f3663fa394270f1417429bc` |
| same | `projects/Auora2.5_DEV/ETHICS_LAYER_v2.5-FINAL_BUNDLE_UPDATED_v2.zip` | 7674 | `0a853109c608f0405f4373cc3ef6486f772fbe470b4b555759b3580fb1e8cc73` |
| watson | `projects/Auora2.5_DEV/ETHICS_BUNDLE_v2.5-rc_with_Watson.zip` | 10222 | `ff913393aa671588b9f4d29b8a22998f768aa35ee43cf858085d69abb41c4f66` |
| moriarty | `projects/Aurora_Project_Cloudhub_Deploy/MORIARTY_Operational_Pack_v1.zip` | 5450 | `088dd5e842412085b502c87ff48fb1293f928ece98f407858c15d94768f81415` |
| shadowfax | `archives/session_archives/Au_Archive_45_49/SRB_SHADOWFAX_Stillness_v1.0.zip` | 7595909 | `6c97167ed6b9c2339b63428cdd06ac5f507e7c87ce347bb0631d0484b87eb26d` (matches the custody record) |
| shadowfax | `archives/session_archives/Au_Archive_45_49/SRB_SHADOWFAX_Stillness_v1.0 2.zip` | 8945594 | `08267e4dbfc2f6008c9a5668f5b47b3d8fe21de29061feaf1073eeb59372ef3d` (a larger variant) |

## Retrieval steps (on the machine that holds the workspace)

```bash
cd <local ORIONCORE workspace root>
shasum -a 256 "projects/Auora2.5_DEV/ETHICS_LAYER_v2.5-FINAL_BUNDLE.zip"
unzip -l "projects/Auora2.5_DEV/ETHICS_LAYER_v2.5-FINAL_BUNDLE.zip"
unzip -p "projects/Auora2.5_DEV/ETHICS_LAYER_v2.5-FINAL_BUNDLE.zip" Sherlock_Protocol_v1.1.json | shasum -a 256
```

Repeat for each package and internal file in the tables. For SHADOWFAX, list
the archive and record which entry, if any, is the protocol file; the
inventory shows governance and anchor manifests rather than a file named for
the protocol.

## What each result updates

- A package whose hash matches the table fills `source_package_name` and
  `source_package_sha256` in that protocol's custody record.
- An internal file whose hash matches the expected value fills
  `internal_file_path`, `internal_file_sha256`, `verification_date` and
  `reviewer_or_agent_surface`.
- A mismatch is recorded as a blocker, not silently corrected.
- Promotion still needs every other gate in the manifest's `wiring_gate`.

## Other open evidence in #1233

- **Gate-001B:** a signed scope and independently attributable external
  assessment evidence. These come from a real external engagement; no
  repository record can stand in for them.
- **Scan dispositions:** disposition evidence for the historical
  remediation plan in `docs/security/SECURITY_REMEDIATION_PLAN.md`.
- **ORD-3 identity:** resolved on 2026-12-22, see
  [`ORD3_SHADOWFAX_IDENTITY_DECISION.md`](../../security/ORD3_SHADOWFAX_IDENTITY_DECISION.md).
