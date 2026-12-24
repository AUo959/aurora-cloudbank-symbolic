"""Build the neutral OPAL2 core as an independent ``opal2-core`` wheel (#1304, Phase 4).

The neutral core is ``tool_contract.py``: the module the clean-room ``neutral``
environment stages next to a package's tool. This builder packages that same
file, byte for byte, as ``opal2_core.contract`` so other runtimes can host
OPAL2 tools without this repository. There is one source of truth; the wheel
is a build output, never a second copy.

The build is deterministic (fixed timestamps and member order) and refuses a
core that imports anything outside the Python standard library.
"""

from __future__ import annotations

import ast
import base64
import hashlib
import sys
from pathlib import Path
from typing import Dict, List, Tuple
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

CORE_SOURCE = Path(__file__).resolve().parent / "tool_contract.py"
DISTRIBUTION = "opal2_core"
CORE_VERSION = "0.1.0"
PUBLIC_NAMES = (
    "JsonObject",
    "Opal2Tool",
    "ToolContractError",
    "ToolExecutionContext",
    "ToolInputError",
    "ToolManifest",
    "ToolOutputError",
    "ToolRunResult",
    "json_ready",
)


class CorePackageError(ValueError):
    """Raised when the neutral core cannot be packaged as an independent wheel."""


def core_imports(source: bytes) -> List[str]:
    """Return the top-level module names the core source imports."""
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                raise CorePackageError("OPK-K001 the neutral core must not use relative imports")
            names.add((node.module or "").split(".")[0])
    return sorted(names)


def _check_standalone(source: bytes) -> None:
    foreign = [name for name in core_imports(source) if name not in sys.stdlib_module_names]
    if foreign:
        raise CorePackageError(f"OPK-K002 the neutral core imports non-stdlib modules: {', '.join(foreign)}")


def _init_source() -> bytes:
    lines = ['"""Neutral OPAL2 tool contract, packaged from the OPAL2 foundry."""', ""]
    lines.append(f"from .contract import {', '.join(PUBLIC_NAMES)}")
    lines += ["", f'__version__ = "{CORE_VERSION}"', f"__all__ = {list(PUBLIC_NAMES)!r}", ""]
    return "\n".join(lines).encode("utf-8")


def _dist_info(files: Dict[str, bytes]) -> Dict[str, bytes]:
    info = f"{DISTRIBUTION}-{CORE_VERSION}.dist-info"
    metadata = (
        "Metadata-Version: 2.1\n"
        "Name: opal2-core\n"
        f"Version: {CORE_VERSION}\n"
        "Summary: Neutral OPAL2 tool contract (standard library only)\n"
        "Requires-Python: >=3.10\n"
    )
    wheel = "Wheel-Version: 1.0\nGenerator: opal2-core-builder\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    members = dict(files)
    members[f"{info}/METADATA"] = metadata.encode("utf-8")
    members[f"{info}/WHEEL"] = wheel.encode("utf-8")
    record = [f"{name},sha256={_record_digest(data)},{len(data)}" for name, data in members.items()]
    record.append(f"{info}/RECORD,,")
    members[f"{info}/RECORD"] = ("\n".join(record) + "\n").encode("utf-8")
    return members


def _record_digest(data: bytes) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")


def build_core_wheel(destination_dir: Path, source: Path = CORE_SOURCE) -> Tuple[Path, str]:
    """Write the ``opal2-core`` wheel into ``destination_dir`` and return its path and SHA-256."""
    core = Path(source).read_bytes()
    _check_standalone(core)
    members = _dist_info({f"{DISTRIBUTION}/__init__.py": _init_source(), f"{DISTRIBUTION}/contract.py": core})
    target = Path(destination_dir) / f"{DISTRIBUTION}-{CORE_VERSION}-py3-none-any.whl"
    target.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(target, "w") as archive:
        for name, data in members.items():
            info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, data)
    return target, hashlib.sha256(target.read_bytes()).hexdigest()
