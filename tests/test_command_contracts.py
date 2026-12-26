"""Tests for typed command operation contracts (issue #1373, phases 1 and 8)."""

import copy
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from aurora.core.command_grammar import AuroraCommandCatalog, AuroraCommandGrammar  # noqa: E402
from aurora.core.command_grammar.contracts import (  # noqa: E402
    DEFAULT_CONTRACTS,
    GATED_CLASSES,
    CommandContract,
    CommandContractRegistry,
    CommandRequest,
    GatedHandler,
    OperationClass,
    validate_contract,
)

READER = frozenset({"continuity:read", "continuity:export", "continuity:checkpoint"})
WRITER = READER | {"continuity:write"}
STATE = {"tenant": "aurora", "anchors": ["ORION", "HALO"]}


def _request(head, permissions=READER, **kw):
    """Return a request from olivia.nguyen in the aurora tenant."""
    return CommandRequest(head=head, actor="olivia.nguyen", permissions=permissions, tenant="aurora", **kw)


@pytest.mark.unit
def test_every_default_contract_conforms():
    """Each shipped contract names a real catalog command and passes validation."""
    catalog = AuroraCommandCatalog()
    for contract in DEFAULT_CONTRACTS:
        assert validate_contract(contract, catalog) == [], contract.command_id


@pytest.mark.unit
def test_grammar_still_parses_contracted_commands():
    """The grammar and catalog are unchanged by the contract layer."""
    grammar = AuroraCommandGrammar()
    for contract in DEFAULT_CONTRACTS:
        assert grammar.parse(contract.command_id).is_valid, contract.command_id


@pytest.mark.unit
def test_gated_contracts_need_approval_dry_run_and_rollback():
    """Mutating, destructive and canonicalizing contracts default to dry run with approval and rollback."""
    gated = [c for c in DEFAULT_CONTRACTS if c.operation_class in GATED_CLASSES]
    assert {c.command_id for c in gated} >= {"RESTOREMAP", "TAGPATCH", "THREADSYNC", "RESETCORE", "BUP"}
    for contract in gated:
        assert contract.requires_approval, contract.command_id
        assert contract.dry_run_default, contract.command_id
        assert contract.rollback, contract.command_id


@pytest.mark.unit
def test_invalid_contracts_are_reported():
    """Unknown heads, report-only effects and ungated mutation are each found."""
    catalog = AuroraCommandCatalog()
    base = DEFAULT_CONTRACTS[0]
    unknown = CommandContract(**{**base.__dict__, "command_id": "NOTACOMMAND"})
    noisy = CommandContract(**{**base.__dict__, "effects": ("state_mutation",)})
    ungated = CommandContract(
        **{**base.__dict__, "operation_class": OperationClass.DESTRUCTIVE, "prohibited_effects": ()}
    )
    assert any(p.startswith("CON-C001") for p in validate_contract(unknown, catalog))
    assert any(p.startswith("CON-R001") for p in validate_contract(noisy, catalog))
    codes = {p.split()[0] for p in validate_contract(ungated, catalog)}
    assert codes >= {"CON-G001", "CON-G002", "CON-G003"}


@pytest.mark.unit
def test_unsupported_alias_fails_clearly():
    """A catalog command without a contract is refused, never simulated."""
    receipt = CommandContractRegistry().run(_request("THREADWAKE"), STATE)
    assert receipt["status"] == "refused"
    assert receipt["error"] == "CMD-E001"
    assert receipt["executed"] is False


@pytest.mark.unit
def test_unknown_head_fails_clearly():
    """A head the catalog does not know is refused."""
    assert CommandContractRegistry().run(_request("SUMMONRESONANCE"), STATE)["error"] == "CMD-E001"


@pytest.mark.unit
def test_contract_without_handler_runs_nothing():
    """A contracted command with no handler reports not_executed and no checks."""
    receipt = CommandContractRegistry().run(_request("DIAGNOW", inputs={"scope": "all"}), STATE)
    assert receipt["status"] == "not_executed"
    assert receipt["error"] == "CMD-E005"
    assert receipt["checks_ran"] == []


@pytest.mark.unit
def test_request_ids_are_unique():
    """Every request gets its own ID."""
    registry = CommandContractRegistry()
    ids = {registry.run(_request("DIAGNOW", inputs={"scope": "all"}), STATE)["request_id"] for _ in range(5)}
    assert len(ids) == 5
    assert all(uuid.UUID(i) for i in ids)


@pytest.mark.unit
@pytest.mark.parametrize(
    "request_kw,code",
    [
        ({"permissions": frozenset()}, "CMD-E002"),
        ({"inputs": {}}, "CMD-E003"),
    ],
)
def test_permission_and_input_checks(request_kw, code):
    """Missing permissions or inputs refuse the request."""
    kw = {"inputs": {"scope": "all"}, **request_kw}
    assert CommandContractRegistry().run(_request("TAGTRACE", **kw), STATE)["error"] == code


@pytest.mark.unit
def test_cross_tenant_refused():
    """A request for another tenant's state is refused."""
    receipt = CommandContractRegistry().run(_request("TAGTRACE", inputs={"scope": "all"}), {"tenant": "other"})
    assert receipt["error"] == "CMD-E006"


@pytest.mark.unit
def test_gated_command_defaults_to_dry_run():
    """RESTOREMAP plans a dry run by default and changes nothing."""
    receipt = CommandContractRegistry().run(
        _request("RESTOREMAP", permissions=WRITER, inputs={"target": "anchors", "change_set": "-"}), STATE
    )
    assert receipt["status"] == "dry_run_planned"
    assert receipt["planned_effects"] == ["state_mutation"]
    assert receipt["executed"] is False


@pytest.mark.unit
def test_gated_execution_without_approval_refused():
    """Asking to run a gated command for real without approval is refused."""
    request = _request("RESETCORE", permissions=WRITER, inputs={"target": "core", "change_set": "-"}, dry_run=False)
    assert CommandContractRegistry().run(request, STATE)["error"] == "CMD-E004"


@pytest.mark.unit
def test_gated_execution_with_approval_still_has_no_handler():
    """Even approved, a gated command runs nothing in phase 1."""
    request = _request(
        "TAGPATCH", permissions=WRITER, inputs={"target": "t", "change_set": "-"}, dry_run=False, approval_ref="a"
    )
    assert CommandContractRegistry().run(request, STATE)["status"] == "not_executed"


@pytest.mark.unit
def test_gated_handler_registration_refused():
    """A plain handler cannot be registered for a gated command."""
    with pytest.raises(ValueError):
        CommandContractRegistry(handlers={"RESETCORE": lambda inputs, state: {}})


@pytest.mark.unit
def test_report_handler_reports_only_checks_that_ran():
    """A report handler's checks become the receipt evidence; state is unchanged."""
    registry = CommandContractRegistry(handlers={"DIAGNOW": lambda i, s: {"checks_ran": ["catalog_loaded"]}})
    before = copy.deepcopy(STATE)
    receipt = registry.run(_request("DIAGNOW", inputs={"scope": "all"}), STATE)
    assert receipt["status"] == "completed"
    assert receipt["checks_ran"] == ["catalog_loaded"]
    assert receipt["state_digest_before"] == receipt["state_digest_after"]
    assert STATE == before


@pytest.mark.unit
def test_report_handler_without_evidence_is_not_success():
    """Status text without checks or a result is reported as no_evidence."""
    registry = CommandContractRegistry(handlers={"DIAGNOW": lambda i, s: {"status": "all systems aligned"}})
    assert registry.run(_request("DIAGNOW", inputs={"scope": "all"}), STATE)["status"] == "no_evidence"


@pytest.mark.unit
def test_report_handler_cannot_mutate_state():
    """Report handlers get a read-only view; a write attempt raises."""

    def writer(inputs, state):
        state["anchors"] = []
        return {}

    registry = CommandContractRegistry(handlers={"TAGTRACE": writer})
    request = _request("TAGTRACE", inputs={"scope": "all"})
    with pytest.raises(TypeError):
        registry.run(request, STATE)


@pytest.mark.unit
def test_report_handler_reporting_effects_refused():
    """A report-only handler that reports effects is refused."""
    registry = CommandContractRegistry(handlers={"TAGTRACE": lambda i, s: {"effects": ["state_mutation"]}})
    receipt = registry.run(_request("TAGTRACE", inputs={"scope": "all"}), STATE)
    assert receipt["status"] == "refused"
    assert receipt["error"] == "CON-R001"


@pytest.mark.unit
def test_lockmem_does_not_claim_model_memory_freeze():
    """LOCKMEM is a checkpoint request and says it does not freeze model memory."""
    contract = CommandContractRegistry().contract_for("LOCKMEM")
    assert contract.operation_class == OperationClass.CHECKPOINT_REQUEST
    assert "model_memory_freeze_claim" in contract.prohibited_effects
    assert any("does not freeze model memory" in text for text in contract.limitations)


@pytest.mark.unit
def test_export_contracts_never_write_source():
    """EXPORTTHREAD and T1 are export requests that prohibit source mutation."""
    registry = CommandContractRegistry()
    for head in ("EXPORTTHREAD", "T1"):
        contract = registry.contract_for(head)
        assert contract.operation_class == OperationClass.EXPORT_REQUEST
        assert "source_mutation" in contract.prohibited_effects


def _gated_request(dry_run, approval_ref=None):
    """Return a TAGPATCH request from a writer."""
    inputs = {"target": "t", "change_set": "c"}
    return _request("TAGPATCH", permissions=WRITER, inputs=inputs, dry_run=dry_run, approval_ref=approval_ref)


def _gated_registry(plan=None, apply=None, calls=None):
    """Return a registry whose TAGPATCH is a recording GatedHandler."""
    calls = [] if calls is None else calls

    def default_plan(inputs, state):
        calls.append(("plan", None))
        return {"checks_ran": [{"check": "planned", "passed": True}], "result": {"plan": 1}}

    def default_apply(inputs, state, approval_ref):
        calls.append(("apply", approval_ref))
        return {"checks_ran": [{"check": "approved", "passed": True}], "effects": ["state_mutation"]}

    handler = GatedHandler(plan=plan or default_plan, apply=apply or default_apply)
    return CommandContractRegistry(gated_handlers={"TAGPATCH": handler})


@pytest.mark.unit
def test_gated_handlers_only_attach_to_gated_commands():
    """A GatedHandler for a report command is refused, as is a plain handler for a gated one."""
    handler = GatedHandler(plan=lambda i, s: {}, apply=lambda i, s, a: {})
    with pytest.raises(ValueError, match="only for gated"):
        CommandContractRegistry(gated_handlers={"DIAGNOW": handler})
    with pytest.raises(ValueError, match="plain handler"):
        CommandContractRegistry(handlers={"TAGPATCH": lambda i, s: {}})


@pytest.mark.unit
def test_gated_dry_run_runs_only_the_plan():
    """The default dry run calls plan on read-only views and reports its checks, never apply."""
    calls = []
    receipt = _gated_registry(calls=calls).run(_gated_request(None), STATE)
    assert receipt["status"] == "dry_run_planned"
    assert receipt["executed"] is False
    assert receipt["checks_ran"] == [{"check": "planned", "passed": True}]
    assert receipt["result"] == {"plan": 1}
    assert calls == [("plan", None)]


@pytest.mark.unit
def test_a_plan_that_reports_effects_is_refused():
    """A plan must not change anything; one that says it did is refused."""
    registry = _gated_registry(plan=lambda i, s: {"effects": ["state_mutation"]})
    receipt = registry.run(_gated_request(True), STATE)
    assert (receipt["status"], receipt["error"]) == ("refused", "CON-G004")


@pytest.mark.unit
def test_gated_apply_receives_the_approval_reference():
    """A real run with approval calls apply with that reference and records rollback."""
    calls = []
    receipt = _gated_registry(calls=calls).run(_gated_request(False, "decision-1"), STATE)
    assert receipt["status"] == "completed"
    assert receipt["executed"] is True
    assert receipt["effects"] == ["state_mutation"]
    assert receipt["approval_ref"] == "decision-1"
    assert receipt["rollback"] == "revert patch set from receipt"
    assert calls == [("apply", "decision-1")]


@pytest.mark.unit
def test_gated_apply_without_approval_never_runs():
    """The approval rule refuses before the handler is reached."""
    calls = []
    receipt = _gated_registry(calls=calls).run(_gated_request(False), STATE)
    assert receipt["error"] == "CMD-E004"
    assert calls == []


@pytest.mark.unit
def test_a_failed_gated_check_refuses_the_receipt():
    """Any failed check from apply makes the receipt refused with CMD-E007."""
    registry = _gated_registry(apply=lambda i, s, a: {"checks_ran": [{"check": "approved", "passed": False}]})
    receipt = registry.run(_gated_request(False, "decision-1"), STATE)
    assert (receipt["status"], receipt["error"]) == ("refused", "CMD-E007")
    assert receipt["executed"] is False
    assert receipt["effects"] == []


@pytest.mark.unit
@pytest.mark.parametrize(
    "head,inputs",
    [
        ("DIAGNOW", {"scope": 7}),
        ("LOCKMEM", {"object_id": "thread-7"}),
        ("LOCKMEM", {"object_id": None}),
        ("TAGPATCH", {"target": "anchors", "change_set": ["not", "an", "object"]}),
    ],
)
def test_inputs_must_match_their_declared_type(head, inputs):
    """A declared input of the wrong type refuses the request before any handler runs."""
    receipt = CommandContractRegistry().run(_request(head, permissions=WRITER, inputs=inputs), STATE)
    assert (receipt["status"], receipt["error"]) == ("refused", "CMD-E003")


@pytest.mark.unit
@pytest.mark.parametrize(
    "kind,value,error", [("mystery", "all", "CMD-E003"), ("object", "all", "CMD-E003"), ("object", {}, "CMD-E005")]
)
def test_object_and_undefined_input_types(kind, value, error):
    """An object input takes only an object, and a type nobody checks refuses every value."""
    base = next(c for c in DEFAULT_CONTRACTS if c.command_id == "DIAGNOW")
    contract = CommandContract(**{**base.__dict__, "inputs": (("scope", kind),)})
    registry = CommandContractRegistry(contracts=(contract,))
    assert registry.run(_request("DIAGNOW", inputs={"scope": value}), STATE)["error"] == error


@pytest.mark.unit
def test_a_prohibited_effect_refuses_a_request_command():
    """An export that reports writing to its source is refused, and the effect stays on the receipt."""
    registry = CommandContractRegistry(
        handlers={"EXPORTTHREAD": lambda i, s: {"effects": ["source_mutation"], "result": {"ok": True}}}
    )
    inputs = {"object_id": str(uuid.uuid4()), "scope": "all"}
    receipt = registry.run(_request("EXPORTTHREAD", inputs=inputs), STATE)
    assert (receipt["status"], receipt["error"]) == ("refused", "CON-C004")
    assert receipt["effects"] == ["source_mutation"]
    assert receipt["executed"] is True


@pytest.mark.unit
def test_a_prohibited_effect_refuses_a_gated_command():
    """A gated apply that reports a prohibited effect is refused too."""
    base = next(c for c in DEFAULT_CONTRACTS if c.command_id == "TAGPATCH")
    contract = CommandContract(**{**base.__dict__, "prohibited_effects": ("canon_write",)})
    handler = GatedHandler(plan=lambda i, s: {}, apply=lambda i, s, a: {"effects": ["canon_write"]})
    registry = CommandContractRegistry(contracts=(contract,), gated_handlers={"TAGPATCH": handler})
    receipt = registry.run(_gated_request(False, "decision-1"), STATE)
    assert (receipt["status"], receipt["error"]) == ("refused", "CON-C004")
