"""Isolated activation and clean-room conformance for OPAL2 ``.opaltool`` packages (#1304 Phase 3).

``run_isolated`` runs a verified package's code in a child process and never in
the host. The child:

* starts in new user and network namespaces (``unshare --user --map-root-user
  --net``), so it has no network interface it can reach;
* runs ``python -I`` from a fresh staging directory that holds only the
  package's ``src/`` members, an OPAL2 core and the worker, with an empty
  environment;
* has hard limits on CPU seconds, address space, file size and open files,
  plus a wall-clock timeout enforced by the host;
* refuses sockets, new processes, ``ctypes`` and writes outside the staging
  directory through an audit hook (a policy layer on top of the namespace and
  limits, not a boundary by itself).

Two environments exist. ``neutral`` runs with ``-I -S`` (no site packages) and a
copy of the stdlib-only ``tool_contract.py`` as its whole core. ``aurora`` runs
with the repository's ``modules.opal2`` core, its ``ToolRegistry`` and the
Aurora policy adapter. ``clean_room_conformance`` runs a package's fixtures in
both and passes only when the outputs, the expectations and the manifest
digests all match.

If the host cannot create the namespaces, isolation is unavailable and every
run is refused (``OPI-I000``); nothing falls back to running in-process.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess  # nosec B404 - argv is a fixed list; nothing is passed to a shell
import sys
import tempfile
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

from .tool_conformance import ConformanceFinding, _json_equal, _output_findings, _subset_mismatches, check_package
from .tool_package import ToolPackageError, VerifiedToolPackage, read_opaltool_fixtures, read_verified_members
from .tool_supply_chain import LOCK_PATH

_HERE = Path(__file__).resolve().parent
_REPO_ROOT = _HERE.parent.parent
_UNSHARE = "/usr/bin/unshare"  # util-linux; spelled out in each argv below so it stays static
_NEUTRAL_CORE = _HERE / "tool_contract.py"
_WORKER = _HERE / "isolation_worker.py"
_AURORA_SHIM = b"from modules.opal2.tool_contract import *  # noqa: F401,F403\n"
ENVIRONMENTS = ("neutral", "aurora")


class IsolationError(RuntimeError):
    """Raised when a package cannot be run in isolation; ``code`` names the reason."""

    def __init__(self, code: str, message: str) -> None:
        """Keep the OPI code with the message."""
        super().__init__(f"{code} {message}")
        self.code = code


@dataclass(frozen=True)
class IsolationLimits:
    """Hard limits for one isolated run."""

    cpu_seconds: int = 5
    memory_bytes: int = 1024 * 1024 * 1024
    file_bytes: int = 4 * 1024 * 1024
    open_files: int = 64
    wall_seconds: float = 30.0
    disk_bytes: int = 32 * 1024 * 1024  # total size of the worker's staging directory (a size-limited tmpfs)

    def to_dict(self) -> dict[str, Any]:
        """Return the limits as JSON-compatible data."""
        return {
            "cpu_seconds": self.cpu_seconds,
            "memory_bytes": self.memory_bytes,
            "file_bytes": self.file_bytes,
            "open_files": self.open_files,
            "wall_seconds": self.wall_seconds,
            "disk_bytes": self.disk_bytes,
        }


@dataclass(frozen=True)
class IsolatedRun:
    """The result of running a package's inputs in one environment."""

    environment: str
    archive_sha256: str
    manifest_sha256: str
    core_sha256: str
    results: tuple[Mapping[str, Any], ...]
    limits: IsolationLimits = field(default_factory=IsolationLimits)

    def to_dict(self) -> dict[str, Any]:
        """Return the run as JSON-compatible data."""
        return {
            "environment": self.environment,
            "archive_sha256": self.archive_sha256,
            "manifest_sha256": self.manifest_sha256,
            "core_sha256": self.core_sha256,
            "outputs_sha256": outputs_sha256(self.results),
            "results": [dict(result) for result in self.results],
            "limits": self.limits.to_dict(),
        }


@lru_cache(maxsize=1)
def isolation_support() -> tuple[bool, str]:
    """Return whether this host can run the worker in namespaces with a locked read-only filesystem, and why not."""
    if not sys.platform.startswith("linux"):
        return False, "isolation needs Linux namespaces"
    if not os.access(_UNSHARE, os.X_OK):
        return False, f"{_UNSHARE} is not installed"
    with tempfile.TemporaryDirectory(prefix="opal2-probe-") as staging:
        root = Path(staging) / "root"
        root.mkdir()
        shutil.copyfile(_WORKER, root / "worker.py")
        try:
            probe = subprocess.run(  # nosec B603 - fixed argv, no shell, empty environment
                [
                    "/usr/bin/unshare",
                    "--user",
                    "--map-root-user",
                    "--net",
                    "--ipc",
                    "--mount",
                    "--pid",
                    "--fork",
                    "--kill-child",
                    "--",
                    sys.executable,
                    "-I",
                    "-S",
                    "worker.py",
                    "--probe",
                ],
                capture_output=True,
                cwd=root,
                env={"PATH": os.defpath},
                timeout=20,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, f"isolation probe failed: {exc}"
        escaped = (Path(staging) / "outside.probe").exists()
    return _probe_verdict(probe.returncode, probe.stdout, escaped)


def _probe_verdict(returncode: int, stdout: bytes, escaped: bool) -> tuple[bool, str]:
    try:
        reply = json.loads(stdout)
    except (UnicodeDecodeError, json.JSONDecodeError):
        reply = None
    if returncode != 0 or not isinstance(reply, dict):
        return False, "unprivileged user, network and mount namespaces are not permitted on this host"
    if escaped or not reply.get("ok"):
        error = reply.get("error") or {}
        return False, f"the host filesystem cannot be locked read-only: {error.get('message', 'probe wrote outside')}"
    return True, "namespaces available; host filesystem locked read-only; process filter installed"


def outputs_sha256(results: Any) -> str:
    """Return the SHA-256 of a run's outputs (an error counts as its type) in canonical JSON."""
    outputs = [result["output"] if "output" in result else {"error": result["error"]["type"]} for result in results]
    canonical = json.dumps(outputs, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def run_isolated(
    path: str | Path,
    inputs: list[Mapping[str, Any]],
    *,
    environment: str = "neutral",
    limits: IsolationLimits = IsolationLimits(),
) -> IsolatedRun:
    """Run a verified package's tool on ``inputs`` in an isolated child process."""
    if environment not in ENVIRONMENTS:
        raise IsolationError("OPI-I001", f"unknown environment: {environment}")
    available, reason = isolation_support()
    if not available:
        raise IsolationError("OPI-I000", f"isolation unavailable: {reason}")
    try:
        verified, members = read_verified_members(path)
    except ToolPackageError as exc:
        raise IsolationError("OPI-I002", f"package failed verification: {exc}") from exc
    _refuse_dependencies(members)
    module, class_name = _entrypoint(verified, members)
    with tempfile.TemporaryDirectory(prefix="opal2-iso-") as staging:
        root = Path(staging) / "root"
        core = _stage(root, members, environment)
        request = {
            "root": str(root),
            "extra_paths": [str(_REPO_ROOT)] if environment == "aurora" else [],
            "environment": environment,
            "module": module,
            "class": class_name,
            "inputs": [dict(item) for item in inputs],
            "limits": limits.to_dict(),
        }
        reply = _spawn(Path(staging), root, request, environment, limits)
    _check_reply_shape(reply, len(inputs))
    return IsolatedRun(
        environment=environment,
        archive_sha256=verified.archive_sha256,
        manifest_sha256=reply["manifest_sha256"],
        core_sha256=hashlib.sha256(core).hexdigest(),
        results=tuple(reply["results"]),
        limits=limits,
    )


def clean_room_conformance(path: str | Path, *, limits: IsolationLimits = IsolationLimits()) -> dict[str, Any]:
    """Run a package's fixtures in the neutral and Aurora environments and compare them."""
    try:
        verified, fixtures = read_opaltool_fixtures(path)
    except ToolPackageError as exc:
        raise IsolationError("OPI-I002", f"package failed verification: {exc}") from exc
    names = sorted(fixtures)
    if not names or any(not isinstance(fixtures[name], Mapping) for name in names):
        raise IsolationError("OPI-C001", "clean-room conformance needs well-formed fixtures")
    inputs = [fixtures[name].get("input", {}) for name in names]
    repeats = 2 if verified.tool_manifest.deterministic else 1  # a deterministic tool must repeat itself
    runs, findings = _run_environments(path, names, inputs, repeats, limits)
    findings += _static_findings(path) + _compare_runs(names, fixtures, runs, _manifest_digest(verified))
    findings += _schema_findings(verified, names, runs["neutral"])
    return {
        "passed": not findings,
        "archive_sha256": verified.archive_sha256,
        "manifest_sha256": runs["neutral"].manifest_sha256,
        "fixtures": names,
        "findings": findings,
        "environments": {env: run.to_dict() for env, run in runs.items()},
    }


def _run_environments(
    path: str | Path, names: list[str], inputs: list[Any], repeats: int, limits: IsolationLimits
) -> tuple[dict[str, IsolatedRun], list[str]]:
    """Run the inputs (``repeats`` times over) in each environment; return first-pass runs and rerun findings."""
    runs: dict[str, IsolatedRun] = {}
    findings: list[str] = []
    for env in ENVIRONMENTS:
        run = run_isolated(path, inputs * repeats, environment=env, limits=limits)
        findings += _rerun_findings(env, names, run, repeats)
        runs[env] = replace(run, results=run.results[: len(names)])
    return runs, findings


def _rerun_findings(env: str, names: list[str], run: IsolatedRun, repeats: int) -> list[str]:
    """Compare each fixture's second run on the same tool instance with its first."""
    if repeats == 1:
        return []
    count = len(names)
    first, second = run.results[:count], run.results[count:]
    return [
        f"OPI-C008 {name}: {env} rerun on the same instance differs, but the tool declares deterministic"
        for name, left, right in zip(names, first, second)
        if not _json_equal(left, right)
    ]


def _format(finding: ConformanceFinding) -> str:
    where = f" {finding.fixture}" if finding.fixture else ""
    return f"{finding.code}{where}: {finding.message}"


def _static_findings(path: str | Path) -> list[str]:
    """Full JSON Schema checks of the packaged schemas and fixtures (nothing runs; no jsonschema fails closed)."""
    return [_format(finding) for finding in check_package(path).findings]


def _schema_findings(verified: VerifiedToolPackage, names: list[str], run: IsolatedRun) -> list[str]:
    """Check every isolated output against the full output schema, not just the runtime's subset."""
    findings: list[str] = []
    for name, result in zip(names, run.results):
        if "output" in result:
            findings.extend(_format(item) for item in _output_findings(verified.tool_manifest, name, result["output"]))
    return findings


def _manifest_digest(verified: VerifiedToolPackage) -> str:
    canonical = json.dumps(verified.tool_manifest.to_dict(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _compare_runs(
    names: list[str], fixtures: Mapping[str, Any], runs: Mapping[str, IsolatedRun], packaged: str
) -> list[str]:
    neutral, aurora = runs["neutral"], runs["aurora"]
    findings = [
        f"OPI-C002 {env} manifest digest differs from the packaged manifest"
        for env, run in runs.items()
        if run.manifest_sha256 != packaged
    ]
    for name, left, right in zip(names, neutral.results, aurora.results):
        findings.extend(_compare_fixture(name, fixtures[name], left, right))
    if outputs_sha256(neutral.results) != outputs_sha256(aurora.results):
        findings.append("OPI-C006 output digests differ between neutral and aurora")
    return findings


def _compare_fixture(
    name: str, fixture: Mapping[str, Any], neutral: Mapping[str, Any], aurora: Mapping[str, Any]
) -> list[str]:
    if fixture.get("expect_error") or "error" in neutral or "error" in aurora:
        return _compare_errors(name, fixture, neutral, aurora)
    if not _json_equal(neutral["output"], aurora["output"]):
        return [f"OPI-C004 {name}: outputs differ between neutral and aurora"]
    expected = fixture.get("expected")
    if isinstance(expected, Mapping) and _subset_mismatches(expected, neutral["output"]):
        return [f"OPI-C005 {name}: output does not meet the fixture expectation"]
    return []


def _is_input_error(result: Mapping[str, Any]) -> bool:
    error = result.get("error")
    return isinstance(error, Mapping) and error.get("input_error") is True


def _compare_errors(
    name: str, fixture: Mapping[str, Any], neutral: Mapping[str, Any], aurora: Mapping[str, Any]
) -> list[str]:
    if fixture.get("expect_error") == "input":
        if _is_input_error(neutral) and _is_input_error(aurora):
            return []
        return [f"OPI-C007 {name}: expected an input error, got neutral={_summary(neutral)} aurora={_summary(aurora)}"]
    return [f"OPI-C003 {name}: neutral={_summary(neutral)} aurora={_summary(aurora)}"]


def _summary(result: Mapping[str, Any]) -> str:
    return result["error"]["type"] if "error" in result else "output"


def _refuse_dependencies(members: Mapping[str, bytes]) -> None:
    if LOCK_PATH in members and json.loads(members[LOCK_PATH])["dependencies"]:
        raise IsolationError("OPI-I003", "packages with locked dependencies cannot run in isolation yet")


def _entrypoint(verified: VerifiedToolPackage, members: Mapping[str, bytes]) -> tuple[str, str]:
    module_path, _, class_name = verified.package_manifest["entrypoint"].partition(":")
    module = module_path.rsplit(".", 1)[-1]
    if f"src/{module}.py" not in members or not class_name.isidentifier() or not module.isidentifier():
        raise IsolationError("OPI-I004", f"entrypoint module src/{module}.py is not in the package")
    return module, class_name


def _stage(root: Path, members: Mapping[str, bytes], environment: str) -> bytes:
    tools = root / "opal2_pkg" / "tools"
    tools.mkdir(parents=True)
    (root / "opal2_pkg" / "__init__.py").write_bytes(b"")
    (tools / "__init__.py").write_bytes(b"")
    for name, data in members.items():
        if name.startswith("src/"):
            target = tools.joinpath(*PurePosixPath(name).parts[1:])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    core = _NEUTRAL_CORE.read_bytes() if environment == "neutral" else _AURORA_SHIM
    (root / "opal2_pkg" / "tool_contract.py").write_bytes(core)
    shutil.copyfile(_WORKER, root / "worker.py")
    return core


def _spawn(
    staging: Path, root: Path, request: Mapping[str, Any], environment: str, limits: IsolationLimits
) -> dict[str, Any]:
    out_path = staging / "reply.json"
    with open(out_path, "wb") as out:
        try:
            completed = _run_worker(root, json.dumps(request).encode("utf-8"), out, environment, limits)
        except subprocess.TimeoutExpired as exc:
            raise IsolationError("OPI-R001", f"run exceeded {limits.wall_seconds}s wall time") from exc
    return _read_reply(out_path, completed.returncode, limits)


def _worker_options(root: Path, payload: bytes, out: Any, limits: IsolationLimits) -> dict[str, Any]:
    return {
        "input": payload,
        "stdout": out,
        "stderr": subprocess.DEVNULL,
        "cwd": root,
        "env": {"PATH": os.defpath},
        "timeout": limits.wall_seconds,
        "check": False,
    }


def _run_worker(
    root: Path, payload: bytes, out: Any, environment: str, limits: IsolationLimits
) -> subprocess.CompletedProcess[bytes]:
    """Start the staged worker.py (run from ``root``) inside new user, network, IPC, mount and PID namespaces."""
    options = _worker_options(root, payload, out, limits)
    if environment == "neutral":
        return subprocess.run(  # nosec B603 - fixed argv, no shell, empty environment
            [
                "/usr/bin/unshare",
                "--user",
                "--map-root-user",
                "--net",
                "--ipc",
                "--mount",
                "--pid",
                "--fork",
                "--kill-child",
                "--",
                sys.executable,
                "-I",
                "-S",
                "worker.py",
            ],
            **options,
        )
    return subprocess.run(  # nosec B603 - fixed argv, no shell, empty environment
        [
            "/usr/bin/unshare",
            "--user",
            "--map-root-user",
            "--net",
            "--ipc",
            "--mount",
            "--pid",
            "--fork",
            "--kill-child",
            "--",
            sys.executable,
            "-I",
            "worker.py",
        ],
        **options,
    )


def _well_formed(result: Any) -> bool:
    if not isinstance(result, dict):
        return False
    if set(result) == {"error"}:
        error = result["error"]
        return isinstance(error, dict) and isinstance(error.get("type"), str)
    return set(result) == {"output", "policy_decision"} and isinstance(result["output"], dict)


def _check_reply_shape(reply: Mapping[str, Any], expected: int) -> None:
    """The reply comes from an interpreter running package code: require one well-formed result per input."""
    results = reply.get("results")
    digest = reply.get("manifest_sha256")
    if not isinstance(digest, str) or not isinstance(results, list) or len(results) != expected:
        raise IsolationError("OPI-R005", f"worker reply does not hold exactly {expected} results and a manifest digest")
    if not all(_well_formed(result) for result in results):
        raise IsolationError("OPI-R005", "worker reply holds a malformed result")


def _read_reply(out_path: Path, returncode: int, limits: IsolationLimits) -> dict[str, Any]:
    raw = out_path.read_bytes()[: limits.file_bytes]
    try:
        reply = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        reply = None
    if returncode != 0 or not isinstance(reply, dict):
        raise IsolationError(
            "OPI-R003", f"worker exited with status {returncode} and no reply (a limit may have been hit)"
        )
    if not reply.get("ok"):
        error = reply.get("error", {})
        if str(error.get("message", "")).startswith("OPI-I005"):
            raise IsolationError("OPI-I005", str(error["message"]))
        raise IsolationError("OPI-R004", f"package failed to load: {error.get('type')}: {error.get('message')}")
    return reply
