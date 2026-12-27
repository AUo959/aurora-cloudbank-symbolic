"""Tests for the OPAL2 conformance harness and authoring scaffold (#1304, Phase 2 remainder)."""

import json

import pytest

from modules.opal2.tool_conformance import (
    builtin_conformance,
    check_fixture_static,
    check_manifest_schemas,
    check_package,
    main,
    run_conformance_sync,
)
from modules.opal2.tool_contract import JsonObject, Opal2Tool, ToolContractError, ToolExecutionContext, ToolManifest
from modules.opal2.tool_package import build_opaltool_package, export_builtin_tool
from modules.opal2.tool_scaffold import load_fixtures, module_name_for, scaffold_tool
from modules.opal2.tools.regex_workshop import REGEX_WORKSHOP_FIXTURES, RegexWorkshopTool
from modules.opal2.workshop import load_tool

pytestmark = [pytest.mark.unit, pytest.mark.opal2]

INPUT = {
    "type": "object",
    "required": ["text"],
    "additionalProperties": False,
    "properties": {"text": {"type": "string", "minLength": 2}},
}
OUTPUT = {
    "type": "object",
    "required": ["length"],
    "additionalProperties": False,
    "properties": {"length": {"type": "integer"}},
}


class _Tool(Opal2Tool):
    """A configurable test tool."""

    def __init__(self, output=None, deterministic=True, input_schema=None, output_schema=None):
        self.manifest = ToolManifest(
            "test.conformance.tool",
            "Test tool",
            "1.0.0",
            "",
            ("test",),
            input_schema or INPUT,
            output_schema or OUTPUT,
            deterministic=deterministic,
        )
        self._output = output
        self._calls = 0

    async def run(self, payload: JsonObject, context: ToolExecutionContext) -> JsonObject:
        """Return the configured output, or the text length."""
        self._calls += 1
        if callable(self._output):
            return self._output(self._calls)
        return self._output if self._output is not None else {"length": len(payload["text"])}


def _codes(report):
    """Return the finding codes of a report."""
    return [finding.code for finding in report.findings]


def test_the_shipped_builtin_tool_conforms():
    """The package-enabled regex workshop passes its own fixtures, including the expected input error."""
    report = builtin_conformance()["opal2.regex.workshop"]
    assert report.passed, report.to_dict()
    assert report.executed is True
    assert report.fixtures_checked == sorted(REGEX_WORKSHOP_FIXTURES)


def test_an_invalid_schema_fails_before_any_fixture_runs():
    """A manifest schema that is not valid JSON Schema is reported and nothing runs."""
    tool = _Tool(input_schema={"type": "object", "properties": {"text": {"type": "strng"}}})
    assert [f.code for f in check_manifest_schemas(tool.manifest)] == ["OPC-S001"]
    report = run_conformance_sync(tool, {"fixtures/a.json": {"input": {"text": "ab"}}})
    assert _codes(report) == ["OPC-S001"] and tool._calls == 0


@pytest.mark.parametrize(
    "fixture, code",
    [
        ("not an object", "OPC-F001"),
        ({"input": [1]}, "OPC-F001"),
        ({"input": {"text": "ab"}, "expected": []}, "OPC-F003"),
        ({"input": {"text": "ab"}, "expect_error": "output"}, "OPC-F005"),
        ({"input": {"text": "a"}}, "OPC-F002"),
        ({"input": {"text": "ab"}, "expected": {"size": 2}}, "OPC-F004"),
        ({"input": {"text": "ab"}, "expect_error": "input"}, "OPC-F006"),
    ],
)
def test_fixtures_are_checked_against_the_full_schema(fixture, code):
    """Malformed fixtures, schema-invalid inputs, undeclared expectations and wrong error claims are reported."""
    assert code in [f.code for f in check_fixture_static(_Tool().manifest, "fixtures/x.json", fixture)]


def test_external_references_are_reported_and_never_fetched(monkeypatch):
    """A remote $ref is a static finding, and validation refuses to retrieve it."""
    import urllib.request

    def _no_network(*args, **kwargs):
        raise AssertionError("the harness must not fetch schemas")

    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    schema = {"type": "object", "properties": {"text": {"$ref": "http://127.0.0.1:9/s.json"}}}
    tool = _Tool(input_schema=schema)
    assert [f.code for f in check_manifest_schemas(tool.manifest)] == ["OPC-S003"]
    findings = check_fixture_static(tool.manifest, "fixtures/r.json", {"input": {"text": "ab"}})
    assert [f.code for f in findings] == ["OPC-S003"] and "retrieval is disabled" in findings[0].message


def test_broken_local_refs_fail_and_literal_refs_do_not():
    """A missing local $ref is a schema finding; a $ref-shaped literal under const is data, not a reference."""
    broken = _Tool(input_schema={"type": "object", "properties": {"x": {"$ref": "#/$defs/missing"}}})
    assert [f.code for f in check_manifest_schemas(broken.manifest)] == ["OPC-S003"]
    assert _codes(run_conformance_sync(broken, {"fixtures/e.json": {"input": {"x": 1}, "expect_error": "input"}})) == [
        "OPC-S003"
    ]
    literal = {"type": "object", "properties": {"x": {"const": {"$ref": "literal text"}}, "$ref": {"type": "string"}}}
    assert check_manifest_schemas(_Tool(input_schema=literal).manifest) == []
    local = {"type": "object", "$defs": {"t": {"type": "string"}}, "properties": {"text": {"$ref": "#/$defs/t"}}}
    assert check_manifest_schemas(_Tool(input_schema=local).manifest) == []


@pytest.mark.parametrize("ref", ["#/title", "#/required", "#/x-bad"])
def test_a_ref_to_something_that_is_not_a_schema_is_a_finding(ref):
    """A $ref that resolves to plain data used to pass, then crash the fixture check."""
    schema = {
        "type": "object",
        "title": "Text field",
        "required": ["text"],
        "x-bad": {"type": 5},
        "properties": {"text": {"$ref": ref}},
    }
    tool = _Tool(input_schema=schema)
    assert [f.code for f in check_manifest_schemas(tool.manifest)] == ["OPC-S003"]
    assert _codes(run_conformance_sync(tool, {"fixtures/a.json": {"input": {"text": "hi"}}})) == ["OPC-S003"]


def test_embedded_resources_and_dynamic_refs_are_outside_0_1():
    """$id below the root and $dynamicRef are reported as unsupported, so no negative fixture can absorb them."""
    embedded = {"type": "object", "properties": {"x": {"$id": "child", "$defs": {"t": {}}, "$ref": "#/$defs/t"}}}
    dynamic = {"type": "object", "properties": {"x": {"$dynamicRef": "#/$defs/missing"}}}
    for schema in (embedded, dynamic):
        tool = _Tool(input_schema=schema)
        assert "OPC-S003" in [f.code for f in check_manifest_schemas(tool.manifest)]
        report = run_conformance_sync(tool, {"fixtures/e.json": {"input": {"x": 1}, "expect_error": "input"}})
        assert not report.passed and "OPC-S003" in _codes(report)


def test_a_resolution_failure_never_satisfies_a_negative_fixture(monkeypatch):
    """If validation hits an unresolvable reference, the fixture gets OPC-S003, not an accepted input error."""
    import modules.opal2.tool_conformance as conformance

    def _raise(schema, value):
        raise conformance._SchemaResolutionError("unresolvable reference")

    monkeypatch.setattr(conformance, "_schema_errors", _raise)
    fixture = {"input": {"text": "ab"}, "expect_error": "input"}
    assert [f.code for f in check_fixture_static(_Tool().manifest, "fixtures/n.json", fixture)] == ["OPC-S003"]


def test_pattern_properties_declare_expected_fields():
    """An expected key matched by patternProperties is declared even with additionalProperties false."""
    schema = {"type": "object", "additionalProperties": False, "patternProperties": {"^label_": {"type": "string"}}}
    tool = _Tool(output_schema=schema)
    fixture = {"input": {"text": "ab"}, "expected": {"label_a": "x"}}
    assert check_fixture_static(tool.manifest, "fixtures/p.json", fixture) == []
    fixture["expected"] = {"other": "x"}
    assert [f.code for f in check_fixture_static(tool.manifest, "fixtures/p.json", fixture)] == ["OPC-F004"]


def test_the_harness_finds_the_runtime_validators_gaps():
    """minLength is outside the runtime subset, so the runtime accepts what the full schema rejects."""
    report = run_conformance_sync(_Tool(), {"fixtures/short.json": {"input": {"text": "a"}, "expect_error": "input"}})
    assert _codes(report) == ["OPC-V001"]


def test_output_expectations_and_determinism_are_checked():
    """A wrong expected value, an output outside the schema and a nondeterministic tool are each reported."""
    fixtures = {"fixtures/a.json": {"input": {"text": "abc"}, "expected": {"length": 4}}}
    assert _codes(run_conformance_sync(_Tool(), fixtures)) == ["OPC-R003"]
    changing = _Tool(output=lambda calls: {"length": calls})
    assert "OPC-R004" in _codes(run_conformance_sync(changing, {"fixtures/a.json": {"input": {"text": "ab"}}}))
    loose = _Tool(
        output={"length": 1}, output_schema={**OUTPUT, "properties": {"length": {"type": "integer", "minimum": 2}}}
    )
    assert "OPC-R002" in _codes(run_conformance_sync(loose, {"fixtures/a.json": {"input": {"text": "ab"}}}))


def test_reruns_compare_snapshots_and_report_failures():
    """A tool returning shared mutable state, or failing on its second run, is reported rather than passed."""

    class _Growing(_Tool):
        def __init__(self):
            super().__init__(output_schema={"type": "object"})
            self.items = []

        async def run(self, payload, context):
            self.items.append(1)
            if len(self.items) > 1 and payload["text"] == "boom":
                raise ValueError("second run fails")
            return {"items": self.items}

    shared = run_conformance_sync(_Growing(), {"fixtures/a.json": {"input": {"text": "ab"}}})
    assert _codes(shared) == ["OPC-R004"]
    failing = run_conformance_sync(_Growing(), {"fixtures/b.json": {"input": {"text": "boom"}}})
    assert _codes(failing) == ["OPC-R004"] and "rerun" in failing.findings[0].message


def test_booleans_are_not_numbers_when_comparing_outputs():
    """true vs 1 is a mismatch for expectations and for the determinism rerun."""
    loose = {"type": "object"}
    flipping = _Tool(output=lambda calls: {"value": True if calls % 2 else 1}, output_schema=loose)
    assert "OPC-R004" in _codes(run_conformance_sync(flipping, {"fixtures/a.json": {"input": {"text": "ab"}}}))
    steady = _Tool(output={"value": True}, output_schema=loose)
    fixture = {"input": {"text": "ab"}, "expected": {"value": 1}}
    assert _codes(run_conformance_sync(steady, {"fixtures/b.json": fixture})) == ["OPC-R003"]


def test_no_fixtures_is_not_a_pass():
    """A tool with no fixtures does not pass."""
    report = run_conformance_sync(_Tool(), {})
    assert not report.passed and _codes(report) == ["OPC-F000"]


def test_a_package_is_checked_without_running_anything(tmp_path):
    """The exported regex package conforms statically and the report says nothing was executed."""
    path = tmp_path / "regex.opaltool"
    export_builtin_tool("opal2.regex.workshop", path)
    report = check_package(path)
    assert report.passed and report.executed is False
    assert main([str(path)]) == 0


def test_a_package_with_a_bad_fixture_fails(tmp_path, capsys):
    """A packaged fixture whose input breaks the schema fails the static check and the CLI exits 1."""
    path = tmp_path / "bad.opaltool"
    build_opaltool_package(
        _Tool(),
        path,
        entrypoint="example.tool:Tool",
        implementation_files={"src/tool.py": "VALUE = 1\n"},
        fixture_files={"fixtures/short.json": {"input": {"text": "a"}}},
    )
    assert _codes(check_package(path)) == ["OPC-F002"]
    assert main([str(path)]) == 1
    assert json.loads(capsys.readouterr().out)[0]["passed"] is False


def test_the_scaffold_writes_a_tool_that_conforms(tmp_path):
    """A freshly scaffolded tool imports, runs and passes its own fixtures."""
    root = tmp_path / "echo"
    written = scaffold_tool("acme.text.echo", "Acme Echo", root)
    assert [p.name for p in written] == ["acme_text_echo.py", "basic.json", "rejects_missing_text.json"]
    tool = load_tool(root)[0]
    assert type(tool).__name__ == "AcmeTextEchoTool"
    report = run_conformance_sync(tool, load_fixtures(root))
    assert report.passed, report.to_dict()


def test_the_scaffold_refuses_bad_ids_and_existing_paths(tmp_path):
    """Invalid tool IDs, IDs that map to no module name, and existing destinations are refused."""
    with pytest.raises(ToolContractError):
        scaffold_tool("Bad ID", "x", tmp_path / "a")
    with pytest.raises(ToolContractError):
        scaffold_tool("9tool", "x", tmp_path / "b")
    with pytest.raises(ToolContractError):
        scaffold_tool("acme.echo", "x", tmp_path)
    assert module_name_for("acme.text-echo") == "acme_text_echo"


def test_the_regex_workshop_still_exports_the_shared_fixtures(tmp_path):
    """The exported package carries the same fixtures the harness runs."""
    receipt = export_builtin_tool("opal2.regex.workshop", tmp_path / "r.opaltool")
    files = receipt.package_manifest["integrity"]["files"]
    assert set(REGEX_WORKSHOP_FIXTURES) <= set(files)
    assert RegexWorkshopTool().manifest.tool_id == receipt.tool_manifest.tool_id
