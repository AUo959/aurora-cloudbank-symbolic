"""Turn a finished GUMAS battle into its run record, using only what the engine measured."""

from __future__ import annotations

import hashlib
import json
import subprocess  # nosec B404 - fixed git commands, no shell
from pathlib import Path
from typing import Any, Iterable, Mapping

from simulation.runtime.gumas_run_record import CANON_STATUS, HUB, ROOT, SAME_COMMIT, SCHEMA, validate

ONE_BATTLE = "One battle with one seed. It shows how this battle ended, not what would change the result."
CONTROLS_CLI = "python simulation/runtime/gumas_battle_controls/controls_cli.py"
MODES = {
    "rout": "rout",
    "combat_incapacity": "one side having no combat-effective ships left",
    "annihilation": "the destruction of one side",
    "surrender": "surrender",
}


def _minutes(elapsed_ms: int) -> str:
    return f"{elapsed_ms / 60000:.1f} min"


def _named(sides: Iterable[str]) -> str:
    return " and ".join(sorted(sides))


def ending(outcome: Mapping[str, Any]) -> str:
    """Say who won and by which ending, in the engine's own terms."""
    mode = str(outcome["termination_mode"])
    how = MODES.get(mode, mode.replace("_", " "))
    victor = outcome["victor_side_id"]
    return f"The {victor} side won by {how}" if victor else f"No side won; the battle ended in {how}"


def _losses(sides: Mapping[str, Mapping[str, Any]]) -> dict[str, tuple[int, int]]:
    """Return ships out of action and ships fielded, by side."""
    return {
        side: (sum(data["disposition"].get(state, 0) for state in ("destroyed", "disabled")), data["vessels"])
        for side, data in sides.items()
    }


def _rout_reason(side: str, resolution: Mapping[str, Any]) -> str:
    rout = resolution["rout_by_side"][side]
    held = (resolution["elapsed_ms"] - rout["breaking_since_elapsed_ms"]) // 1000
    return (
        f"The {side} side broke. Its break pressure (lost morale, cohesion and fighting ships) was "
        f"{rout['break_pressure_q1000']} against a limit of {rout['rout_threshold_q1000']}, "
        f"{rout['margin_over_opponent_q1000']} above the other side's, and had stayed over for {held} seconds."
    )


def _decided_summary(outcome: Mapping[str, Any], resolution: Mapping[str, Any], flagships: Mapping[str, Any]) -> str:
    """Name the engine rule that ended the battle, and when each flagship left action."""
    parts = [_rout_reason(side, resolution) for side in outcome["routed_side_ids"]]
    if not parts:
        parts = [f"The engine's {str(outcome['termination_mode']).replace('_', ' ')} rule ended it."]
    for side, lost_at in sorted(flagships.items()):
        when = "never left action" if lost_at is None else f"left action at {_minutes(lost_at)}"
        parts.append(f"The {side} flagship {when}.")
    return " ".join(parts)


def _git(*args: str) -> str:
    command = ["git", "-C", str(ROOT), *args]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()  # nosec B603


def code_state() -> tuple[str, bool]:
    """Return the checked-out commit, and whether the simulation code matches it."""
    return _git("rev-parse", "HEAD"), not _git("status", "--porcelain", "--", "simulation")


def _measured_decision(resolution: Mapping[str, Any], flagships: Mapping[str, Any]) -> dict[str, Any]:
    measured: dict[str, Any] = {}
    for side, rout in sorted(resolution["rout_by_side"].items()):
        measured[f"{side}_break_pressure_q1000"] = rout["break_pressure_q1000"]
        measured[f"{side}_rout_threshold_q1000"] = rout["rout_threshold_q1000"]
        measured[f"{side}_flagship_lost_at_ms"] = flagships[side]
    return measured


def asymmetric_battle_record(
    meta: Mapping[str, Any], run: Mapping[str, Any], *, finished_on: str, title: str, command: str,
    inputs: Mapping[str, Any], code: tuple[str, bool],
) -> dict[str, Any]:
    """Record one battle run by the asymmetric runner from its run_meta and final Phase-8 state."""
    result, resolution = meta["outcome"], run["final_resolution"]
    outcome, flagships = result["terminal_outcome"], run["flagship_lost_at_ms"]
    losses = _losses(result["sides"])
    out = "; ".join(f"{side} lost {lost} of {fielded} ships" for side, (lost, fielded) in sorted(losses.items()))
    commit, clean = code
    return validate({
        "schema": SCHEMA,
        "run_id": f"{meta['scenario_id']}.{meta['identities']['run_identity_sha256'][:12]}",
        "kind": "battle",
        "layer": "L2",
        "canon_status": CANON_STATUS,
        "canon_promotion": False,
        "finished_on": finished_on,
        "title": title,
        "grade": "evidence" if meta["evidence_grade"] else "exploratory",
        "what_happened": {
            "summary": f"{ending(outcome)} after {_minutes(result['final_elapsed_ms'])} of battle time; {out}.",
            "measured": {
                "victor": outcome["victor_side_id"],
                "ended_by": outcome["termination_mode"],
                "macrosteps": result["macrosteps"],
                "weapon_attempts": result["weapon_attempts"],
                **{f"{side}_ships_out": lost for side, (lost, _) in sorted(losses.items())},
            },
        },
        "what_decided_it": {
            "basis": "engine_rule",
            "summary": _decided_summary(outcome, resolution, flagships),
            "measured": _measured_decision(resolution, flagships),
        },
        "replay": {
            "repository": HUB,
            "commit": commit,
            "clean": clean,
            "command": command,
            "inputs": dict(inputs),
            "expect": {name: result[name] for name in ("final_state_sha256", "ledger_chain_sha256")},
        },
        "evidence": [],
        "checks_passed": None,
        "limits": [ONE_BATTLE],
    })


def controls_record(evidence: Mapping[str, Any], evidence_file: Path) -> dict[str, Any]:
    """Record Run 0 and its determinism and substitution controls from their sealed evidence file."""
    run0 = evidence["run0_receipt"]
    controls = {name: item for name, item in evidence["controls"].items() if isinstance(item, dict)}
    outcome, identities = run0["terminal_outcome"], run0["input_identities"]
    passed = sorted(name for name, control in controls.items() if control["passed"] is True)
    failed = sorted(set(controls) - set(passed))
    checks = f"{len(passed)} of {len(controls)} controls passed"
    path = Path(evidence_file).resolve().relative_to(ROOT.resolve()).as_posix()
    routed = _named(outcome["routed_side_ids"])
    decided = f"The {routed} side broke and routed." if routed else (
        f"The engine's {str(outcome['termination_mode']).replace('_', ' ')} rule ended it."
    )
    return validate({
        "schema": SCHEMA,
        "run_id": "GUMAS.RUN0_AND_CONTROLS",
        "kind": "battle",
        "layer": "L2",
        "canon_status": CANON_STATUS,
        "canon_promotion": False,
        "finished_on": evidence["as_of"],
        "title": "Run 0, the first full battle, with its replay and substitution controls",
        "grade": "evidence",
        "what_happened": {
            "summary": f"{ending(outcome)} after {_minutes(run0['final_elapsed_ms'])} of battle time. {checks}"
            + (f"; failed: {', '.join(failed)}." if failed else "."),
            "measured": {
                "victor": outcome["victor_side_id"],
                "ended_by": outcome["termination_mode"],
                "macrosteps": run0["macrosteps_executed"],
                "controls_passed": len(passed),
                "controls_total": len(controls),
            },
        },
        "what_decided_it": {
            "basis": "engine_rule",
            "summary": f"{decided} The sealed evidence keeps the ending but not the pressures behind it.",
            "measured": {},
        },
        "replay": {
            "repository": HUB,
            "commit": SAME_COMMIT,
            "clean": True,
            "command": f"{CONTROLS_CLI} execute --canonrec-root <CanonRec> --authority <authority file> "
            f"--as-of {evidence['as_of']} --verify {path}",
            "inputs": {
                "canonrec_commit": identities["canonrec_commit"],
                "authority_id": run0["authority"]["authority_id"],
            },
            "expect": {"evidence_sha256": evidence["evidence_sha256"], "final_state_sha256": run0["final_state_sha256"]},
        },
        "evidence": [{
            "repository": HUB, "path": path, "sha256": hashlib.sha256(Path(evidence_file).read_bytes()).hexdigest(),
        }],
        "checks_passed": evidence["all_controls_passed"],
        "limits": [ONE_BATTLE],
    })


def load_controls_record(evidence_file: Path) -> dict[str, Any]:
    """Build the Run 0 record from a committed evidence file."""
    return controls_record(json.loads(Path(evidence_file).read_text(encoding="utf-8")), evidence_file)
