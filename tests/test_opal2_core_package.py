"""Tests for the independent ``opal2-core`` wheel built from the neutral contract (#1304, Phase 4)."""

import json
import subprocess
import sys
from zipfile import ZipFile

import pytest

from modules.opal2.core_package import CORE_SOURCE, CorePackageError, build_core_wheel, core_imports
from modules.opal2.workshop import main

PROBE = """
import asyncio, json, sys
import opal2_core
from opal2_core import JsonObject, Opal2Tool, ToolExecutionContext, ToolManifest


class Echo(Opal2Tool):
    manifest = ToolManifest(
        tool_id="acme.text.echo",
        name="Echo",
        version="0.1.0",
        description="Echo text.",
        capabilities=("text.echo",),
        input_schema={"type": "object", "required": ["text"], "properties": {"text": {"type": "string"}}},
        output_schema={"type": "object", "required": ["text"], "properties": {"text": {"type": "string"}}},
    )

    async def run(self, payload: JsonObject, context: ToolExecutionContext) -> JsonObject:
        return {"text": payload["text"]}


tool = Echo()
tool.validate_input({"text": "Orion"})
output = asyncio.run(tool.run({"text": "Orion"}, ToolExecutionContext(policy_profile="neutral")))
tool.validate_output(output)
foreign = sorted(name for name in sys.modules if name.split(".")[0] in ("modules", "src", "api"))
print(json.dumps({"version": opal2_core.__version__, "output": output, "foreign": foreign}))
"""


@pytest.mark.unit
@pytest.mark.opal2
def test_core_wheel_is_deterministic_and_carries_the_contract_unchanged(tmp_path):
    """Two builds are byte-identical and the wheel's contract is the repository's neutral core."""
    first, digest = build_core_wheel(tmp_path / "a")
    _, again = build_core_wheel(tmp_path / "b")
    assert digest == again
    with ZipFile(first) as wheel:
        assert wheel.read("opal2_core/contract.py") == CORE_SOURCE.read_bytes()
        record = wheel.read("opal2_core-0.1.0.dist-info/RECORD").decode("utf-8")
    assert "opal2_core/contract.py,sha256=" in record
    assert all(name in sys.stdlib_module_names for name in core_imports(CORE_SOURCE.read_bytes()))


@pytest.mark.unit
@pytest.mark.opal2
def test_core_wheel_hosts_a_tool_without_this_repository(tmp_path):
    """A clean interpreter with only the wheel on its path runs a tool and loads nothing from Aurora."""
    wheel, _ = build_core_wheel(tmp_path)
    probe = tmp_path / "probe.py"
    probe.write_text(PROBE, encoding="utf-8")
    code = f"import sys; sys.path[:0] = [{str(wheel)!r}]; exec(open({str(probe)!r}).read())"
    done = subprocess.run(
        [sys.executable, "-I", "-S", "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert report == {"version": "0.1.0", "output": {"text": "Orion"}, "foreign": []}


@pytest.mark.unit
@pytest.mark.opal2
def test_core_wheel_refuses_a_core_that_is_not_standalone(tmp_path):
    """The builder refuses relative imports and non-stdlib dependencies in the core."""
    relative = tmp_path / "relative.py"
    relative.write_text("from .tool_policy import PolicyAdapter\n", encoding="utf-8")
    with pytest.raises(CorePackageError, match="OPK-K001"):
        build_core_wheel(tmp_path / "out", relative)
    foreign = tmp_path / "foreign.py"
    foreign.write_text("import json\nimport yaml\n", encoding="utf-8")
    with pytest.raises(CorePackageError, match="OPK-K002 .*yaml"):
        build_core_wheel(tmp_path / "out", foreign)


@pytest.mark.unit
@pytest.mark.opal2
def test_workshop_builds_the_core_wheel(tmp_path, capsys):
    """``core-wheel`` writes the wheel and prints its digest."""
    assert main(["core-wheel", str(tmp_path)]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["wheel"].endswith("opal2_core-0.1.0-py3-none-any.whl") and len(printed["sha256"]) == 64
