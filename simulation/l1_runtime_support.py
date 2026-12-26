#!/usr/bin/env python3
"""Validation, git, and persistence helpers for the governed Orion L1 runtime."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from l1_population import baseline_disagreements, derive_counts, load_sources


class PreflightError(RuntimeError):
    """Raised when L1 cannot safely enter INIT."""


class GovernanceError(RuntimeError):
    """Raised when an actionable mutation lacks complete Triplex authorization."""


def evaluate_preflight(
    baseline: Dict[str, Any],
    population: Any,
    provenance_path: Path,
    fleet_receipt_path: Path,
    *,
    run_created: bool,
) -> Dict[str, Any]:
    """Evaluate INIT gates without creating or advancing a run."""
    blockers: List[str] = []
    warnings: List[str] = []
    _check_staff_authority(baseline, provenance_path, blockers)
    _check_pilot_boundary(baseline, blockers)
    _check_population(population, blockers, warnings)
    blockers.extend(baseline_disagreements(baseline["population"], derive_counts(load_sources())))
    _check_locus_authority(baseline, provenance_path, blockers, warnings)
    _check_fleet_authority(baseline, fleet_receipt_path, blockers, warnings)
    _check_legacy_and_benchmark(baseline, blockers)
    _check_governance(baseline, blockers)
    locus = baseline["orbital_locus"]
    unresolved_parameters = locus.get("unresolved_parameters", [])
    return {
        "ready": not blockers,
        "blockers": blockers,
        "warnings": warnings,
        "tick": 0,
        "run_created": run_created,
        "runtime_contract_version": baseline["runtime_contract_version"],
        "orbital_locus": {
            "status": locus["status"],
            "siting_class": locus["siting_class"],
            "exact_point_resolved": "exact_lagrange_point" not in unresolved_parameters,
            "communications_latency": locus["communications_latency"],
        },
    }


def _check_fleet_authority(
    baseline: Dict[str, Any],
    receipt_path: Path,
    blockers: List[str],
    warnings: List[str],
) -> None:
    authority = baseline.get("authority", {}).get("fleet", {})
    _check_fleet_baseline(authority, blockers)
    receipt = _load_fleet_receipt(receipt_path, authority, blockers)
    if receipt is None:
        return
    _check_fleet_receipt_values(receipt, blockers)
    _check_fleet_source_hashes(receipt, receipt_path.parents[1], blockers)
    warnings.append(
        "fleet identities are a CloudBank runtime projection; CanonRec fleet authority "
        "is not verified and historical 2025 missions remain provenance only"
    )


def _check_fleet_baseline(authority: Dict[str, Any], blockers: List[str]) -> None:
    if (
        authority.get("status")
        != "resolved_cloudbank_projection_canon_authority_unverified"
    ):
        blockers.append("fleet projection authority boundary is unresolved")
    if authority.get("cloudbank_projection_role") != "runtime_projection_non_authoritative":
        blockers.append("fleet state is not typed as a non-authoritative projection")
    if authority.get("current_state_source") != "deterministic_l1_run_state":
        blockers.append("fleet current state is not bound to deterministic run state")
    if (
        authority.get("historical_mission_policy")
        != "provenance_only_never_current_run_truth"
    ):
        blockers.append("historical fleet missions are eligible as current run truth")
    if (
        authority.get("ord_policy_boundary")
        != "mcp_validation_policy_requires_explicit_physical_mission_adapter"
    ):
        blockers.append("ORD policy is not separated from physical flight")

    configured_path = authority.get("receipt_path")
    if configured_path != "config/l1_fleet_authority_receipt.json":
        blockers.append("fleet authority receipt path is unsupported")


def _load_fleet_receipt(
    receipt_path: Path,
    authority: Dict[str, Any],
    blockers: List[str],
) -> Optional[Dict[str, Any]]:
    try:
        receipt = read_json(receipt_path)
    except (OSError, ValueError):
        blockers.append("fleet authority receipt is unavailable or invalid")
        return None
    expected_hash = authority.get("receipt_sha256")
    try:
        actual_hash = sha256_file(receipt_path)
    except OSError:
        blockers.append("fleet authority receipt is unavailable or invalid")
        return None
    if expected_hash != actual_hash:
        blockers.append("fleet authority receipt hash does not match the baseline")
    return receipt


def _check_fleet_receipt_values(
    receipt: Dict[str, Any],
    blockers: List[str],
) -> None:
    if receipt.get("status") != "resolved_cloudbank_projection_canon_authority_unverified":
        blockers.append("fleet receipt does not preserve its limited authority status")
    _check_fleet_projection(receipt.get("cloudbank_projection", {}), blockers)
    _check_fleet_receipt_entities(receipt.get("entities"), blockers)


def _check_fleet_projection(projection: Any, blockers: List[str]) -> None:
    if not isinstance(projection, dict):
        blockers.append("fleet receipt projection is invalid")
        return
    if projection.get("role") != "runtime_projection_non_authoritative":
        blockers.append("fleet receipt projection role is unsupported")
    if projection.get("current_state_source") != "deterministic_l1_run_state":
        blockers.append("fleet receipt does not bind current state to the L1 run")
    if (
        projection.get("historical_mission_policy")
        != "provenance_only_never_current_run_truth"
    ):
        blockers.append("fleet receipt permits stale mission state at genesis")
    if (
        projection.get("ord_policy_boundary")
        != "mcp_validation_policy_requires_explicit_physical_mission_adapter"
    ):
        blockers.append("fleet receipt conflates ORD policy with physical flight")


def _check_fleet_receipt_entities(entities: Any, blockers: List[str]) -> None:
    if not isinstance(entities, list) or len(entities) != 12:
        blockers.append("fleet receipt must project exactly twelve ORF/ORS/ORP/ORD identities")
        return
    identifiers = [item.get("fleet_id") for item in entities if isinstance(item, dict)]
    if len(set(identifiers)) != 12:
        blockers.append("fleet receipt identities are missing or duplicated")


def _check_fleet_source_hashes(
    receipt: Dict[str, Any],
    project_root: Path,
    blockers: List[str],
) -> None:
    sources = receipt.get("sources")
    if not isinstance(sources, list) or not sources:
        blockers.append("fleet receipt contains no hashed provenance sources")
        return
    for source in sources:
        error = _fleet_source_error(source, project_root)
        if error is not None:
            blockers.append(error)


def _fleet_source_error(source: Any, project_root: Path) -> Optional[str]:
    if not isinstance(source, dict):
        return "fleet receipt source entry is invalid"
    relative = source.get("path")
    expected = source.get("sha256")
    if not isinstance(relative, str) or not relative or not isinstance(expected, str):
        return "fleet receipt source path or hash is invalid"
    source_path = (project_root / relative).resolve()
    if project_root.resolve() not in source_path.parents:
        return "fleet receipt source escapes the repository"
    try:
        actual = sha256_file(source_path)
    except OSError:
        return f"fleet receipt source is unavailable: {relative}"
    if actual != expected:
        return f"fleet receipt source hash mismatch: {relative}"
    return None


def _check_staff_authority(
    baseline: Dict[str, Any],
    provenance_path: Path,
    blockers: List[str],
) -> None:
    authority = baseline.get("authority", {})
    _check_staff_registry_config(authority.get("staff_registry", {}), blockers)
    expected_revision = _expected_canonrec_revision(authority, blockers)
    provenance = _load_canon_provenance(provenance_path, blockers)
    if provenance is None:
        return
    receipt = _staff_authority_receipt(provenance, blockers)
    if receipt is not None:
        _check_staff_authority_receipt(receipt, expected_revision, blockers)


def _check_staff_registry_config(
    staff: Dict[str, Any],
    blockers: List[str],
) -> None:
    if staff.get("status") != "resolved_authority_boundary":
        blockers.append("staff registry authority boundary is unresolved")
    if staff.get("authority_repository") != "AUo959/CanonRec":
        blockers.append("CanonRec is not configured as staff canon authority")


def _expected_canonrec_revision(
    authority: Dict[str, Any],
    blockers: List[str],
) -> Optional[str]:
    expected_revision = authority.get("canonrec", {}).get("revision")
    if not is_git_sha(expected_revision):
        blockers.append("L1 baseline does not pin a valid CanonRec revision")
        return None
    return expected_revision


def _load_canon_provenance(
    provenance_path: Path,
    blockers: List[str],
) -> Optional[Dict[str, Any]]:
    try:
        return read_json(provenance_path)
    except (OSError, ValueError):
        blockers.append("canon provenance receipt is unavailable or invalid")
        return None


def _staff_authority_receipt(
    provenance: Dict[str, Any],
    blockers: List[str],
) -> Optional[Dict[str, Any]]:
    if provenance.get("unreconciled_surfaces"):
        blockers.append("canon provenance still reports unreconciled surfaces")
    staff_receipts = [
        item
        for item in provenance.get("resolved_surfaces", [])
        if item.get("name") == "orion_station_staff_registry"
    ]
    if len(staff_receipts) != 1:
        blockers.append("canon provenance lacks one resolved staff authority receipt")
        return None
    return staff_receipts[0]


def _check_staff_authority_receipt(
    receipt: Dict[str, Any],
    expected_revision: Optional[str],
    blockers: List[str],
) -> None:
    if receipt.get("authority_repository") != "AUo959/CanonRec":
        blockers.append("canon provenance does not assign staff authority to CanonRec")
    if receipt.get("cloudbank_role") != "runtime_projection_non_authoritative":
        blockers.append("CloudBank staff registry is not typed as a runtime projection")
    if receipt.get("authority_revision") != expected_revision:
        blockers.append("staff authority revision does not match the L1 baseline")


def _check_pilot_boundary(
    baseline: Dict[str, Any],
    blockers: List[str],
) -> None:
    pilot = baseline.get("pilot_boundary", {})
    if pilot.get("residency") != "Earth" or pilot.get("l1_entity") is not False:
        blockers.append("Pilot boundary would permit L1 embodiment")
    if pilot.get("implicit_station_command_authority") is not False:
        blockers.append("Pilot role incorrectly implies station command authority")


def _check_population(
    population: Any,
    blockers: List[str],
    warnings: List[str],
) -> None:
    if population.missing_named_human_claim:
        blockers.append("false missing-human claim is active")
    if population.current_human_crew_complement is None:
        warnings.append(
            "exact current human crew complement is unresolved and quarantined"
        )


def _check_locus_authority(
    baseline: Dict[str, Any],
    provenance_path: Path,
    blockers: List[str],
    warnings: List[str],
) -> None:
    authority = baseline.get("authority", {}).get("orbital_locus", {})
    locus = baseline.get("orbital_locus", {})
    expected_revision = (
        baseline.get("authority", {}).get("canonrec", {}).get("revision")
    )

    _check_locus_authority_config(authority, expected_revision, blockers)
    _check_locus_authority_receipt(authority, provenance_path, blockers)
    _check_locus_resolution(locus, blockers)
    _check_locus_latency(locus.get("communications_latency", {}), blockers)

    warnings.append(
        "exact Lagrange point and exact one-way communications light-time remain "
        "unresolved; runtime uses a provenance-labeled approximate nonzero latency model"
    )


def _check_locus_authority_config(
    authority: Dict[str, Any],
    expected_revision: Optional[str],
    blockers: List[str],
) -> None:
    if authority.get("status") != "resolved_authority_boundary":
        blockers.append("orbital locus authority boundary is unresolved")
    if authority.get("authority_repository") != "AUo959/CanonRec":
        blockers.append("CanonRec is not configured as orbital-locus authority")
    if authority.get("authority_revision") != expected_revision:
        blockers.append("orbital-locus authority revision does not match CanonRec")
    if (
        authority.get("authority_path")
        != "canon/L1/station/STATION_PURPOSE_DEFINITION.md"
    ):
        blockers.append("orbital-locus authority path is not the owner ruling")


def _check_locus_resolution(
    locus: Dict[str, Any],
    blockers: List[str],
) -> None:
    if locus.get("status") != "resolved_siting_class_exact_point_unresolved":
        blockers.append("Lagrange-point siting class is not resolved")
    if locus.get("certainty") != "CANON":
        blockers.append("orbital siting class is not marked as canonical")
    if locus.get("siting_class") != "lagrange_point":
        blockers.append("orbital siting class is not Lagrange point")
    _check_historical_locus_dispositions(locus, blockers)
    unresolved = locus.get("unresolved_parameters", [])
    if "exact_lagrange_point" not in unresolved:
        blockers.append("exact Lagrange-point uncertainty is not preserved")
    if not locus.get("prohibited_causal_derivations"):
        blockers.append("exact orbital uncertainty lacks causal-use restrictions")


def _check_historical_locus_dispositions(
    locus: Dict[str, Any],
    blockers: List[str],
) -> None:
    expected_description = (
        "Orion Station is stationed at a Lagrange point in real space; "
        "the exact libration point and primary-body system remain unresolved."
    )
    if locus.get("safe_runtime_description") != expected_description:
        blockers.append("runtime orbital description exceeds the resolved locus claim")
    historical = locus.get("historical_claims")
    expected = {
        "high_inclination_synchronous_orbit_38600_km": (
            "staging_not_current_siting_authority"
        ),
        "earth_moon_l4": "historical_named_candidate_not_exact_current_canon",
    }
    if not isinstance(historical, dict):
        blockers.append("historical orbital claims lack typed dispositions")
        return
    for claim, disposition in expected.items():
        if historical.get(claim) != disposition:
            blockers.append(
                f"historical orbital claim {claim} is active or lacks its safe disposition"
            )


def _check_locus_latency(
    latency: Dict[str, Any],
    blockers: List[str],
) -> None:
    if latency.get("policy") != "modeled_nonzero_exact_value_unresolved":
        blockers.append("communications latency does not preserve a nonzero model")
    modeled_seconds = latency.get("modeled_one_way_light_time_seconds")
    if not _is_positive_integer(modeled_seconds):
        blockers.append("communications latency model must be a positive integer")
    if latency.get("certainty") != "APPROX":
        blockers.append("communications latency model is not marked approximate")
    if latency.get("exact_value_known") is not False:
        blockers.append("communications latency incorrectly claims exact knowledge")
    if latency.get("delivery_resolution") != "first_positive_advancement_window":
        blockers.append("communications delivery does not require elapsed time")


def _is_positive_integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _check_locus_authority_receipt(
    authority: Dict[str, Any],
    provenance_path: Path,
    blockers: List[str],
) -> None:
    provenance = _load_canon_provenance(provenance_path, blockers)
    if provenance is None:
        return
    receipt = _locus_authority_receipt(provenance, blockers)
    if receipt is not None:
        _check_locus_authority_receipt_values(receipt, authority, blockers)


def _locus_authority_receipt(
    provenance: Dict[str, Any],
    blockers: List[str],
) -> Optional[Dict[str, Any]]:
    receipts = [
        item
        for item in provenance.get("resolved_surfaces", [])
        if item.get("name") == "orion_station_orbital_locus"
    ]
    if len(receipts) != 1:
        blockers.append("canon provenance lacks one resolved orbital-locus receipt")
        return None
    return receipts[0]


def _check_locus_authority_receipt_values(
    receipt: Dict[str, Any],
    authority: Dict[str, Any],
    blockers: List[str],
) -> None:
    if receipt.get("status") != "resolved_siting_class_exact_point_unresolved":
        blockers.append("canon provenance does not preserve exact-point uncertainty")
    if receipt.get("authority_revision") != authority.get("authority_revision"):
        blockers.append("orbital-locus receipt revision does not match the baseline")
    if receipt.get("canonrec_path") != authority.get("authority_path"):
        blockers.append("orbital-locus receipt path does not match the baseline")
    if receipt.get("canonrec_sha256") != authority.get("authority_sha256"):
        blockers.append("orbital-locus authority hash does not match the receipt")


def _check_legacy_and_benchmark(
    baseline: Dict[str, Any],
    blockers: List[str],
) -> None:
    legacy = baseline.get("legacy_state", {})
    if legacy.get("genesis_authority") is not False:
        blockers.append(
            "legacy SIMULATION_STATE is still eligible as genesis authority"
        )
    benchmark = baseline.get("benchmark", {})
    if (
        benchmark.get("canonical_component")
        != "simulation/orion_station_simulation_v2.py"
    ):
        blockers.append("canonical benchmark is not wired to Orion simulation v2")
    if "not the live L1 world runtime" not in benchmark.get("role", ""):
        blockers.append(
            "historical benchmark is being conflated with the live L1 runtime"
        )


def _check_governance(
    baseline: Dict[str, Any],
    blockers: List[str],
) -> None:
    governance = baseline.get("governance", {})
    if governance.get("ethics_protocol") != "Picard_Delta_3":
        blockers.append(
            "Picard_Delta_3 governance is not active in the runtime contract"
        )
    if governance.get("actionable_event_policy") != "explicit_triplex_receipt_required":
        blockers.append("actionable events do not fail closed on Triplex authorization")


def read_json(path: Path) -> Dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"expected JSON object in {path}")
    return payload


def required_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    return value


def optional_int(value: Any, name: str) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer or null")
    return value


def required_bool(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean")
    return value


def int_mapping(value: Any, name: str) -> Dict[str, int]:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a JSON object")
    result: Dict[str, int] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not key:
            raise ValueError(f"{name} keys must be non-empty strings")
        result[key] = required_int(item, f"{name}.{key}")
    return result


def string_mapping(value: Any, name: str) -> Dict[str, str]:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a JSON object")
    result: Dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not key:
            raise ValueError(f"{name} keys must be non-empty strings")
        if not isinstance(item, str):
            raise ValueError(f"{name}.{key} must be a string")
        result[key] = item
    return result


def is_git_sha(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 40
        and all(char in "0123456789abcdefABCDEF" for char in value)
    )


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_revision(value: str, field_name: str) -> None:
    if not is_git_sha(value):
        raise ValueError(f"{field_name} must be a 40-character git SHA")


def resolve_cloudbank_revision(project_root: Path) -> str:
    """Resolve a checked-out git SHA without executing a subprocess."""
    git_dir = _git_directory(project_root)
    head = _read_text(git_dir / "HEAD", "unable to read CloudBank git HEAD")
    if is_git_sha(head):
        return head.lower()
    ref_name = _head_reference(head)
    revision = _read_git_reference(git_dir, ref_name)
    validate_revision(revision, "cloudbank_revision")
    return revision.lower()


def _git_directory(project_root: Path) -> Path:
    git_dir = project_root / ".git"
    if not git_dir.is_dir():
        raise PreflightError(
            "unable to pin CloudBank git revision: .git directory missing"
        )
    return git_dir


def _read_text(path: Path, error: str) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise PreflightError(error) from exc


def _head_reference(head: str) -> str:
    if not head.startswith("ref: "):
        raise PreflightError("CloudBank git HEAD has unsupported format")
    ref_name = head.removeprefix("ref: ").strip()
    if not _safe_git_ref(ref_name):
        raise PreflightError("CloudBank git HEAD contains an unsafe ref")
    return ref_name


def _read_git_reference(git_dir: Path, ref_name: str) -> str:
    loose_ref = git_dir / ref_name
    if loose_ref.is_file():
        return _read_text(loose_ref, "unable to read CloudBank git reference")
    return _read_packed_reference(git_dir / "packed-refs", ref_name)


def _read_packed_reference(packed_refs: Path, ref_name: str) -> str:
    if not packed_refs.is_file():
        raise PreflightError("unable to resolve CloudBank git HEAD reference")
    for line in packed_refs.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith(("#", "^")):
            continue
        revision, separator, packed_ref = line.partition(" ")
        if separator and packed_ref == ref_name:
            return revision
    raise PreflightError("unable to resolve CloudBank git HEAD reference")


def _safe_git_ref(ref_name: str) -> bool:
    if not ref_name.startswith("refs/"):
        return False
    if ref_name.startswith("/") or ".." in ref_name or "\\" in ref_name:
        return False
    return all(part not in {"", ".", ".."} for part in ref_name.split("/"))


def event_for_roll(roll: float) -> tuple[str, str]:
    if roll < 0.30:
        return (
            "routine_shift_handoff",
            "Routine station shift handoff completed without material exception.",
        )
    if roll < 0.50:
        return (
            "maintenance_queue_progress",
            "A scheduled maintenance queue advanced within standing-authority limits.",
        )
    if roll < 0.65:
        return (
            "research_queue_progress",
            "A research work queue advanced; no canon-level conclusion was generated.",
        )
    return (
        "no_material_event",
        "No material station event was recorded for this advancement window.",
    )


def export_run_state(state: Any) -> Dict[str, Any]:
    return {
        "manifest": {
            **asdict(state.manifest),
            "population": asdict(state.manifest.population),
        },
        "world_state": state.world_state,
        "fleet": asdict(state.fleet),
        "staffing": asdict(state.staffing),
        # Embodiment state is persisted alongside fleet state. Without this the
        # projection was rebuilt from the registry on every load and never
        # round-tripped, so a persisted run carried no "embodiments" key at all
        # and the 1.1.0/1.2.0 migration path could not tell a pre-embodiment run
        # from a current one.
        "embodiments": asdict(state.embodiments),
        "character_knowledge": {
            key: [asdict(record) for record in records]
            for key, records in state.character_knowledge.items()
        },
        "character_actions": state.character_actions,
        "station_records": [asdict(record) for record in state.station_records],
        "runtime_observations": [
            asdict(record) for record in state.runtime_observations
        ],
        "pilot_knowledge": [asdict(record) for record in state.pilot_knowledge],
        "governance_receipts": [
            asdict(receipt) for receipt in state.governance_receipts
        ],
        "governed_records": [asdict(record) for record in state.governed_records],
        "communications": state.communications,
        "events": state.events,
        "promotion_candidates": state.promotion_candidates,
    }


def persist_run_state(state: Any, run_root: Path) -> None:
    run_dir = run_root / state.manifest.run_id
    run_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination = run_dir / "state.json"
    payload = json.dumps(export_run_state(state), indent=2, sort_keys=True) + "\n"
    temporary_path = _write_temporary_state(run_dir, payload)
    try:
        os.replace(temporary_path, destination)
        os.chmod(destination, 0o600)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def _write_temporary_state(run_dir: Path, payload: str) -> Path:
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        prefix=".state-",
        suffix=".tmp",
        dir=run_dir,
        delete=False,
    ) as temporary:
        os.chmod(temporary.name, 0o600)
        temporary.write(payload)
        temporary.flush()
        os.fsync(temporary.fileno())
        return Path(temporary.name)


def resolve_run_root(path: Path, project_root: Path) -> Path:
    resolved = path.expanduser().resolve()
    project = project_root.resolve()
    if resolved == project or project in resolved.parents:
        raise PreflightError("run persistence must remain outside the repository")
    resolved.mkdir(mode=0o700, parents=True, exist_ok=True)
    return resolved


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
