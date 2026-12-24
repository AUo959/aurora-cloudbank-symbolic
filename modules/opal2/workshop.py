"""OPAL2 tool workshop: scaffold, build, test, run, export, publish and work (#1304, Phase 4).

One entry point for an author's whole loop::

    python -m modules.opal2.workshop scaffold acme.text.echo "Acme Echo" ./echo
    python -m modules.opal2.workshop test ./echo                       # in process, authoring only
    python -m modules.opal2.workshop build ./echo echo.opaltool --key key.pem --publisher acme
    python -m modules.opal2.workshop test echo.opaltool                # static check + clean room
    python -m modules.opal2.workshop run echo.opaltool input.json
    python -m modules.opal2.workshop publish echo.opaltool --registry ./registry --trust-store trust.json
    python -m modules.opal2.workshop enqueue <archive_sha256> input.json --queue jobs.db
    python -m modules.opal2.workshop work --queue jobs.db --registry ./registry --trust-store trust.json --once
    python -m modules.opal2.workshop export opal2.regex.workshop regex.opaltool
    python -m modules.opal2.workshop core-wheel ./dist                 # independent opal2-core wheel

``build`` and ``test`` on a source directory import the author's module in this
process: they are authoring steps for code the author wrote. Everything that
takes a package (``test``, ``run``, ``publish``, ``work``) runs tool code only in
the isolated worker, and ``publish`` stores a package only when every
activation gate passes.
"""

from __future__ import annotations

import argparse
import importlib.util
import inspect
import json
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from .artifact_registry import ArtifactRegistry, DirectoryStorage, PublishedArtifact, RegistryError
from .core_package import build_core_wheel
from .tool_conformance import check_package, run_conformance_sync
from .tool_contract import Opal2Tool, ToolContractError
from .tool_isolation import IsolationLimits, clean_room_conformance, run_isolated
from .tool_package import build_opaltool_package, export_builtin_tool
from .tool_scaffold import load_fixtures, scaffold_tool
from .tool_trust import PackageSigner, TrustStore, evaluate_activation
from .worker_queue import WorkerQueue, work_once

_TOOLS_PACKAGE = "modules.opal2.tools"


class WorkshopError(RuntimeError):
    """A workshop step was refused."""


def _source_module(source_dir: Path) -> Path:
    modules = sorted(path for path in source_dir.glob("*.py") if path.name != "__init__.py")
    if len(modules) != 1:
        raise WorkshopError(f"{source_dir} must hold exactly one tool module, found {len(modules)}")
    builtin = Path(__file__).parent / "tools" / modules[0].name
    if builtin.exists():
        raise WorkshopError(f"{modules[0].stem} is the name of a built-in tool; rename the module")
    return modules[0]


def _is_tool_class(value: Any, module_name: str) -> bool:
    return inspect.isclass(value) and issubclass(value, Opal2Tool) and value.__module__ == module_name


def load_tool(source_dir: str | Path) -> tuple[Opal2Tool, str, str, bytes]:
    """Import an authored tool directory; return the tool, its module name, class name and source bytes."""
    module_path = _source_module(Path(source_dir))
    name = f"{_TOOLS_PACKAGE}.{module_path.stem}"
    spec = importlib.util.spec_from_file_location(name, module_path)
    if spec is None or spec.loader is None:
        raise WorkshopError(f"cannot import {module_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(name, None)
    classes = [value for value in vars(module).values() if _is_tool_class(value, name)]
    if len(classes) != 1:
        raise WorkshopError(f"{module_path.name} must define exactly one Opal2Tool subclass, found {len(classes)}")
    return classes[0](), module_path.stem, classes[0].__name__, module_path.read_bytes()


def load_signer(key_path: str | Path, publisher_id: str) -> PackageSigner:
    """Load an unencrypted PEM Ed25519 private key as a package signer."""
    key = load_pem_private_key(Path(key_path).read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise WorkshopError("the signing key must be an Ed25519 private key")
    return PackageSigner(publisher_id, key)


def load_trust_store(path: str | Path) -> TrustStore:
    """Load a trust store document from a JSON file."""
    return TrustStore.from_mapping(json.loads(Path(path).read_text(encoding="utf-8")))


def build(source_dir: str | Path, destination: str | Path, signer: PackageSigner | None = None) -> dict[str, Any]:
    """Package an authored tool directory (module plus ``fixtures/``) as an ``.opaltool``."""
    tool, module, class_name, source = load_tool(source_dir)
    verified = build_opaltool_package(
        tool,
        destination,
        entrypoint=f"{_TOOLS_PACKAGE}.{module}:{class_name}",
        implementation_files={f"src/{module}.py": source},
        fixture_files=load_fixtures(source_dir),
        signer=signer,
    )
    return verified.to_dict()


def check_source(source_dir: str | Path) -> dict[str, Any]:
    """Run the conformance harness on an authored directory in this process."""
    tool = load_tool(source_dir)[0]
    return run_conformance_sync(tool, load_fixtures(source_dir)).to_dict()


def check_built_package(path: str | Path, limits: IsolationLimits = IsolationLimits()) -> dict[str, Any]:
    """Check a package statically, then run its fixtures in clean neutral and Aurora environments."""
    static = check_package(path).to_dict()
    clean_room = clean_room_conformance(path, limits=limits)
    return {"passed": bool(static["passed"] and clean_room["passed"]), "static": static, "clean_room": clean_room}


def run_package(
    path: str | Path,
    inputs: list[Mapping[str, Any]],
    environment: str = "neutral",
    limits: IsolationLimits | None = None,
) -> dict[str, Any]:
    """Run a package's tool on ``inputs`` in an isolated worker."""
    return run_isolated(path, inputs, environment=environment, limits=limits or IsolationLimits()).to_dict()


def publish(
    path: str | Path, registry: ArtifactRegistry, trust_store: TrustStore, limits: IsolationLimits | None = None
) -> dict[str, Any]:
    """Run the clean room, evaluate every activation gate and publish only when all of them pass."""
    clean_room = clean_room_conformance(path, limits=limits or IsolationLimits())
    decision = evaluate_activation(path, trust_store, clean_room=clean_room)
    if not decision.allowed:
        return {"published": False, "activation": decision.to_dict()}
    record: PublishedArtifact = registry.publish(path, decision, clean_room)
    return {"published": True, "record": record.to_dict()}


def _read_inputs(path: str) -> list[Mapping[str, Any]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data if isinstance(data, list) else [data]


def _registry(args: argparse.Namespace) -> ArtifactRegistry:
    return ArtifactRegistry(DirectoryStorage(args.registry))


def _cmd_scaffold(args: argparse.Namespace) -> Any:
    return [str(path) for path in scaffold_tool(args.tool_id, args.name, args.directory)]


def _cmd_build(args: argparse.Namespace) -> Any:
    if bool(args.key) != bool(args.publisher):
        raise WorkshopError("--key and --publisher go together")
    signer = load_signer(args.key, args.publisher) if args.key else None
    return build(args.source, args.destination, signer)


def _cmd_test(args: argparse.Namespace) -> Any:
    return check_source(args.target) if Path(args.target).is_dir() else check_built_package(args.target)


def _cmd_run(args: argparse.Namespace) -> Any:
    return run_package(args.package, _read_inputs(args.inputs), args.environment)


def _cmd_export(args: argparse.Namespace) -> Any:
    return export_builtin_tool(args.tool_id, args.destination).to_dict()


def _cmd_publish(args: argparse.Namespace) -> Any:
    return publish(args.package, _registry(args), load_trust_store(args.trust_store))


def _cmd_enqueue(args: argparse.Namespace) -> Any:
    job_id = WorkerQueue(args.queue).enqueue(
        args.archive_sha256, _read_inputs(args.inputs), environment=args.environment
    )
    return {"job_id": job_id}


def _cmd_work(args: argparse.Namespace) -> Any:
    queue, registry, trust_store = WorkerQueue(args.queue), _registry(args), load_trust_store(args.trust_store)
    done: list[str] = []
    while True:
        job_id = work_once(queue, registry, trust_store)
        if job_id is None:
            break
        done.append(job_id)
        if args.once:
            break
    return {"jobs": done}


def _cmd_core_wheel(args: argparse.Namespace) -> Any:
    path, digest = build_core_wheel(Path(args.directory))
    return {"wheel": str(path), "sha256": digest}


def _cmd_status(args: argparse.Namespace) -> Any:
    return WorkerQueue(args.queue).status(args.job_id)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m modules.opal2.workshop", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    _add(sub, "scaffold", _cmd_scaffold, "tool_id", "name", "directory")
    build_cmd = _add(sub, "build", _cmd_build, "source", "destination")
    build_cmd.add_argument("--key", help="PEM Ed25519 private key; signs a spec 0.2 package")
    build_cmd.add_argument("--publisher", help="publisher id for the signature")
    _add(sub, "test", _cmd_test, "target")
    _add(sub, "run", _cmd_run, "package", "inputs").add_argument("--environment", default="neutral")
    _add(sub, "export", _cmd_export, "tool_id", "destination")
    publish_cmd = _add(sub, "publish", _cmd_publish, "package")
    publish_cmd.add_argument("--registry", required=True)
    publish_cmd.add_argument("--trust-store", required=True)
    enqueue_cmd = _add(sub, "enqueue", _cmd_enqueue, "archive_sha256", "inputs")
    enqueue_cmd.add_argument("--queue", required=True)
    enqueue_cmd.add_argument("--environment", default="neutral")
    work_cmd = _add(sub, "work", _cmd_work)
    for option in ("--queue", "--registry", "--trust-store"):
        work_cmd.add_argument(option, required=True)
    work_cmd.add_argument("--once", action="store_true", help="handle at most one job")
    _add(sub, "status", _cmd_status, "job_id").add_argument("--queue", required=True)
    _add(sub, "core-wheel", _cmd_core_wheel, "directory")
    return parser


def _add(sub: Any, name: str, handler: Callable[[argparse.Namespace], Any], *positionals: str) -> Any:
    command = sub.add_parser(name)
    for positional in positionals:
        command.add_argument(positional)
    command.set_defaults(handler=handler)
    return command


def main(argv: Sequence[str] | None = None) -> int:
    """Run one workshop command and print its result as JSON; exit 1 when a check fails or a step is refused."""
    args = _parser().parse_args(argv)
    try:
        result = args.handler(args)
    except (WorkshopError, ToolContractError, RegistryError, ValueError, OSError) as exc:
        print(json.dumps({"error": type(exc).__name__, "message": str(exc)}))
        return 1
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    failed = isinstance(result, Mapping) and (result.get("passed") is False or result.get("published") is False)
    return 1 if failed else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
