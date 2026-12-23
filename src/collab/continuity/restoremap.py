"""RESTOREMAP: the first gated continuity command, bound to a policy decision (issue #1373, phase 8).

``RESTOREMAP`` restores one stored checkpoint through the #1374 restore pipeline.
It is a mutating command, so it runs only as a ``GatedHandler``:

- On a dry run (the default) ``plan`` stages the checkpoint read-only and returns
  the reconciliation report and its ``plan_sha256``. Nothing changes.
- For real, the request repeats that digest as ``change_set`` and names the
  caller's stored ``copy`` decision as its approval reference. ``apply`` stages
  again and refuses if the plan changed, re-evaluates the decision now (grant,
  consent, confirmation, integrity), refuses unless the decision is for this
  checkpoint's current manifest, and only then applies the plan (additions only,
  journalled). Rollback is the existing restore rollback for the returned
  ``restore_id``, until its baseline is accepted.

Restoring writes package content back into live records, so it is a ``copy``
under the continuity policy, exactly as ``POST /restores/apply`` treats it. Every
refusal is a failed check, and nothing is written before the last check passes.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from src.aurora.core.command_grammar.contracts import GatedHandler

from .restore import RestoreApproval, StagedRestore, apply_restore, stage_restore

Check = Dict[str, Any]
Locate = Callable[[str, str], Tuple[Optional[Any], Check]]
Authorize = Callable[[Mapping[str, Any], str, str], Check]


def _stage(identity: Any, assets: Any, locate: Locate, inputs: Mapping, state: Mapping) -> Tuple[Any, list]:
    """Stage the target checkpoint read-only; return the staged plan (or None) and the checks that ran."""
    tenant, checkpoint_id = str(state.get("tenant", "")), str(inputs.get("target", ""))
    directory, found = locate(tenant, checkpoint_id)
    if not found["passed"]:
        return None, [found]
    try:
        stage = stage_restore(identity(), assets(), tenant, directory)
    except (ValueError, OSError) as exc:  # RestoreError, registry and JSON errors
        return None, [found, {"check": "plan_staged", "passed": False, "error": type(exc).__name__}]
    report = stage.report
    blockers = len(report["conflicts"]) + len(report["unresolved_references"])
    staged = {"check": "plan_staged", "passed": blockers == 0, "blockers": blockers}
    return stage, [found, staged]


def _plan_result(stage: StagedRestore) -> Dict[str, Any]:
    """Return what a caller needs to approve a plan: its digest, the checkpoint and the report counts."""
    counts = {k: len(v) for k, v in stage.report.items() if isinstance(v, list)}
    return {"plan_sha256": stage.plan_sha256, "checkpoint_id": stage.checkpoint_id, "counts": counts}


def _decision_checks(
    authorize: Authorize, stage: StagedRestore, inputs: Mapping, state: Mapping, approval_ref: str
) -> list:
    """Check the plan is the approved one, then that the decision allows copying this exact checkpoint now."""
    unchanged = {"check": "plan_unchanged", "passed": str(inputs.get("change_set", "")) == stage.plan_sha256}
    if not unchanged["passed"]:
        return [unchanged]
    decision = authorize(state, approval_ref, stage.checkpoint_id)
    if not decision["passed"]:
        return [unchanged, decision]
    bound = decision.get("revision") == stage.package.get("manifest_sha256")
    return [unchanged, decision, {"check": "decision_bound_to_checkpoint", "passed": bound}]


def restoremap_handler(
    identity: Callable[[], Any],
    assets: Callable[[], Any],
    journal: Callable[[], Any],
    locate: Locate,
    authorize: Authorize,
) -> GatedHandler:
    """Return the RESTOREMAP gated handler over the restore pipeline."""

    def plan(inputs: Mapping[str, Any], state: Mapping[str, Any]) -> Mapping[str, Any]:
        stage, checks = _stage(identity, assets, locate, inputs, state)
        return {"checks_ran": checks, "result": _plan_result(stage) if stage else None}

    def apply(inputs: Mapping[str, Any], state: Mapping[str, Any], approval_ref: str) -> Mapping[str, Any]:
        stage, checks = _stage(identity, assets, locate, inputs, state)
        if stage is None or not checks[-1]["passed"]:
            return {"checks_ran": checks, "result": None}
        checks += _decision_checks(authorize, stage, inputs, state, approval_ref)
        if not checks[-1]["passed"]:
            return {"checks_ran": checks, "result": None}
        approval = RestoreApproval(stage.stage_id, stage.plan_sha256, str(state.get("actor", "")), "RESTOREMAP")
        try:
            receipt = apply_restore(identity(), assets(), journal(), stage, approval)
        except ValueError as exc:  # RestoreError and registry errors
            return {"checks_ran": checks + [{"check": "restore_applied", "passed": False, "error": str(exc)}]}
        checks.append({"check": "restore_applied", "passed": True, "restore_id": receipt["restore_id"]})
        result = {"restore": receipt, "policy_decision_id": checks[-3]["decision_id"]}
        return {"checks_ran": checks, "effects": ["state_mutation"], "result": result}

    return GatedHandler(plan=plan, apply=apply)
