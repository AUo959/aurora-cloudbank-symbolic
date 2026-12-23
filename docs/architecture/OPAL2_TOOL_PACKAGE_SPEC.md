# OPAL2 Tool Package Specification

**Format:** `.opaltool`

**Specification version:** `0.1`

**Activation status:** inspect-only

## Purpose

An `.opaltool` file is the portable transport artifact produced by the OPAL2
foundry. Version 0.1 proves deterministic export, schema carriage, bounded
inspection, and content-integrity verification. It does not grant execution
trust and it is not a remote plugin installer.

## Archive layout

The artifact is a reproducible ZIP archive with sorted members, fixed metadata,
and canonical JSON:

```text
opaltool.json
schemas/input.schema.json
schemas/output.schema.json
src/<implementation files>
fixtures/<optional conformance fixtures>
```

`opaltool.json` declares:

- format and specification version;
- the complete portable `ToolManifest`;
- the descriptive `module:object` entrypoint;
- the required OPAL2 core API;
- activation state;
- SHA-256 and byte length for every payload member.

The archive SHA-256 returned by the verifier is a transport receipt. File
digests detect corruption or mutation, but they do not prove publisher
identity: an attacker capable of replacing a package can replace unsigned
digests too.

## Safety boundary

The version 0.1 verifier:

- never extracts package members;
- never imports or executes implementation code;
- rejects absolute paths, traversal, backslashes, duplicate members, and
  symlinks;
- enforces file-count and uncompressed-size limits;
- rejects undeclared members and missing payloads;
- verifies every declared SHA-256 and schema copy;
- requires `activation: inspect-only`.

Package activation remains deferred until OPAL2 has publisher signatures,
dependency and SBOM policy, isolated workers, capability limits, and clean-room
conformance. The legacy dynamic plugin loader is not an activation mechanism
for `.opaltool` files.

## Reference export

The first package-enabled tool is `opal2.regex.workshop`:

```python
from modules.opal2.tool_package import export_builtin_tool

receipt = export_builtin_tool(
    "opal2.regex.workshop",
    "/tmp/opal2-regex-workshop.opaltool",
)
print(receipt.to_dict())
```

The same artifact can be verified without loading its source:

```python
from modules.opal2.tool_package import verify_opaltool_package

receipt = verify_opaltool_package("/tmp/opal2-regex-workshop.opaltool")
assert receipt.package_manifest["activation"] == "inspect-only"
```

## Conformance fixtures and harness

A package's `fixtures/*.json` members are conformance fixtures. Each is a JSON
object with an `input` object and either an `expected` object (a subset of the
output that must match) or `expect_error` set to `"input"` (the input must be
rejected). `modules/opal2/tool_conformance.py` checks them against the full
JSON Schema (Draft 2020-12, via `jsonschema`), not only the runtime subset:

| Code | Meaning |
| --- | --- |
| `OPC-S000`-`S003` | `jsonschema` missing, a manifest schema is not valid JSON Schema, or its references fall outside 0.1 (see below) |
| `OPC-F000` | no fixtures (a tool with no fixtures does not pass) |
| `OPC-F001`-`F006` | malformed fixture, input that breaks the schema, undeclared expectation, or a wrong `expect_error` claim |
| `OPC-R001`-`R005` | run-time failures: error, output outside the schema, expectation mismatch, nondeterminism |
| `OPC-V001` | the runtime validator accepts input the full schema rejects (a validator gap) |

Schemas in 0.1 are single self-contained documents: no `$id` below the root,
no `$dynamicRef`, and every `$ref` must resolve against the root. External
references are never fetched, `$ref`-shaped data under `const`, `enum`,
`default` or `examples` is data, and a reference that fails during validation
is always `OPC-S003`, never an accepted input error.

`check_package(path)` is static: it reads fixtures through
`read_opaltool_fixtures` without extracting or importing anything, and its
report says `executed: false`. `run_conformance(tool, fixtures)` runs a trusted,
registered tool against its fixtures and reruns deterministic tools to compare
outputs. From the shell:

```bash
python -m modules.opal2.tool_conformance                # built-in tools
python -m modules.opal2.tool_conformance tool.opaltool  # static package check
```

New tools start from `python -m modules.opal2.tool_scaffold <tool_id> <name>
<directory>`, which writes a tool module and two fixtures that pass the
harness as generated and refuses to overwrite an existing path. The scaffold
registers, packages and activates nothing.

## Policy profiles and adapters

`policy_profiles` in a manifest stays a list of names: the neutral contract has
no platform fields. A host gates a profile by passing an adapter to
`ToolRegistry(..., policy_adapters=...)` (`modules/opal2/tool_policy.py`
defines the `PolicyAdapter` interface and `PolicyDecision`). When a run names a
gated profile, the adapter decides after input validation and before the tool
runs; a refusal raises `ToolPolicyError` (HTTP 403 with the decision record),
and an allowed run carries the decision and its SHA-256 digest in
`provenance.policy_decision`. Runs without a profile, or with an ungated one,
behave as before and record `policy_decision: null`.

The first adapter is `modules/opal2/adapters/aurora_policy.py` for the
`aurora` profile: it refuses payloads in which `modules.data_guardian` finds
personal data (confidence ≥ 0.8), naming the type and JSON path but never the
value (`AUR-P001 email at $.samples[0].text`). It imports Aurora code lazily and
fails closed (`AUR-P000`) if the detector is unavailable. A test checks that no
neutral core module imports the adapters package or Aurora runtime modules.

## Deferred version 1.0 requirements

Before the format can be called installable or generally trustworthy, version
1.0 must add:

1. publisher identity and an asymmetric signature envelope;
2. dependency lock and SBOM members;
3. fixture digests and a conformance result contract;
4. a neutral OPAL2 core distribution;
5. isolated activation with CPU, memory, time, network, and filesystem limits;
6. revocation and registry provenance.
