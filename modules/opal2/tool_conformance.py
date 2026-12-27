"""Full JSON-Schema conformance harness for OPAL2 tools and ``.opaltool`` packages (#1304, Phase 2 remainder).

The runtime contract (``tool_contract._validate_object``) checks only a small JSON-Schema subset so the portable
core needs no extra dependency. This harness is the full check the contract defers to:

- both manifest schemas must be valid Draft 2020-12 JSON Schemas;
- every fixture's input is validated against the full input schema, and a fixture that expects success must
  validate while one that declares ``"expect_error": "input"`` must not;
- an in-process run (built-in or locally authored tools only) executes each fixture through the foundry registry,
  validates the output against the full output schema, compares the fixture's ``expected`` subset, and, for tools
  that declare ``deterministic``, runs the fixture twice and compares the outputs;
- where the full schema rejects an input that the runtime subset validator accepts, the gap is reported.

``check_package`` checks a package's schemas and fixtures without extracting, importing or executing anything,
because ``.opaltool`` 0.1 is inspect-only. Its report says ``executed: false``.

If ``jsonschema`` is not installed, every check fails closed with ``OPC-S000`` rather than passing silently.
"""

from __future__ import annotations

import asyncio
import copy
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from .tool_contract import JsonObject, Opal2Tool, ToolContractError, ToolInputError, ToolManifest
from .tool_package import read_opaltool_fixtures
from .tool_registry import ToolRegistry

try:  # Optional dependency: the portable core does not need it, the harness does.
    from jsonschema import Draft202012Validator
    from jsonschema.exceptions import SchemaError
    from referencing import Registry
    from referencing.exceptions import NoSuchResource, Unresolvable
    from referencing.jsonschema import DRAFT202012

    JSONSCHEMA_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised only where jsonschema is absent
    Draft202012Validator = None  # type: ignore[assignment,misc]
    SchemaError = Exception  # type: ignore[assignment,misc]
    Unresolvable = Exception  # type: ignore[assignment,misc]
    JSONSCHEMA_AVAILABLE = False

EXPECT_INPUT_ERROR = "input"


@dataclass(frozen=True)
class ConformanceFinding:
    """One failed conformance check."""

    code: str
    message: str
    fixture: Optional[str] = None

    def to_dict(self) -> JsonObject:
        """Return the finding as JSON-compatible data."""
        return {"code": self.code, "message": self.message, "fixture": self.fixture}


@dataclass
class ConformanceReport:
    """Outcome of a conformance check; ``passed`` is true only when there are no findings."""

    tool_id: str
    tool_version: str
    executed: bool
    fixtures_checked: List[str] = field(default_factory=list)
    findings: List[ConformanceFinding] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        """Return True when every check passed and at least one fixture was checked."""
        return not self.findings and bool(self.fixtures_checked)

    def to_dict(self) -> JsonObject:
        """Return the report as JSON-compatible data."""
        return {
            "tool_id": self.tool_id,
            "tool_version": self.tool_version,
            "executed": self.executed,
            "passed": self.passed,
            "fixtures_checked": list(self.fixtures_checked),
            "findings": [finding.to_dict() for finding in self.findings],
        }


def _refuse_retrieval(uri: str):
    """Refuse every remote or file ``$ref``: inspecting a package must not reach the network or disk."""
    raise NoSuchResource(ref=uri)


def _validator(schema: Mapping[str, Any]):
    """Return a Draft 2020-12 validator that resolves only references inside the schema itself."""
    return Draft202012Validator(dict(schema), registry=Registry(retrieve=_refuse_retrieval))


_LITERAL_KEYWORDS = frozenset({"const", "enum", "default", "examples"})
_SCHEMA_MAP_KEYWORDS = frozenset({"properties", "patternProperties", "$defs", "definitions", "dependentSchemas"})


def _schema_nodes(node: Any) -> List[Mapping[str, Any]]:
    """Return every schema object in schema positions (literal data under const/enum/... is not walked)."""
    if isinstance(node, list):
        return [sub for item in node for sub in _schema_nodes(item)]
    if not isinstance(node, Mapping):
        return []
    nodes: List[Mapping[str, Any]] = [node]
    for key, value in node.items():
        nodes.extend(_child_nodes(key, value))
    return nodes


def _child_nodes(key: str, value: Any) -> List[Mapping[str, Any]]:
    """Return the schema objects under one keyword of a schema object."""
    if key in _LITERAL_KEYWORDS:
        return []
    if key in _SCHEMA_MAP_KEYWORDS and isinstance(value, Mapping):
        return [sub for item in value.values() for sub in _schema_nodes(item)]
    return _schema_nodes(value)


def _reference_problems(schema: Mapping[str, Any]) -> List[str]:
    """Return why a schema's references are unsupported or unresolvable in ``.opaltool`` 0.1.

    0.1 schemas are single, self-contained documents: embedded resources (``$id`` below the root) and dynamic
    references are not supported, so every ``$ref`` resolves against the root, and nothing is ever fetched.
    """
    nodes = _schema_nodes(schema)
    problems = [f"embedded schema resource ($id) is not supported: {n['$id']}" for n in nodes[1:] if "$id" in n]
    problems += [f"dynamic reference is not supported: {n['$dynamicRef']}" for n in nodes if "$dynamicRef" in n]
    refs = sorted({n["$ref"] for n in nodes if isinstance(n.get("$ref"), str)})
    return problems + [f"unresolvable or external reference: {ref}" for ref in _unresolved(schema, refs)]


def _is_schema(target: Any) -> bool:
    """Return True when a reference target is a valid Draft 2020-12 schema."""
    try:
        Draft202012Validator.check_schema(target)
    except SchemaError:
        return False
    return True


def _unresolved(schema: Mapping[str, Any], refs: List[str]) -> List[str]:
    """Return the refs that do not resolve to a schema inside the root; retrieval is refused."""
    resolver = Registry(retrieve=_refuse_retrieval).resolver_with_root(DRAFT202012.create_resource(dict(schema)))
    broken = []
    for ref in refs:
        try:
            if not _is_schema(resolver.lookup(ref).contents):
                broken.append(ref)
        except Unresolvable:
            broken.append(ref)
    return broken


class _SchemaResolutionError(Exception):
    """A reference could not be resolved while validating; never counts as an ordinary violation."""


def check_manifest_schemas(manifest: ToolManifest) -> List[ConformanceFinding]:
    """Return findings for manifest schemas that are not valid Draft 2020-12 JSON Schemas."""
    if not JSONSCHEMA_AVAILABLE:
        return [ConformanceFinding("OPC-S000", "jsonschema is not installed; full conformance cannot be checked")]
    findings = []
    for code, name, schema in (
        ("OPC-S001", "input_schema", manifest.input_schema),
        ("OPC-S002", "output_schema", manifest.output_schema),
    ):
        try:
            Draft202012Validator.check_schema(dict(schema))
        except SchemaError as exc:
            findings.append(ConformanceFinding(code, f"{name} is not a valid JSON Schema: {exc.message}"))
        else:
            findings.extend(ConformanceFinding("OPC-S003", f"{name}: {why}") for why in _reference_problems(schema))
    return findings


def _schema_errors(schema: Mapping[str, Any], value: Any) -> List[str]:
    """Return the full-schema validation messages for a value."""
    try:
        return sorted(error.message for error in _validator(schema).iter_errors(value))
    except Unresolvable as exc:
        raise _SchemaResolutionError(f"unresolvable reference (retrieval is disabled): {exc}") from exc


def _fixture_shape(name: str, fixture: Any) -> List[ConformanceFinding]:
    """Check that a fixture is an object with an input object and either an expected object or an input error."""
    if not isinstance(fixture, Mapping) or not isinstance(fixture.get("input"), Mapping):
        return [ConformanceFinding("OPC-F001", "fixture must be a JSON object with an object 'input'", name)]
    expect_error = fixture.get("expect_error")
    if expect_error is not None and expect_error != EXPECT_INPUT_ERROR:
        return [ConformanceFinding("OPC-F005", "expect_error may only be 'input'", name)]
    if expect_error is None and not isinstance(fixture.get("expected", {}), Mapping):
        return [ConformanceFinding("OPC-F003", "fixture 'expected' must be an object", name)]
    return []


def _undeclared_expectations(
    manifest: ToolManifest, name: str, expected: Mapping[str, Any]
) -> List[ConformanceFinding]:
    """Report expected output fields the output schema forbids."""
    schema = manifest.output_schema
    if schema.get("additionalProperties", True) is not False:
        return []
    return [
        ConformanceFinding("OPC-F004", f"expected field '{key}' is not declared by the output schema", name)
        for key in sorted(expected)
        if not _declares(schema, key)
    ]


def _declares(schema: Mapping[str, Any], key: str) -> bool:
    """Return whether ``properties`` or a ``patternProperties`` pattern (ECMA-style search) covers the key."""
    if key in schema.get("properties", {}):
        return True
    return any(_pattern_matches(pattern, key) for pattern in schema.get("patternProperties", {}))


def _pattern_matches(pattern: str, key: str) -> bool:
    """Return whether a schema pattern matches the key; an unparseable pattern matches nothing."""
    try:
        return re.search(pattern, key) is not None
    except re.error:
        return False


def check_fixture_static(manifest: ToolManifest, name: str, fixture: Any) -> List[ConformanceFinding]:
    """Check one fixture against the manifest's full schemas without running the tool."""
    shape = _fixture_shape(name, fixture)
    if shape:
        return shape
    try:
        errors = _schema_errors(manifest.input_schema, fixture["input"])
    except _SchemaResolutionError as exc:
        return [ConformanceFinding("OPC-S003", f"input_schema: {exc}", name)]
    if fixture.get("expect_error") == EXPECT_INPUT_ERROR:
        if not errors:
            return [ConformanceFinding("OPC-F006", "fixture expects an input error but its input is valid", name)]
        return []
    findings = [ConformanceFinding("OPC-F002", f"input violates the input schema: {msg}", name) for msg in errors]
    return findings + _undeclared_expectations(manifest, name, fixture.get("expected", {}))


def check_package(path: str | Path) -> ConformanceReport:
    """Verify an ``.opaltool`` package and check its schemas and fixtures statically; nothing is executed."""
    verified, fixtures = read_opaltool_fixtures(path)
    manifest = verified.tool_manifest
    report = ConformanceReport(manifest.tool_id, manifest.version, executed=False)
    report.findings.extend(check_manifest_schemas(manifest))
    if report.findings:
        return report
    if not fixtures:
        report.findings.append(ConformanceFinding("OPC-F000", "package carries no conformance fixtures"))
    for name, fixture in fixtures.items():
        report.fixtures_checked.append(name)
        report.findings.extend(check_fixture_static(manifest, name, fixture))
    return report


def _subset_mismatches(expected: Mapping[str, Any], output: Mapping[str, Any]) -> List[str]:
    """Return the expected keys whose values differ from (or are missing in) the output."""
    return sorted(key for key, value in expected.items() if key not in output or not _json_equal(output[key], value))


def _json_equal(left: Any, right: Any) -> bool:
    """Compare two JSON values the JSON way: true is not 1 and false is not 0, at any depth."""
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, Mapping) and isinstance(right, Mapping):
        return _mappings_equal(left, right)
    if isinstance(left, list) and isinstance(right, list):
        return _lists_equal(left, right)
    return left == right


def _lists_equal(left: List[Any], right: List[Any]) -> bool:
    """Compare two JSON arrays item by item with ``_json_equal``."""
    return len(left) == len(right) and all(_json_equal(a, b) for a, b in zip(left, right))


def _mappings_equal(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    """Compare two JSON objects key by key with ``_json_equal``."""
    return left.keys() == right.keys() and all(_json_equal(left[key], right[key]) for key in left)


async def _run_success_fixture(
    registry: ToolRegistry, tool: Opal2Tool, name: str, fixture: Mapping[str, Any]
) -> List[ConformanceFinding]:
    """Run a fixture that expects success and check output, expectations and determinism."""
    manifest = tool.manifest
    try:
        first = await _output_snapshot(registry, manifest.tool_id, fixture)
    except (ToolContractError, ValueError, TypeError) as exc:
        return [ConformanceFinding("OPC-R001", f"tool refused or failed a valid input: {exc}", name)]
    findings = _output_findings(manifest, name, first)
    for key in _subset_mismatches(fixture.get("expected", {}), first):
        findings.append(ConformanceFinding("OPC-R003", f"output field '{key}' does not match the fixture", name))
    if manifest.deterministic:
        findings.extend(await _check_rerun(registry, manifest.tool_id, name, fixture, first))
    return findings


def _output_findings(manifest: ToolManifest, name: str, output: JsonObject) -> List[ConformanceFinding]:
    """Check an output against the full output schema; a resolution failure is its own finding."""
    try:
        errors = _schema_errors(manifest.output_schema, output)
    except _SchemaResolutionError as exc:
        return [ConformanceFinding("OPC-S003", f"output_schema: {exc}", name)]
    return [ConformanceFinding("OPC-R002", f"output violates the output schema: {msg}", name) for msg in errors]


async def _output_snapshot(registry: ToolRegistry, tool_id: str, fixture: Mapping[str, Any]) -> JsonObject:
    """Run the fixture input and return a deep copy of the output, independent of any tool state."""
    return copy.deepcopy((await registry.run(tool_id, copy.deepcopy(dict(fixture["input"])))).output)


async def _check_rerun(
    registry: ToolRegistry, tool_id: str, name: str, fixture: Mapping[str, Any], first: JsonObject
) -> List[ConformanceFinding]:
    """Rerun a deterministic tool and report a failure or a different output."""
    try:
        second = await _output_snapshot(registry, tool_id, fixture)
    except (ToolContractError, ValueError, TypeError) as exc:
        return [ConformanceFinding("OPC-R004", f"deterministic tool failed when rerun: {exc}", name)]
    if not _json_equal(second, first):
        return [ConformanceFinding("OPC-R004", "deterministic tool returned different outputs", name)]
    return []


async def _run_error_fixture(registry: ToolRegistry, tool: Opal2Tool, name: str, fixture: Mapping[str, Any]):
    """Run a fixture that expects an input error; report when the runtime accepts what the schema rejects."""
    try:
        await registry.run(tool.manifest.tool_id, dict(fixture["input"]))
    except ToolInputError:
        return []
    except (ToolContractError, ValueError, TypeError) as exc:
        return [ConformanceFinding("OPC-R005", f"invalid input failed with the wrong error: {exc}", name)]
    return [
        ConformanceFinding("OPC-V001", "the runtime accepted an input the full input schema rejects", name),
    ]


async def run_conformance(tool: Opal2Tool, fixtures: Mapping[str, Any]) -> ConformanceReport:
    """Check a built-in or locally authored tool in process: schemas, fixtures, outputs and determinism."""
    manifest = tool.manifest
    report = ConformanceReport(manifest.tool_id, manifest.version, executed=True)
    report.findings.extend(check_manifest_schemas(manifest))
    if report.findings:
        return report
    if not fixtures:
        report.findings.append(ConformanceFinding("OPC-F000", "no conformance fixtures were supplied"))
    registry = ToolRegistry((tool,))
    for name in sorted(fixtures):
        fixture = fixtures[name]
        report.fixtures_checked.append(name)
        static = check_fixture_static(manifest, name, fixture)
        report.findings.extend(static)
        if static:
            continue
        runner = _run_error_fixture if fixture.get("expect_error") else _run_success_fixture
        report.findings.extend(await runner(registry, tool, name, fixture))
    return report


def run_conformance_sync(tool: Opal2Tool, fixtures: Mapping[str, Any]) -> ConformanceReport:
    """Run ``run_conformance`` from synchronous code (CLI, tests)."""
    return asyncio.run(run_conformance(tool, fixtures))


def builtin_conformance() -> Dict[str, ConformanceReport]:
    """Run the harness over every package-enabled built-in tool with its shipped fixtures."""
    from .tools.regex_workshop import REGEX_WORKSHOP_FIXTURES, RegexWorkshopTool

    tool = RegexWorkshopTool()
    return {tool.manifest.tool_id: run_conformance_sync(tool, REGEX_WORKSHOP_FIXTURES)}


def main(argv: Optional[List[str]] = None) -> int:
    """Check packages given on the command line, or the built-in tools when none are given; exit 1 on failure."""
    import json
    import sys

    paths = sys.argv[1:] if argv is None else argv
    reports = [check_package(path) for path in paths] if paths else list(builtin_conformance().values())
    print(json.dumps([report.to_dict() for report in reports], indent=2, sort_keys=True))
    return 0 if all(report.passed for report in reports) else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
