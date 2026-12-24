# OPAL2 Tool Package Specification

**Format:** `.opaltool`

**Specification versions:** `0.1` (unsigned) and `0.2` (signed)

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

## Signed packages (spec 0.2)

`build_opaltool_package(..., signer=PackageSigner(publisher_id, ed25519_key),
dependencies=[...])` writes a 0.2 package. On top of the 0.1 layout it adds:

```text
lock/dependencies.json   # declared, digest-covered
sbom/bom.cdx.json        # declared, digest-covered
signature.json           # not in integrity: it signs opaltool.json
```

- **Publisher identity.** `opaltool.json` gains `publisher: {publisher_id,
  key_id, algorithm: "ed25519"}`. The key id is `ed25519:` plus the SHA-256 of
  the raw public key.
- **Signature.** `signature.json` holds an Ed25519 signature over
  `opal2.opaltool.signature.v1\n` followed by the exact `opaltool.json` bytes,
  plus the manifest's SHA-256. The manifest already lists the SHA-256 of every
  other member, so one signature covers the whole package. Ed25519 is
  deterministic, so the same key and inputs give the same archive.
- **Dependency lock.** Every third-party dependency is pinned to one exact
  version (no ranges or wildcards) and the SHA-256 of its distribution file,
  with PEP 503 names, no duplicates, sorted by name, and at most 64 entries.
  An unsigned package cannot carry dependencies.
- **SBOM.** A deterministic CycloneDX 1.5 document (no timestamp or serial
  number) whose metadata component is the tool and whose components are
  exactly the locked dependencies, each with a `pkg:pypi` purl and one SHA-256.
  The structural verifier rejects a lock and SBOM that disagree.

`modules/opal2/tool_supply_chain.py` holds the lock and SBOM policy. It only
reads JSON and never resolves, downloads or installs anything.

### Trust store and revocation

Trust never comes from the package. `modules/opal2/tool_trust.py` checks a
package against a host `TrustStore`:

```json
{
  "trust_store_version": 1,
  "publishers": {"opal2.workshop": {"keys": {"ed25519:<hex>": "<base64 raw public key>"}}},
  "revocations": [
    {"key_id": "ed25519:<hex>", "publisher_id": "opal2.workshop",
     "revoked_at": "2026-12-24T00:00:00Z", "reason": "key exposed", "recorded_by": "opal2-registry"}
  ]
}
```

A revoked key is refused for every package, because a package carries no
trusted signing time. `verify_package_trust(path, store)` returns a report with
the archive, manifest and trust-store SHA-256 digests, the publisher and key,
and for a revoked key the revocation record, so each verdict can be traced to
the revocation state it used.

| Code | Meaning |
| --- | --- |
| `OPT-T000` | package failed structural verification |
| `OPT-T001` | package is unsigned (spec 0.1) |
| `OPT-T002` | signature envelope is malformed |
| `OPT-T003` | envelope publisher or key differs from the manifest |
| `OPT-T004` | publisher is not in the trust store |
| `OPT-T005` | key is not trusted for this publisher |
| `OPT-T006` | key is revoked |
| `OPT-T007` | envelope covers a different manifest |
| `OPT-T008` | signature does not verify |

### Isolated activation

`modules/opal2/tool_isolation.py` runs a verified package's code in a child
process, never in the host:

- new user, network, IPC, mount and PID namespaces (`unshare --user
  --map-root-user --net --ipc --mount --pid --fork --kill-child`), so the child has
  no reachable network interface and nothing it starts can outlive it;
- a read-only host filesystem: before anything else (while it is still
  single-threaded) the worker bind-mounts the staging directory, remounts every
  other mount except `/proc` read-only, then pivots into a fresh root that
  holds only a copy of the staging directory on a size-limited tmpfs
  (writable, at most `disk_bytes` and a matching inode count), the system library and
  interpreter paths (`/usr`, `/lib*`, `sys.prefix`, `sys.path`, read-only) and
  `/dev/null`, `/dev/zero`, `/dev/random`, `/dev/urandom`. Other host files,
  including FIFOs and pathname sockets, and `/proc` are not visible at all. It
  then enters a nested user and mount namespace, which locks those mounts so
  code in the child cannot change them. If any step fails the run is refused
  (`OPI-I005`);
- `python -I` in a fresh staging directory holding only the package's `src/`
  members, an OPAL2 core and the worker (`isolation_worker.py`), with an empty
  environment and no bytecode writes;
- hard `setrlimit` limits on CPU seconds, address space (`memory_bytes` on
  top of what the trusted runtime has already reserved when the limits are
  set), file size and open files, no core dumps, a staging quota (`disk_bytes`) and a host-enforced
  wall-clock timeout
  (`IsolationLimits`);
- an audit hook that refuses sockets, new processes, `ctypes`, tracing hooks
  and writes outside the staging directory. Every path a file event changes is
  checked (both ends of a rename, link or copy); changes relative to a directory
  descriptor, metadata changes through an open descriptor and relative
  `os.open()` writes are refused, because the hook cannot resolve them. In the
  aurora environment the trusted `modules.opal2` core (and whatever it imports)
  is loaded before the hook is installed. The hook is a policy layer on top of
  the namespaces and limits, not a boundary by itself; the read-only mounts
  and the seccomp filter are what hold when a package disables the hook;
- a seccomp filter, installed with `no_new_privs` before package code is
  imported, that the kernel enforces and the child cannot remove: it refuses new
  processes, `exec`, mounts, namespace changes and `ptrace` (threads are
  allowed), and kills the worker on an unexpected architecture;
- each fixture's output is snapshotted as JSON before the next fixture runs;
- the tool's coroutine is driven without an event loop, so a tool that awaits
  real I/O fails (`OPI-R002`).

`isolation_support()` probes the host by running the worker's filesystem lock
in a scratch directory and checking that it cannot write outside it. If the
host cannot create the namespaces or lock the filesystem, every run is refused
(`OPI-I000`);
nothing falls back to running in-process. Packages with locked third-party
dependencies are refused (`OPI-I003`) until dependencies can be provisioned
into the staging directory.

| Code | Meaning |
| --- | --- |
| `OPI-I000`-`I005` | isolation unavailable, unknown environment, package failed verification, locked dependencies, entrypoint module not packaged, host filesystem could not be locked read-only |
| `OPI-B001`, `B002` | a blocked operation or a write outside staging, reported in a result's error |
| `OPI-R001`-`R005` | wall-clock timeout, awaited I/O, worker killed by a limit with no reply, package failed to load, reply without exactly one well-formed result per input |
| `OPI-C001`-`C008` | clean-room findings (below) |

### Clean-room conformance

`clean_room_conformance(path)` runs the package's fixtures in two isolated
environments:

- **neutral**: `python -I -S` (no site packages) with a copy of the stdlib-only
  `tool_contract.py` as its whole core;
- **aurora**: the repository's `modules.opal2` core, its `ToolRegistry` and the
  Aurora policy adapter, with the `aurora` profile when the tool declares it.

It passes only when the package's schemas and fixtures pass the full JSON
Schema checks of `check_package` (`OPC-*` findings; without `jsonschema` this
fails closed), every isolated output validates against the full output schema
(`OPC-R002`), a tool that declares `deterministic` returns the same result when
each fixture is run again on the same instance (`OPI-C008`), and, for every
fixture, both environments produce the same
output (or, for an `expect_error: input` fixture, both reject it with
`ToolInputError`; anything else is `OPI-C007`), the output meets the fixture's
expectation, both environments report the packaged manifest's SHA-256, and the
SHA-256 of the outputs matches across environments. The report records the
archive, manifest, core and output digests of each environment.

### Activation gate

`evaluate_activation(path, store, clean_room=report)` reports five gates:
`structure` (OPA-G001), `signature` (OPA-G002), `supply_chain` (OPA-G003),
`isolation` (OPA-G004, the host can create the namespaces) and
`clean_room_conformance` (OPA-G005, a passing report for this exact archive).
Activation is allowed only when all five pass, and an allowed package is still
run only through `run_isolated`. The `activation: inspect-only` field in the
package format is unchanged: no package is ever imported into the host.

## Workshop, registry and queue-backed workers

`python -m modules.opal2.workshop` runs the author's loop (#1304, Phase 4):

| Command | What it does |
| --- | --- |
| `scaffold <tool_id> <name> <dir>` | writes a conforming tool module and two fixtures |
| `test <dir>` | runs the conformance harness on the source in process (authoring only) |
| `build <dir> <out> [--key K --publisher P]` | packages the module and `fixtures/`; with a key, a signed spec 0.2 package |
| `test <package>` | `check_package` plus clean-room conformance in both environments |
| `run <package> <inputs.json>` | one isolated run |
| `export <tool_id> <out>` | exports an allowlisted built-in tool |
| `publish <package> --registry R --trust-store T` | clean room, then all five activation gates; stores the package only when every gate passes |
| `enqueue <archive_sha256> <inputs.json> --queue Q` | adds a job for a published package |
| `work --queue Q --registry R --trust-store T [--once]` | claims jobs and runs each in a fresh isolated worker |
| `status <job_id> --queue Q` | job status and result |
| `core-wheel <dir>` | builds the independent `opal2-core` wheel (below) |

`build` and `test <dir>` import the author's own module in process; every
command that takes a package runs tool code only through `run_isolated`.

The artifact registry (`modules/opal2/artifact_registry.py`) is content
addressed: archives live at `blobs/sha256/<digest>.opaltool`, the clean-room
report at `evidence/<digest>/clean_room.json` and one record per tool version at
`index/<tool_id>/<version>.json` with the activation decision. A version is
published once (`OPR-R002` for a different archive), every fetch re-checks the
digest (`OPR-R004`), and storage is a small `Storage` interface;
`DirectoryStorage` works on a local or mounted volume. Codes: `OPR-R001`
activation refused, `OPR-R002` version conflict, `OPR-R003` not found,
`OPR-R004` digest mismatch, `OPR-R005` malformed record or unsafe name.

The worker queue (`modules/opal2/worker_queue.py`) is SQLite with leases:
expired leases are claimed again up to `max_attempts` (`OPQ-Q003`), and a
worker that lost its lease cannot record a result. Before each run the worker
fetches the archive from the registry and re-checks the publisher signature
against the current trust store, so a revoked key stops new runs. Codes:
`OPQ-Q001` not in the registry, `OPQ-Q002` publisher no longer trusted,
`OPQ-Q003` attempts exhausted, `OPQ-Q004` isolated run refused or failed.

### Independent neutral core

The neutral core is `modules/opal2/tool_contract.py`, the same file the clean
room stages for the `neutral` environment. `modules/opal2/core_package.py`
builds it into `opal2_core-0.1.0-py3-none-any.whl` (`import opal2_core`), byte
for byte as `opal2_core/contract.py`, with fixed timestamps so two builds match.
The builder refuses a core with relative imports (`OPK-K001`) or anything
outside the standard library (`OPK-K002`). The test suite runs a tool in a
clean `python -I -S` interpreter that has only the wheel on its path and checks
that nothing from this repository was loaded. The wheel is a build output, not
a second copy, so the core stays in one place. Moving it to its own repository
is an owner decision; the wheel works the same either way.

## Deferred version 1.0 requirements

Before the format can be called installable or generally trustworthy, version
1.0 must add:

1. publisher identity and an asymmetric signature envelope (done in 0.2);
2. dependency lock and SBOM members (done in 0.2);
3. fixture digests and a conformance result contract;
4. a neutral OPAL2 core distribution (the stdlib-only `tool_contract.py` serves
   as the neutral core for isolated runs);
5. isolated activation with CPU, memory, time, network, and filesystem limits
   (done: `tool_isolation.py`);
6. revocation and registry provenance (revocation done in 0.2; registry
   provenance remains).
