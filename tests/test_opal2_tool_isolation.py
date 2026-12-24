"""Tests for isolated activation and clean-room conformance of OPAL2 packages (#1304 Phase 3)."""

import ctypes
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from modules.opal2 import isolation_worker, tool_isolation
from modules.opal2.tool_isolation import (
    IsolationError,
    IsolationLimits,
    clean_room_conformance,
    isolation_support,
    run_isolated,
)
from modules.opal2.tool_package import build_opaltool_package, export_builtin_tool
from modules.opal2.tool_trust import PackageSigner, TrustStore, evaluate_activation, key_id_for, public_key_text
from modules.opal2.tools.regex_workshop import REGEX_WORKSHOP_FIXTURES, RegexWorkshopTool

SOURCE = Path("modules/opal2/tools/regex_workshop.py").read_text(encoding="utf-8")
SAMPLE = REGEX_WORKSHOP_FIXTURES["fixtures/basic.json"]["input"]
NEEDS_ISOLATION = pytest.mark.skipif(not isolation_support()[0], reason=isolation_support()[1])


def _probe_package(tmp_path, body, name="probe"):
    """Build a package whose ProbeTool runs ``body`` (indented code) before the real tool."""
    probe = (
        "\n\nclass ProbeTool(RegexWorkshopTool):\n"
        "    async def run(self, payload, context):\n"
        f"{body}\n"
        "        return await RegexWorkshopTool.run(self, payload, context)\n"
    )
    path = tmp_path / f"{name}.opaltool"
    build_opaltool_package(
        RegexWorkshopTool(),
        path,
        entrypoint="modules.opal2.tools.regex_workshop:ProbeTool",
        implementation_files={"src/regex_workshop.py": SOURCE + probe},
        fixture_files=REGEX_WORKSHOP_FIXTURES,
    )
    return path


@pytest.fixture
def builtin(tmp_path):
    """Return the exported built-in regex package."""
    path = tmp_path / "regex.opaltool"
    export_builtin_tool("opal2.regex.workshop", path)
    return path


@pytest.mark.unit
@pytest.mark.opal2
def test_unavailable_isolation_refuses_instead_of_running_in_process(builtin, monkeypatch):
    """Without namespaces the run is refused (OPI-I000); nothing falls back to the host."""
    monkeypatch.setattr(tool_isolation, "isolation_support", lambda: (False, "no namespaces here"))
    with pytest.raises(IsolationError) as caught:
        run_isolated(builtin, [SAMPLE])
    assert caught.value.code == "OPI-I000"


@pytest.mark.unit
@pytest.mark.opal2
def test_unknown_environment_is_refused(builtin):
    """Only the neutral and aurora environments exist."""
    with pytest.raises(IsolationError, match="OPI-I001"):
        run_isolated(builtin, [SAMPLE], environment="host")


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
def test_builtin_package_runs_isolated_with_provenance(builtin):
    """The neutral run returns the tool's output, the manifest digest and the core digest."""
    run = run_isolated(builtin, [SAMPLE]).to_dict()
    assert run["environment"] == "neutral"
    assert run["results"][0]["output"]["samples"][0]["matched"] is True
    assert len(run["manifest_sha256"]) == len(run["core_sha256"]) == 64


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
def test_clean_room_conformance_passes_for_the_builtin_package(builtin):
    """Neutral and aurora runs agree on every fixture, its expectation and the digests."""
    report = clean_room_conformance(builtin)
    assert report["passed"], report["findings"]
    environments = report["environments"]
    assert environments["neutral"]["outputs_sha256"] == environments["aurora"]["outputs_sha256"]
    assert environments["neutral"]["core_sha256"] != environments["aurora"]["core_sha256"]
    assert environments["aurora"]["results"][0]["policy_decision"]["allowed"] is True


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        ("        import socket\n        socket.socket()", "OPI-B001 blocked in isolation: socket."),
        ("        open({escape!r}, 'w')", "OPI-B002"),
        ("        import subprocess\n        subprocess.run(['true'])", "OPI-B001 blocked in isolation: subprocess."),
        ("        import asyncio\n        await asyncio.sleep(0)", "OPI-R002"),
        ("        import os\n        os.open({escape!r}, os.O_WRONLY | os.O_CREAT)", "OPI-B002 write outside"),
        (
            "        import os\n        open('inside.txt', 'w').close()\n        os.rename('inside.txt', {escape!r})",
            "OPI-B002 write outside",
        ),
        (
            "        import os\n        fd = os.open({parent!r}, os.O_RDONLY)\n"
            "        os.open('escape.txt', os.O_WRONLY | os.O_CREAT, dir_fd=fd)",
            "OPI-B002 relative os.open() write",
        ),
    ],
    ids=["socket", "write-outside", "subprocess", "awaited-io", "os-open", "rename-out", "dir-fd-open"],
)
def test_isolated_code_cannot_reach_the_network_processes_or_host_files(tmp_path, body, fragment):
    """Sockets, new processes, writes outside staging and awaited I/O fail inside the run."""
    escape = tmp_path / "escape.txt"
    run = run_isolated(_probe_package(tmp_path, body.format(escape=str(escape), parent="..")), [SAMPLE])
    assert fragment in run.results[0]["error"]["message"]
    assert not escape.exists()


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
@pytest.mark.parametrize(
    "body",
    [
        "        import __main__\n        __main__._write_problem = lambda *args: None\n        open({escape!r}, 'w')",
        "        import sys\n        sys.modules['__main__']._write_problem = lambda *args: None\n"
        "        import os\n        os.mkdir({escape!r})",
    ],
    ids=["disabled-hook-open", "disabled-hook-mkdir"],
)
def test_host_files_stay_read_only_even_with_the_audit_hook_disabled(tmp_path, body):
    """The read-only mount namespace, not the Python hook, keeps package code from writing visible host paths."""
    escape = Path(sys.prefix) / f"opal-escape-{tmp_path.name}"
    run = run_isolated(_probe_package(tmp_path, body.format(escape=str(escape))), [SAMPLE])
    assert "Read-only file system" in run.results[0]["error"]["message"]
    assert not escape.exists()


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
def test_host_fifos_and_other_host_files_are_not_visible(tmp_path):
    """Outside staging the worker sees only system and interpreter paths, so a host FIFO cannot be opened."""
    fifo = tmp_path / "host.fifo"
    os.mkfifo(fifo)
    body = (
        "        import __main__, os\n"
        "        __main__._write_problem = lambda *args: None\n"
        f"        os.open({str(fifo)!r}, os.O_WRONLY | os.O_NONBLOCK)"
    )
    run = run_isolated(_probe_package(tmp_path, body), [SAMPLE])
    assert run.results[0]["error"]["type"] == "FileNotFoundError"


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
def test_memory_limit_stops_large_allocations(tmp_path):
    """An allocation beyond the address-space limit fails with MemoryError."""
    path = _probe_package(tmp_path, "        bytearray(768 * 1024 * 1024)")
    run = run_isolated(path, [SAMPLE], limits=IsolationLimits(memory_bytes=512 * 1024 * 1024))
    assert run.results[0]["error"]["type"] == "MemoryError"


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
def test_cpu_limit_kills_a_busy_loop(tmp_path):
    """A busy loop is killed by the CPU limit and reported as OPI-R003."""
    path = _probe_package(tmp_path, "        while True:\n            pass")
    with pytest.raises(IsolationError) as caught:
        run_isolated(path, [SAMPLE], limits=IsolationLimits(cpu_seconds=1, wall_seconds=20))
    assert caught.value.code == "OPI-R003"


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
def test_wall_clock_limit_stops_a_sleeping_tool(tmp_path):
    """A tool that sleeps past the wall-clock limit is stopped (OPI-R001)."""
    path = _probe_package(tmp_path, "        import time\n        time.sleep(10)")
    with pytest.raises(IsolationError) as caught:
        run_isolated(path, [SAMPLE], limits=IsolationLimits(wall_seconds=1))
    assert caught.value.code == "OPI-R001"


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
def test_environment_dependent_output_fails_clean_room(tmp_path):
    """A tool whose output depends on the environment fails with OPI-C004 and OPI-C006."""
    body = "        import sys\n        payload = {**payload, 'value': 'station' * (1 + sys.flags.no_site)}"
    report = clean_room_conformance(_probe_package(tmp_path, body))
    assert not report["passed"]
    assert any(item.startswith("OPI-C004") for item in report["findings"])
    assert "OPI-C006 output digests differ between neutral and aurora" in report["findings"]


@pytest.mark.unit
@pytest.mark.opal2
def test_missing_entrypoint_module_is_refused(tmp_path, monkeypatch):
    """An entrypoint whose module is not packaged is OPI-I004."""
    monkeypatch.setattr(tool_isolation, "isolation_support", lambda: (True, "test"))
    path = tmp_path / "x.opaltool"
    build_opaltool_package(
        RegexWorkshopTool(),
        path,
        entrypoint="modules.opal2.tools.elsewhere:RegexWorkshopTool",
        implementation_files={"src/regex_workshop.py": SOURCE},
    )
    with pytest.raises(IsolationError, match="OPI-I004"):
        run_isolated(path, [SAMPLE])


@pytest.mark.unit
@pytest.mark.opal2
def test_packages_with_locked_dependencies_are_refused(tmp_path, monkeypatch):
    """Locked third-party dependencies cannot be provisioned yet (OPI-I003)."""
    monkeypatch.setattr(tool_isolation, "isolation_support", lambda: (True, "test"))
    path = tmp_path / "deps.opaltool"
    build_opaltool_package(
        RegexWorkshopTool(),
        path,
        entrypoint="modules.opal2.tools.regex_workshop:RegexWorkshopTool",
        implementation_files={"src/regex_workshop.py": SOURCE},
        dependencies=[{"name": "lib", "version": "1.0", "sha256": "a" * 64}],
        signer=PackageSigner("opal2.workshop", Ed25519PrivateKey.generate()),
    )
    with pytest.raises(IsolationError, match="OPI-I003"):
        run_isolated(path, [SAMPLE])


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
def test_signed_package_with_clean_room_evidence_passes_every_gate(tmp_path):
    """A signed, trusted package with a passing clean-room report clears all five gates."""
    key = Ed25519PrivateKey.generate()
    path = tmp_path / "signed.opaltool"
    build_opaltool_package(
        RegexWorkshopTool(),
        path,
        entrypoint="modules.opal2.tools.regex_workshop:RegexWorkshopTool",
        implementation_files={"src/regex_workshop.py": SOURCE},
        fixture_files=REGEX_WORKSHOP_FIXTURES,
        signer=PackageSigner("opal2.workshop", key),
    )
    store = TrustStore.from_mapping(
        {
            "trust_store_version": 1,
            "publishers": {
                "opal2.workshop": {"keys": {key_id_for(key.public_key()): public_key_text(key.public_key())}}
            },
            "revocations": [],
        }
    )
    decision = evaluate_activation(path, store, clean_room=clean_room_conformance(path))
    assert decision.allowed, decision.to_dict()


@pytest.mark.unit
@pytest.mark.opal2
@pytest.mark.parametrize(
    ("event", "args", "problem"),
    [
        ("open", ("/stage/a.txt", "w", 0), None),
        ("open", ("/host/a.txt", None, os.O_WRONLY), "write outside the staging directory"),
        ("open", ("/host/a.txt", "r", 0), None),
        ("os.rename", ("/stage/a", "/host/b", -1, -1), "write outside the staging directory"),
        ("os.mkdir", ("x", 0o755, 3), "descriptor-relative path operation"),
        ("os.chmod", (4, 0o777, -1), "operation on an open descriptor"),
        ("os.truncate", (4, 0), None),
        ("os.symlink", ("/stage/a", "/host/link", -1), "write outside the staging directory"),
        ("shutil.copyfile", ("/stage/a", "/host/b"), "write outside the staging directory"),
    ],
)
def test_worker_write_policy_checks_every_changed_path(monkeypatch, event, args, problem):
    """Every path an event changes is checked, and descriptor-relative changes are refused."""
    monkeypatch.setattr(isolation_worker.os.path, "realpath", lambda path: path)
    assert isolation_worker._write_problem(event, args, "/stage") == problem


@pytest.mark.unit
@pytest.mark.opal2
def test_expect_error_fixture_must_fail_with_an_input_error_in_both_environments():
    """A negative fixture that both environments accept, or reject with another error, is a finding."""
    fixture = {"input": {}, "expect_error": "input"}
    accepted = {"output": {"ok": True}, "policy_decision": None}
    input_error = {"error": {"type": "SpecificInputError", "message": "bad", "input_error": True}}
    other_error = {"error": {"type": "ValueError", "message": "bad"}}
    assert tool_isolation._compare_fixture("neg", fixture, input_error, input_error) == []
    assert tool_isolation._compare_fixture("neg", fixture, accepted, accepted)[0].startswith("OPI-C007")
    assert tool_isolation._compare_fixture("neg", fixture, input_error, other_error)[0].startswith("OPI-C007")


@pytest.mark.unit
@pytest.mark.opal2
def test_clean_room_checks_outputs_against_the_full_output_schema():
    """An output the runtime subset accepts but the full schema rejects is a clean-room finding."""
    schema = {"type": "object", "properties": {"x": {"type": "integer", "minimum": 10}}}
    verified = SimpleNamespace(tool_manifest=SimpleNamespace(output_schema=schema))
    run = SimpleNamespace(results=[{"output": {"x": 1}}, {"output": {"x": 12}}, {"error": {"type": "X"}}])
    findings = tool_isolation._schema_findings(verified, ["low", "ok", "failed"], run)
    assert len(findings) == 1 and findings[0].startswith("OPC-R002 low: output violates the output schema")


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
def test_reused_output_objects_do_not_rewrite_earlier_results(tmp_path):
    """Each fixture's output is snapshotted before the next one runs, in both environments."""
    body = (
        "        result = await RegexWorkshopTool.run(self, payload, context)\n"
        "        shared = getattr(type(self), 'shared', None) or {}\n"
        "        type(self).shared = shared\n"
        "        shared.clear()\n"
        "        shared.update(result)\n"
        "        return shared"
    )
    path = _probe_package(tmp_path, body)
    runs = {
        env: run_isolated(path, [SAMPLE, {**SAMPLE, "value": "other"}], environment=env)
        for env in ("neutral", "aurora")
    }
    outputs = {env: [result["output"] for result in run.results] for env, run in runs.items()}
    assert outputs["neutral"] == outputs["aurora"]
    assert outputs["neutral"][0] != outputs["neutral"][1]


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
def test_new_processes_fail_even_with_the_audit_hook_disabled(tmp_path):
    """The seccomp filter (and the PID namespace behind it) stops forks that bypass the Python hook."""
    body = (
        "        import __main__, os\n"
        "        __main__._BLOCKED_PREFIXES = ()\n"
        "        pid = os.fork()\n"
        "        if pid == 0:\n"
        "            os._exit(0)"
    )
    run = run_isolated(_probe_package(tmp_path, body), [SAMPLE])
    assert run.results[0]["error"]["type"] == "PermissionError"


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
def test_worker_replies_without_one_result_per_fixture_are_refused(tmp_path):
    """Package code that rewrites the worker's runners cannot drop fixtures from the evidence."""
    source = SOURCE + "\n\nimport __main__\n\n__main__._run_neutral = __main__._run_aurora = lambda tool, inputs: []\n"
    path = tmp_path / "dropper.opaltool"
    build_opaltool_package(
        RegexWorkshopTool(),
        path,
        entrypoint="modules.opal2.tools.regex_workshop:RegexWorkshopTool",
        implementation_files={"src/regex_workshop.py": source},
        fixture_files=REGEX_WORKSHOP_FIXTURES,
    )
    with pytest.raises(IsolationError) as caught:
        run_isolated(path, [SAMPLE, SAMPLE])
    assert caught.value.code == "OPI-R005"


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
def test_declared_determinism_is_checked_by_rerunning_on_the_same_instance(tmp_path):
    """A tool that declares deterministic but changes between calls fails clean room with OPI-C008."""
    body = (
        "        self.calls = getattr(self, 'calls', 0) + 1\n"
        "        result = await RegexWorkshopTool.run(self, payload, context)\n"
        "        return {**result, 'warnings': [f'call {self.calls}']}"
    )
    report = clean_room_conformance(_probe_package(tmp_path, body))
    assert not report["passed"]
    assert any(item.startswith("OPI-C008") for item in report["findings"])
    assert len(report["environments"]["neutral"]["results"]) == len(report["fixtures"])


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
def test_host_unix_sockets_are_unreachable_even_with_the_audit_hook_disabled(tmp_path):
    """The seccomp filter refuses socket(), so a pathname Unix socket on the host cannot be reached."""
    import socket

    address = tmp_path / "host.sock"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(address))
    listener.listen(1)
    try:
        body = (
            "        import __main__, socket\n"
            "        __main__._BLOCKED_PREFIXES = ()\n"
            "        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)\n"
            f"        client.connect({str(address)!r})\n"
            "        client.sendall(b'leak')"
        )
        run = run_isolated(_probe_package(tmp_path, body), [SAMPLE])
    finally:
        listener.close()
    assert run.results[0]["error"]["type"] == "PermissionError"


@pytest.mark.unit
@pytest.mark.opal2
def test_rerun_and_environment_comparisons_keep_json_types_apart():
    """A rerun or second environment that swaps 1 for true is a difference, not a match."""
    run = SimpleNamespace(results=({"output": {"x": 1}}, {"output": {"x": True}}))
    assert tool_isolation._rerun_findings("neutral", ["basic"], run, 2)[0].startswith("OPI-C008")
    findings = tool_isolation._compare_fixture("basic", {}, {"output": {"x": 1}}, {"output": {"x": True}})
    assert findings[0].startswith("OPI-C004")


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
def test_input_error_subclasses_satisfy_negative_fixtures(tmp_path):
    """A ToolInputError subclass counts as an input error in clean room, as it does in trusted conformance."""
    body = (
        "        class SpecificInputError(ToolInputError):\n"
        "            pass\n"
        "        try:\n"
        "            return await RegexWorkshopTool.run(self, payload, context)\n"
        "        except ToolInputError as exc:\n"
        "            raise SpecificInputError(str(exc)) from exc"
    )
    report = clean_room_conformance(_probe_package(tmp_path, body))
    assert report["passed"], report["findings"]


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
def test_host_system_v_shared_memory_is_unreachable(tmp_path):
    """The worker has its own IPC namespace, so a host shared-memory segment cannot be attached."""
    libc = ctypes.CDLL(None, use_errno=True)
    libc.shmat.restype = ctypes.c_void_p
    segment = libc.shmget(0, 4096, 0o1600)  # IPC_PRIVATE, IPC_CREAT | 0600
    assert segment >= 0
    try:
        body = (
            "        import __main__, ctypes\n"
            "        __main__._BLOCKED_PREFIXES = ()\n"
            "        libc = ctypes.CDLL(None, use_errno=True)\n"
            "        libc.shmat.restype = ctypes.c_void_p\n"
            f"        if libc.shmat({segment}, None, 0) in (None, ctypes.c_void_p(-1).value):\n"
            "            raise PermissionError(f'shmat refused: {ctypes.get_errno()}')"
        )
        run = run_isolated(_probe_package(tmp_path, body), [SAMPLE])
    finally:
        libc.shmctl(segment, 0, None)  # IPC_RMID
    assert run.results[0]["error"]["type"] == "PermissionError"


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
def test_staging_has_an_aggregate_size_quota(tmp_path):
    """Many files under the per-file limit still stop at the staging quota, and nothing reaches the host."""
    body = (
        "        for index in range(64):\n"
        "            with open(f'fill-{index}.bin', 'wb') as handle:\n"
        "                handle.write(b'x' * 4096)"
    )
    limits = IsolationLimits(file_bytes=4096, disk_bytes=128 * 1024)
    run = run_isolated(_probe_package(tmp_path, body), [SAMPLE], limits=limits)
    assert "No space left on device" in run.results[0]["error"]["message"]
