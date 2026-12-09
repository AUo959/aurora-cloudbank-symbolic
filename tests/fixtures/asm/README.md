# ASM schema mirror

`aurora_epistemic_trace_v2.schema.json` is a byte-for-byte copy of
`catalog/schemas/aurora_epistemic_trace_v2.schema.json` in
AUo959/Aurora_ORIONCORE_Directory_Main, last changed there in `5c663fc46f37d87ddc8a15213a02e5d8cb7047b9`
(ASM contract v0.2). The root repo is the authority; this copy only lets
`tests/test_qgia_asm_trace.py` validate the QSFE export in CI.

`tests/test_qgia_asm_trace.py` pins the file's SHA-256. When the root schema
changes, copy it again and update the pinned hash in the same PR.
