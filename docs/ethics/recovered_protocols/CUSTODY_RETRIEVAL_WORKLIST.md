# Recovered Protocol Custody Retrieval Worklist

**Tracking:** #1233 (ethics documentation follow-ups) and #1361 (SHADOWFAX)  
**Updated:** 2027-01-02  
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

## Results, 2027-01-02

A read-only session on the machine that holds the workspace ran the retrieval steps above: hashes and archive listings only, nothing extracted or committed, and `git status` unchanged before and after.

**Packages:** all eight are present, and every size and SHA-256 matches the table above.

**Internal files:** none of the four matches its expected hash, so no custody record is filled and each mismatch is recorded as a blocker in the manifest.

| Protocol | Where found | Bytes | SHA-256 found | Expected |
| --- | --- | --- | --- | --- |
| sherlock | `Sherlock_Protocol_v1.1.json` in FINAL_BUNDLE.zip and FINAL_BUNDLE (1).zip | 80 | `e53fe1e27ac5cce5e314fe24daf4a7591dc46c33556bf0898722551f05f6f086` | `1c40e15f…` |
| watson | `Watson_Protocol_v1.json`, same two bundles | 76 | `29a1f4ab97d954b6967ce4b88bf7283689b6a03791b95c2a816bbe8ee589f6c7` | `434dab79…` |
| moriarty | `Moriarty_Protocol_v1.json`, same two bundles | 78 | `d40f6e71f5e940e5151f719c1e02692de603fd3f9dce40d115b5e7264b238adf` | `ec05e2c7…` |
| tribunal | `Tribunal_Spec_v1.json`, same two bundles | 74 | `650532cdb41ebd96e4219b0ae778c8dcf3fa93ea207c777a14fcad847247cebd` | `b59dafe3…` |

The four files are 74 to 80 bytes and may be placeholder stubs; their contents were not read.
FINAL_BUNDLE_UPDATED.zip and FINAL_BUNDLE_UPDATED_v2.zip hold none of the four (only PDFs, plus an index page in v2).

Uppercase versions elsewhere, also not matching:

| File | Package | Bytes | SHA-256 |
| --- | --- | --- | --- |
| `SHERLOCK_PROTOCOL_v1.json` (v1, not v1.1) | rc_with_Watson | 1394 | `8c6e685f90f4c29e45743b230e8691b1b03847b5f6e28d8feeff59ad06176fde` |
| `WATSON_PROTOCOL_v1.json` | rc_with_Watson | 1401 | `d42f29adee35634cc3aecb65ba6e38b6f5ae58c0e0a853c53b07a8f1a53f1b83` |
| `MORIARTY_PROTOCOL_v1.json` | rc_with_Watson and MORIARTY_Operational_Pack_v1 | 1998 | `02da50cab457542bc9f071b3792fe0913d7410055ae7a03114ed47a7fb8064e3` (already ruled out above) |
| `TRIBUNAL_SPEC_v1.json` | rc_with_Watson | 1386 | `a30a52cb23d65eba448eb9ad49aeeee8407121108e3dd57c700ba5c88ec65ca5` |

**SHADOWFAX:** both zips list the same 11 entries, all dated 2025-04-09 03:28: the Master Knowledge Core v2.2.6b (cleaned), `staff_registry_bundle.json`, `tools_and_symbolic_index.json`, the Symbolic Anchor Map v2.2.6 (patched), `manifest_20250406_050305.json`, the ToolRegistry update v2.2.6, the Continuity Seal v2.2.5, and the boot manifest, module manifest, safety lock and readable digital key. The larger variant also holds `Aurora_Framework_Adaptive_Symbolic_Architecture_R.pdf`. No entry is named for SHADOWFAX. The only SHADOWFAX-named file is `SHADOWFAX_Activation_Playbook.md` (916 bytes) in MORIARTY_Operational_Pack_v1.zip, and it is not attributed as the protocol file.

**What this leaves:** the expected internal files listed in `ETHICS_LAYER_v2.5_CHECKSUMS.txt` are not in any known package. Either another package holds them, or the checksum list describes files that were never bundled. Finding that out comes before any custody record can be filled.

## Other open evidence in #1233

- **Gate-001B:** a signed scope and independently attributable external
  assessment evidence. These come from a real external engagement; no
  repository record can stand in for them.
- **Scan dispositions:** disposition evidence for the historical
  remediation plan in `docs/security/SECURITY_REMEDIATION_PLAN.md`.
- **ORD-3 identity:** resolved on 2026-12-22, see
  [`ORD3_SHADOWFAX_IDENTITY_DECISION.md`](../../security/ORD3_SHADOWFAX_IDENTITY_DECISION.md).
