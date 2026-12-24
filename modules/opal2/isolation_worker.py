"""Worker that runs one OPAL2 tool package's fixtures inside an isolated child process.

The host (``modules.opal2.tool_isolation``) copies this file into a fresh staging
directory and starts it as ``python -I worker.py`` inside new user and network
namespaces. It reads one JSON request from stdin and writes one JSON reply to
stdout. It uses only the standard library and must stay importable without the
rest of the repository.

Before it imports any package code it:

* sets hard resource limits (CPU seconds, address space, file size, open files,
  no core dumps);
* installs an audit hook that refuses sockets, new processes, ``ctypes``,
  writes outside the staging directory and changes to the hook itself.

The audit hook is a policy layer, not a security boundary on its own; the
network namespace and the resource limits are the hard limits.
"""

from __future__ import annotations

import hashlib
import json
import os
import resource
import sys
import traceback

_BLOCKED_PREFIXES = (
    "socket.",
    "subprocess.",
    "os.exec",
    "os.spawn",
    "os.posix_spawn",
    "os.fork",
    "os.forkpty",
    "os.system",
    "os.kill",
    "ctypes.",
    "sys.addaudithook",
    "sys.setprofile",
    "sys.settrace",
    "_posixsubprocess.",
    "pty.",
    "webbrowser.",
)
_PATH_EVENTS = {"os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.chmod", "os.chown", "os.symlink", "os.link"}
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC


class AwaitedIOError(RuntimeError):
    """Raised when a tool awaits real I/O, which an isolated run does not provide."""


def _apply_limits(limits: dict) -> None:
    pairs = (
        (resource.RLIMIT_CPU, limits["cpu_seconds"]),
        (resource.RLIMIT_AS, limits["memory_bytes"]),
        (resource.RLIMIT_FSIZE, limits["file_bytes"]),
        (resource.RLIMIT_NOFILE, limits["open_files"]),
        (resource.RLIMIT_CORE, 0),
    )
    for which, value in pairs:
        resource.setrlimit(which, (value, value))


def _inside(path: object, root: str) -> bool:
    if isinstance(path, int):
        return True
    try:
        real = os.path.realpath(os.fsdecode(path))
    except (TypeError, ValueError):
        return False
    return real == root or real.startswith(root + os.sep)


def _writes(event: str, args: tuple) -> bool:
    if event == "open" and len(args) >= 2:
        mode = args[1]
        if isinstance(mode, str):
            return any(flag in mode for flag in "wax+")
        if isinstance(mode, int):
            return bool(mode & _WRITE_FLAGS)
    return event in _PATH_EVENTS


def _install_hook(root: str) -> None:
    def hook(event: str, args: tuple) -> None:
        if event.startswith(_BLOCKED_PREFIXES):
            raise PermissionError(f"OPI-B001 blocked in isolation: {event}")
        if _writes(event, args) and args and not _inside(args[0], root):
            raise PermissionError(f"OPI-B002 write outside the staging directory: {event}")

    sys.addaudithook(hook)


def _drive(coroutine):
    try:
        coroutine.send(None)
    except StopIteration as stop:
        return stop.value
    coroutine.close()
    raise AwaitedIOError("OPI-R002 tool awaited I/O, which isolated runs do not provide")


def _manifest_sha256(manifest: dict) -> str:
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _error(exc: BaseException) -> dict:
    return {"type": type(exc).__name__, "message": str(exc)[:500]}


def _run_neutral(tool, inputs: list) -> list:
    from opal2_pkg.tool_contract import ToolExecutionContext

    results = []
    for payload in inputs:
        try:
            tool.validate_input(payload)
            output = _drive(tool.run(dict(payload), ToolExecutionContext(run_id="opal2-isolated")))
            tool.validate_output(output)
            json.dumps(output, allow_nan=False)
            results.append({"output": output, "policy_decision": None})
        except Exception as exc:  # noqa: BLE001 - every tool failure is reported, not raised
            results.append({"error": _error(exc)})
    return results


def _run_aurora(tool, inputs: list) -> list:
    from modules.opal2.adapters.aurora_policy import AURORA_PROFILE, AuroraPolicyAdapter
    from modules.opal2.tool_contract import ToolExecutionContext
    from modules.opal2.tool_registry import ToolRegistry

    registry = ToolRegistry([tool], policy_adapters=[AuroraPolicyAdapter()])
    profile = AURORA_PROFILE if AURORA_PROFILE in tool.manifest.policy_profiles else None
    results = []
    for payload in inputs:
        context = ToolExecutionContext(run_id="opal2-isolated", policy_profile=profile)
        try:
            run = _drive(registry.run(tool.manifest.tool_id, payload, context))
            results.append({"output": run.output, "policy_decision": run.provenance["policy_decision"]})
        except Exception as exc:  # noqa: BLE001 - every tool failure is reported, not raised
            results.append({"error": _error(exc)})
    return results


def main() -> int:
    """Run the request read from stdin and print the reply."""
    sys.dont_write_bytecode = True
    request = json.loads(sys.stdin.read())
    root = os.path.realpath(request["root"])
    for path in request["extra_paths"]:
        sys.path.insert(0, path)
    sys.path.insert(0, root)
    _apply_limits(request["limits"])
    _install_hook(root)
    try:
        module = __import__(f"opal2_pkg.tools.{request['module']}", fromlist=[request["class"]])
        tool = getattr(module, request["class"])()
        runner = _run_aurora if request["environment"] == "aurora" else _run_neutral
        results = runner(tool, request["inputs"])
        reply = {"ok": True, "manifest_sha256": _manifest_sha256(tool.manifest.to_dict()), "results": results}
    except Exception as exc:  # noqa: BLE001 - load failures are reported to the host
        reply = {"ok": False, "error": _error(exc), "trace": traceback.format_exc(limit=3)[-2000:]}
    sys.stdout.write(json.dumps(reply, sort_keys=True, allow_nan=False))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
