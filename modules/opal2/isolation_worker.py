"""Worker that runs one OPAL2 tool package's fixtures inside an isolated child process.

The host (``modules.opal2.tool_isolation``) copies this file into a fresh staging
directory and starts it as ``python -I worker.py`` inside new user and network
namespaces. It reads one JSON request from stdin and writes one JSON reply to
stdout. It uses only the standard library and must stay importable without the
rest of the repository.

Before it imports any package code it:

* first, while it is still single-threaded, makes every mount read-only except
  the staging directory (the host starts it in a new mount namespace), pivots into
  a fresh root that shows only staging, the system library and interpreter paths
  and a few devices (no /proc, no other host files), then enters a nested user and
  mount namespace so those mounts are locked;
* installs a seccomp filter (enforced by the kernel, irremovable) that refuses
  new processes, exec, mounts, namespace changes, ptrace, socket() and io_uring,
  allowing threads;
* sets hard resource limits (CPU seconds, address space, file size, open files,
  no core dumps);
* installs an audit hook that refuses sockets, new processes, ``ctypes``,
  writes outside the staging directory and changes to the hook itself.

The audit hook is a policy layer, not a security boundary on its own; the
namespaces (network, read-only filesystem) and the resource limits are the hard
limits.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import sys
import traceback

try:
    import resource
except ImportError:  # Windows: the module still imports there, but the host never starts a worker outside Linux
    resource = None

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


_MS_RDONLY, _MS_REMOUNT, _MS_BIND, _MS_REC = 0x1, 0x20, 0x1000, 0x4000
# statvfs flags a remount must keep, by their name in os (macOS lacks most of them), or
# the kernel refuses to remount a mount inherited from the host
_KEPT_FLAGS = (
    ("ST_NOSUID", 0x2),
    ("ST_NODEV", 0x4),
    ("ST_NOEXEC", 0x8),
    ("ST_NOATIME", 0x400),
    ("ST_NODIRATIME", 0x800),
    ("ST_RELATIME", 0x200000),
)


# seccomp: syscalls refused with EPERM once package code can run, by architecture: new processes,
# mounts, namespaces, ptrace, pivot_root, socket() (a pathname Unix socket ignores the network namespace;
# socketpair stays allowed for asyncio) and io_uring_setup (which can open sockets without socket()).
_SECCOMP_ARCHES = {
    "x86_64": (0xC000003E, {"clone": 56, "clone3": 435}, (57, 58, 59, 322, 165, 166, 272, 308, 101, 155, 41, 425)),
    "aarch64": (0xC00000B7, {"clone": 220, "clone3": 435}, (221, 281, 40, 39, 97, 268, 117, 41, 198, 425)),
}
_CLONE_THREAD = 0x10000
_RET_ALLOW, _RET_KILL = 0x7FFF0000, 0x80000000
_RET_EPERM, _RET_ENOSYS = 0x00050000 | 1, 0x00050000 | 38


class IsolationSetupError(RuntimeError):
    """Raised when the worker cannot make the host filesystem read-only; the run is refused."""


class AwaitedIOError(RuntimeError):
    """Raised when a tool awaits real I/O, which an isolated run does not provide."""


def _mount_points() -> list[str]:
    points = []
    with open("/proc/self/mountinfo", encoding="utf-8") as mountinfo:
        for line in mountinfo:
            field = line.split()[4]
            points.append(re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), field))
    return points


def _kept_flags(point: str) -> int:
    flags = os.statvfs(point).f_flag
    return sum(mount_flag for name, mount_flag in _KEPT_FLAGS if flags & getattr(os, name))


def _skipped(point: str, root: str) -> bool:
    """The staging directory stays writable; /proc stays as mounted (the nested namespace needs its id maps)."""
    return any(point == base or point.startswith(base.rstrip("/") + "/") for base in (root, "/proc"))


def _mount(libc, source: str | None, target: str, flags: int, kind: str | None = None, data: str = "") -> None:
    encoded = None if source is None else source.encode()
    options = data.encode() or None
    if libc.mount(encoded, target.encode(), None if kind is None else kind.encode(), flags, options) != 0:
        errno = ctypes.get_errno()
        raise IsolationSetupError(f"OPI-I005 cannot mount {target}: {os.strerror(errno)}")


_VIEW_DIR = ".opal_view"
# host paths that stay visible (read-only) inside the worker's root besides the interpreter's own paths
_SYSTEM_PATHS = ("/usr", "/lib", "/lib64", "/lib32", "/libx32")
_DEVICES = ("/dev/null", "/dev/zero", "/dev/random", "/dev/urandom")
_PIVOT_ROOT = {"x86_64": 155, "aarch64": 41}
_MNT_DETACH = 0x2
_PROC: dict[str, int] = {}  # /proc/self of this process, opened before the root changes; closed before tool code


def _write_proc(name: str, text: str) -> None:
    descriptor = os.open(name, os.O_WRONLY, dir_fd=_PROC["self"])
    with open(descriptor, "w", encoding="ascii") as handle:
        handle.write(text)


def _visible_paths(root: str) -> list[str]:
    """Return the host paths the worker may still read: system libraries, the interpreter and its sys.path."""
    candidates = {sys.prefix, sys.base_prefix, sys.exec_prefix, *_SYSTEM_PATHS, *sys.path}
    inside = root.rstrip("/") + "/"
    paths = {path for path in candidates if path and os.path.isabs(path) and os.path.lexists(path)}
    return sorted(path for path in paths if path != root and not path.startswith(inside))


def _show(libc, view: str, path: str) -> None:
    """Make ``path`` visible at the same place inside ``view``: a symlink stays a symlink, the rest is bound."""
    target = view + path
    if os.path.islink(path):
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if not os.path.lexists(target):
            os.symlink(os.readlink(path), target)
        return
    if os.path.isdir(path):
        os.makedirs(target, exist_ok=True)
    elif os.path.exists(path):
        os.makedirs(os.path.dirname(target), exist_ok=True)
        open(target, "a", encoding="ascii").close()  # a bind target for a single file
    else:
        return
    _mount(libc, path, target, _MS_BIND | _MS_REC)
    _mount(libc, None, target, _MS_REMOUNT | _MS_BIND | _MS_RDONLY | _kept_flags(path))


def _stage_copy(libc, root: str, target: str, disk_bytes: int) -> None:
    """Give staging a size-limited tmpfs, so package code cannot fill the host disk, and copy staging into it."""
    os.makedirs(target, exist_ok=True)
    inodes = max(256, disk_bytes // 4096)
    _mount(libc, "tmpfs", target, 0, "tmpfs", f"size={disk_bytes},nr_inodes={inodes},mode=0700")
    try:
        shutil.copytree(root, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns(_VIEW_DIR))
    except OSError as exc:
        raise IsolationSetupError(f"OPI-I005 staging does not fit in {disk_bytes} bytes: {exc}") from exc


def _enter_view(libc, root: str, visible: list[str], disk_bytes: int) -> None:
    """Pivot into a fresh root holding a size-limited copy of staging (writable) and ``visible`` (read-only)."""
    view = os.path.join(root, _VIEW_DIR)
    os.makedirs(view, exist_ok=True)
    _mount(libc, "tmpfs", view, 0, "tmpfs")
    for path in [*visible, *_DEVICES]:
        _show(libc, view, path)
    _stage_copy(libc, root, view + root, disk_bytes)
    _mount(libc, None, view, _MS_REMOUNT | _MS_RDONLY, "tmpfs")
    os.chdir(view)
    number = _PIVOT_ROOT.get(os.uname().machine)
    if number is None or libc.syscall(number, b".", b".") != 0 or libc.umount2(b".", _MNT_DETACH) != 0:
        raise IsolationSetupError(f"OPI-I005 cannot change the worker's root: {os.strerror(ctypes.get_errno())}")
    os.chdir(root)


def _lock_filesystem(root: str, disk_bytes: int) -> None:
    """Pivot into a read-only view of the host without /proc or other host files, then lock it."""
    libc = ctypes.CDLL(None, use_errno=True)
    _PROC["self"] = os.open("/proc/self", os.O_RDONLY | os.O_DIRECTORY)
    visible = _visible_paths(root)
    _mount(libc, root, root, _MS_BIND | _MS_REC)
    os.chdir(root)  # the old working directory still points into the mount that becomes read-only
    for point in _mount_points():
        if not _skipped(point, root):
            _mount(libc, None, point, _MS_REMOUNT | _MS_BIND | _MS_RDONLY | _kept_flags(point))
    _enter_view(libc, root, visible, disk_bytes)
    try:
        os.unshare(os.CLONE_NEWUSER | os.CLONE_NEWNS)
        _write_proc("setgroups", "deny")
        _write_proc("uid_map", "0 0 1")
        _write_proc("gid_map", "0 0 1")
    except OSError as exc:
        raise IsolationSetupError(f"OPI-I005 cannot lock the read-only mounts: {exc}") from exc


def _close_proc() -> None:
    descriptor = _PROC.pop("self", None)
    if descriptor is not None:
        os.close(descriptor)


def _seccomp_program(arch: int, clone: int, clone3: int, denied: tuple) -> list[tuple[int, int, int, int]]:
    """Return a BPF filter: deny process creation, exec, mounts, namespaces and ptrace; allow threads."""
    count = len(denied)
    check, deny, allow, enosys, kill = 7 + count, 9 + count, 10 + count, 11 + count, 12 + count

    def jump(at: int, target: int) -> int:
        return target - at - 1

    program = [(0x20, 0, 0, 4), (0x15, 0, jump(1, kill), arch), (0x20, 0, 0, 0)]
    program.append((0x35, jump(3, deny), 0, 0x40000000))  # x32 syscall numbers are refused outright
    program += [(0x15, jump(4 + index, deny), 0, number) for index, number in enumerate(denied)]
    program += [
        (0x15, jump(4 + count, check), 0, clone),
        (0x15, jump(5 + count, enosys), 0, clone3),  # ENOSYS, so libc falls back to clone
        (0x06, 0, 0, _RET_ALLOW),
        (0x20, 0, 0, 16),  # check: clone flags (low 32 bits of args[0])
        (0x45, jump(8 + count, allow), 0, _CLONE_THREAD),  # a thread is allowed; anything else is denied
        (0x06, 0, 0, _RET_EPERM),
        (0x06, 0, 0, _RET_ALLOW),
        (0x06, 0, 0, _RET_ENOSYS),
        (0x06, 0, 0, _RET_KILL),
    ]
    return program


def _install_seccomp() -> None:
    """Install the filter with no_new_privs; it is enforced by the kernel and cannot be removed."""
    machine = os.uname().machine
    if machine not in _SECCOMP_ARCHES:
        raise IsolationSetupError(f"OPI-I005 no process filter for architecture {machine}")
    arch, numbers, denied = _SECCOMP_ARCHES[machine]
    program = _seccomp_program(arch, numbers["clone"], numbers["clone3"], denied)

    class SockFilter(ctypes.Structure):
        _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte), ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint)]

    class SockFprog(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(SockFilter))]

    filters = (SockFilter * len(program))(*[SockFilter(*instruction) for instruction in program])
    fprog = SockFprog(len(program), filters)
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(38, 1, 0, 0, 0) != 0 or libc.prctl(22, 2, ctypes.byref(fprog), 0, 0) != 0:
        raise IsolationSetupError(f"OPI-I005 cannot install the process filter: {os.strerror(ctypes.get_errno())}")


def _address_space_in_use() -> int:
    """Return this process's current virtual size in bytes (0 when /proc is unavailable)."""
    try:
        with open(os.open("status", os.O_RDONLY, dir_fd=_PROC["self"]), encoding="ascii") as status:
            for line in status:
                if line.startswith("VmSize:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError, KeyError):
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


def _is_input_error(exc: BaseException) -> bool:
    """True for ToolInputError and its subclasses, as the trusted conformance harness counts them."""
    try:
        from opal2_pkg.tool_contract import ToolInputError
    except ImportError:
        return False
    return isinstance(exc, ToolInputError)


def _error(exc: BaseException) -> dict:
    return {"type": type(exc).__name__, "message": str(exc)[:500], "input_error": _is_input_error(exc)}


def _snapshot(value):
    """Copy a result as JSON now, so a tool that reuses its output object cannot rewrite earlier results."""
    return json.loads(json.dumps(value, allow_nan=False))


def _run_neutral(tool, inputs: list) -> list:
    from opal2_pkg.tool_contract import ToolExecutionContext

    results = []
    for payload in inputs:
        try:
            tool.validate_input(payload)
            output = _drive(tool.run(dict(payload), ToolExecutionContext(run_id="opal2-isolated")))
            tool.validate_output(output)
            results.append({"output": _snapshot(output), "policy_decision": None})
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
            decision = _snapshot(run.provenance["policy_decision"])
            results.append({"output": _snapshot(run.output), "policy_decision": decision})
        except Exception as exc:  # noqa: BLE001 - every tool failure is reported, not raised
            results.append({"error": _error(exc)})
    return results


def _preload_aurora_core() -> None:
    """Import the trusted Aurora contract modules (and their own dependencies) before any restriction applies."""
    import modules.opal2.adapters.aurora_policy  # noqa: F401
    import modules.opal2.tool_contract  # noqa: F401
    import modules.opal2.tool_registry  # noqa: F401


def _fork_allowed() -> bool:
    try:
        pid = os.fork()
    except OSError:
        return False
    if pid == 0:
        os._exit(0)
    os.waitpid(pid, 0)
    return True


def _probe() -> dict:
    """Check, in the current directory, that this host lets the worker lock the filesystem read-only."""
    root = os.path.realpath(os.getcwd())
    _lock_filesystem(root, 4 * 1024 * 1024)
    _close_proc()
    _install_seccomp()
    if _fork_allowed():
        return {"ok": False, "error": {"type": "IsolationSetupError", "message": "OPI-I005 fork was not refused"}}
    with open(os.path.join(root, "inside.probe"), "w", encoding="ascii") as handle:
        handle.write("ok")
    try:
        with open(os.path.join(os.path.dirname(root), "outside.probe"), "w", encoding="ascii"):
            pass
    except OSError:
        return {"ok": True}
    return {"ok": False, "error": {"type": "IsolationSetupError", "message": "OPI-I005 host stayed writable"}}


def _run_request(request: dict) -> dict:
    root = os.path.realpath(request["root"])
    for path in request["extra_paths"]:
        sys.path.insert(0, path)
    sys.path.insert(0, root)
    _lock_filesystem(
        root, request["limits"]["disk_bytes"]
    )  # first: unshare(CLONE_NEWUSER) needs a single-threaded process
    if request["environment"] == "aurora":
        _preload_aurora_core()
    _apply_limits(request["limits"])
    _close_proc()  # tool code gets no handle on /proc
    _install_seccomp()
    _install_hook(root)
    module = __import__(f"opal2_pkg.tools.{request['module']}", fromlist=[request["class"]])
    tool = getattr(module, request["class"])()
    runner = _run_aurora if request["environment"] == "aurora" else _run_neutral
    results = runner(tool, request["inputs"])
    return {"ok": True, "manifest_sha256": _manifest_sha256(tool.manifest.to_dict()), "results": results}


def main(argv: list[str] | None = None) -> int:
    """Run the request read from stdin (or the host probe with ``--probe``) and print the reply."""
    sys.dont_write_bytecode = True
    probe = (sys.argv[1:] if argv is None else argv) == ["--probe"]
    try:
        reply = _probe() if probe else _run_request(json.loads(sys.stdin.read()))
    except Exception as exc:  # noqa: BLE001 - setup and load failures are reported to the host
        reply = {"ok": False, "error": _error(exc), "trace": traceback.format_exc(limit=3)[-2000:]}
    sys.stdout.write(json.dumps(reply, sort_keys=True, allow_nan=False))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
