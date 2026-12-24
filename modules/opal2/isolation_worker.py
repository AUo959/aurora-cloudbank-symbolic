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
# event -> (positions of the paths it changes, positions of its dir_fd arguments)
_PATH_EVENTS = {
    "os.chflags": ((0,), ()),
    "os.chmod": ((0,), (2,)),
    "os.chown": ((0,), (3,)),
    "os.lchflags": ((0,), ()),
    "os.lchmod": ((0,), ()),
    "os.link": ((0, 1), (2, 3)),
    "os.mkdir": ((0,), (2,)),
    "os.mkfifo": ((0,), (2,)),
    "os.mknod": ((0,), (3,)),
    "os.remove": ((0,), (1,)),
    "os.rename": ((0, 1), (2, 3)),
    "os.rmdir": ((0,), (1,)),
    "os.symlink": ((0, 1), (2,)),
    "os.truncate": ((0,), ()),
    "os.utime": ((0,), (3,)),
    "shutil.chown": ((0,), ()),
    "shutil.copyfile": ((0, 1), ()),
    "shutil.copymode": ((0, 1), ()),
    "shutil.copystat": ((0, 1), ()),
    "shutil.copytree": ((0, 1), ()),
    "shutil.make_archive": ((0, 2, 3), ()),
    "shutil.move": ((0, 1), ()),
    "shutil.rmtree": ((0,), (1,)),
    "shutil.unpack_archive": ((0, 1), ()),
}
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC


class AwaitedIOError(RuntimeError):
    """Raised when a tool awaits real I/O, which an isolated run does not provide."""


def _address_space_in_use() -> int:
    """Return this process's current virtual size in bytes (0 when /proc is unavailable)."""
    try:
        with open("/proc/self/status", encoding="ascii") as status:
            for line in status:
                if line.startswith("VmSize:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        return 0
    return 0


def _apply_limits(limits: dict) -> None:
    # memory_bytes is the package's allowance on top of what the trusted runtime already reserved.
    pairs = (
        (resource.RLIMIT_CPU, limits["cpu_seconds"]),
        (resource.RLIMIT_AS, _address_space_in_use() + limits["memory_bytes"]),
        (resource.RLIMIT_FSIZE, limits["file_bytes"]),
        (resource.RLIMIT_NOFILE, limits["open_files"]),
        (resource.RLIMIT_CORE, 0),
    )
    for which, value in pairs:
        resource.setrlimit(which, (value, value))


def _inside(path: object, root: str) -> bool:
    try:
        real = os.path.realpath(os.fsdecode(path))
    except (TypeError, ValueError):
        return False
    return real == root or real.startswith(root + os.sep)


def _open_writes(args: tuple) -> bool:
    mode = args[1] if len(args) > 1 else None
    flags = args[2] if len(args) > 2 else None
    if isinstance(mode, str) and any(flag in mode for flag in "wax+"):
        return True
    return isinstance(flags, int) and bool(flags & _WRITE_FLAGS)


def _open_problem(args: tuple, root: str) -> str | None:
    if not args or isinstance(args[0], int) or not _open_writes(args):
        return None
    if args[1] is None and not _is_absolute(args[0]):
        # os.open() does not report dir_fd to audit hooks, so only absolute paths can be checked.
        return "relative os.open() write"
    return None if _inside(args[0], root) else "write outside the staging directory"


def _is_absolute(path: object) -> bool:
    try:
        return os.path.isabs(os.fsdecode(path))
    except (TypeError, ValueError):
        return False


def _write_problem(event: str, args: tuple, root: str) -> str | None:
    """Return why a write event is refused, or None when every path it touches is inside ``root``."""
    if event == "open":
        return _open_problem(args, root)
    spec = _PATH_EVENTS.get(event)
    return None if spec is None else _path_event_problem(event, args, root, spec)


def _path_event_problem(event: str, args: tuple, root: str, spec: tuple) -> str | None:
    paths, dir_fds = spec
    if any(_given_fd(args, index) for index in dir_fds):
        return "descriptor-relative path operation"
    for index in paths:
        problem = _path_problem(event, args[index] if index < len(args) else None, root)
        if problem is not None:
            return problem
    return None


def _path_problem(event: str, path: object, root: str) -> str | None:
    if path is None or (isinstance(path, int) and event == "os.truncate"):
        return None  # unset optional path, or ftruncate on a descriptor already opened for writing
    if isinstance(path, int):
        return "operation on an open descriptor"
    return None if _inside(path, root) else "write outside the staging directory"


def _given_fd(args: tuple, index: int) -> bool:
    value = args[index] if index < len(args) else None
    return isinstance(value, int) and value >= 0


def _install_hook(root: str) -> None:
    def hook(event: str, args: tuple) -> None:
        if event.startswith(_BLOCKED_PREFIXES):
            raise PermissionError(f"OPI-B001 blocked in isolation: {event}")
        problem = _write_problem(event, args, root)
        if problem is not None:
            raise PermissionError(f"OPI-B002 {problem}: {event}")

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


def _preload_aurora_core() -> None:
    """Import the trusted Aurora contract modules (and their own dependencies) before any restriction applies."""
    import modules.opal2.adapters.aurora_policy  # noqa: F401
    import modules.opal2.tool_contract  # noqa: F401
    import modules.opal2.tool_registry  # noqa: F401


def main() -> int:
    """Run the request read from stdin and print the reply."""
    sys.dont_write_bytecode = True
    request = json.loads(sys.stdin.read())
    root = os.path.realpath(request["root"])
    for path in request["extra_paths"]:
        sys.path.insert(0, path)
    sys.path.insert(0, root)
    if request["environment"] == "aurora":
        _preload_aurora_core()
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
