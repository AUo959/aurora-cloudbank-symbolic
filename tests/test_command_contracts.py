"""Tests for typed command operation contracts (issue #1373, phase 1)."""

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
        _request("RESTOREMAP", permissions=WRITER, inputs={"target": "anchors", "change_set": {}}), STATE
    )
    assert receipt["status"] == "dry_run_planned"
    assert receipt["planned_effects"] == ["state_mutation"]
    assert receipt["executed"] is False


@pytest.mark.unit
def test_gated_execution_without_approval_refused():
    """Asking to run a gated command for real without approval is refused."""
    request = _request("RESETCORE", permissions=WRITER, inputs={"target": "core", "change_set": {}}, dry_run=False)
    assert CommandContractRegistry().run(request, STATE)["error"] == "CMD-E004"


@pytest.mark.unit
def test_gated_execution_with_approval_still_has_no_handler():
    """Even approved, a gated command runs nothing in phase 1."""
    request = _request(
        "TAGPATCH", permissions=WRITER, inputs={"target": "t", "change_set": {}}, dry_run=False, approval_ref="a"
    )
    assert CommandContractRegistry().run(request, STATE)["status"] == "not_executed"


@pytest.mark.unit
def test_gated_handler_registration_refused():
    """Phase 1 refuses to register a mutating handler."""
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
