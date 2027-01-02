#!/usr/bin/env python3
"""Governed Orion L1 run lifecycle.

This module is the live L1 bootstrap/runtime boundary. It deliberately does not
reuse ``.aurora/SIMULATION_STATE.json`` as genesis state and does not treat the
historical Phase-1 task benchmark as the entire Orion world.

Core invariants:
- preflight never advances L1;
- INIT creates a tick-zero, advancement-capable run;
- Pilot is an Earth-side institutional operator role, never an L1 entity;
- observation is instrumentation and does not alter world causality;
- ambiguous operator input is never silently transmitted into L1;
- epistemic states remain separate;
- canonical Lagrange-point siting is active while exact-point uncertainty is
  quarantined from causal use;
- communications use an approximate nonzero latency and require advancement;
- actionable state changes fail closed without an explicit Triplex receipt;
- normal runtime persistence is outside the repository and never promotes run
  state into primary canon automatically.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import uuid
from collections import Counter
from dataclasses import asdict
from itertools import islice
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from l1_background_crew import (
    background_limit,
    identified_background_count,
    identify_background_crew,
)
from l1_character_actor import BoundedCharacterActor, CharacterContext
from l1_character_actor_policy import POLICY_VERSION
from l1_embodiment import (
    assess_embodiment_readiness,
    build_initial_embodiment_state,
    embodiment_observation,
    validate_embodiment_projection,
    validate_embodiment_registry,
)
from l1_fleet import (
    OrdPhysicalMissionAdapter,
    OrdPhysicalMissionProposal,
    advance_fleet_world_process,
    build_initial_fleet_state,
    observation_for_focus,
    validate_fleet_identity_projection,
)
from l1_population import CoverageReport, cover_requirement
from l1_research_records import is_research_record
from l1_staffing import (
    PersonnelRecord,
    StaffingDecision,
    StaffingDemand,
    apply_staffing_decision,
    mark_persona_resolved,
    plan_staffing_action,
    record_personnel_observation,
    retire_staffing_seat,
    transfer_personnel_from_orion,
)
from l1_runtime_support import (
    GovernanceError,
    PreflightError,
    evaluate_preflight,
    event_for_roll,
    export_run_state,
    persist_run_state,
    read_json,
    required_int,
    resolve_cloudbank_revision,
    resolve_run_root,
    utcnow,
    validate_revision,
)
from l1_runtime_types import (
    DeterministicReplayRNG,
    EpistemicRecord,
    FleetEntityState,
    GovernanceReceipt,
    L1RunState,
    PopulationSnapshot,
    RunManifest,
    l1_run_state_from_payload,
)
from modules.ord.ord_policy_engine import DispatchOrder

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = PROJECT_ROOT / "config" / "l1_runtime_baseline.json"
CANON_PROVENANCE_PATH = PROJECT_ROOT / "config" / "canon_provenance.json"
FLEET_AUTHORITY_RECEIPT_PATH = (
    PROJECT_ROOT / "config" / "l1_fleet_authority_receipt.json"
)
EMBODIMENT_REGISTRY_PATH = PROJECT_ROOT / "config" / "l1_embodiment_registry.json"
DEFAULT_RUN_ROOT = Path(
    os.environ.get("AURORA_L1_RUN_ROOT", Path.home() / ".aurora" / "l1-runs")
)


class OrionL1Runtime:
    """Minimal governed L1 runtime sufficient for safe INIT and advancement."""

    def __init__(self, baseline_path: Path = BASELINE_PATH) -> None:
        self.baseline_path = baseline_path
        self.baseline = read_json(baseline_path)
        self.fleet_receipt: Optional[Dict[str, Any]] = None
        self.fleet_receipt_sha256: Optional[str] = None
        self.embodiment_registry: Optional[Dict[str, Any]] = None
        self.embodiment_registry_sha256: Optional[str] = None
        self.population = PopulationSnapshot.from_baseline(self.baseline)
        self.state: Optional[L1RunState] = None
        self._rng: Optional[DeterministicReplayRNG] = None
        self._run_root: Optional[Path] = None
        self._commander_actor = BoundedCharacterActor()
        self._ord_physical_adapter = OrdPhysicalMissionAdapter()

    def preflight(self) -> Dict[str, Any]:
        """Validate bootstrap invariants without creating or advancing a run."""
        self.fleet_receipt = None
        self.fleet_receipt_sha256 = None
        self.embodiment_registry = None
        self.embodiment_registry_sha256 = None
        report = evaluate_preflight(
            self.baseline,
            self.population,
            CANON_PROVENANCE_PATH,
            FLEET_AUTHORITY_RECEIPT_PATH,
            run_created=self.state is not None,
        )
        if report["ready"]:
            try:
                self.fleet_receipt = self._load_verified_fleet_receipt()
            except PreflightError as exc:
                report["blockers"].append(str(exc))
                report["ready"] = False
        try:
            self.embodiment_registry = self._load_verified_embodiment_registry()
        except PreflightError as exc:
            report["blockers"].append(str(exc))
            report["ready"] = False
        if self.embodiment_registry is None:
            report["embodiment"] = {
                "registry_status": "unavailable",
                "ready": False,
                "resume_blockers": [
                    {
                        "embodiment_id": "L1-EMB-REGISTRY",
                        "component": "L1 embodiment registry",
                        "provider_status": "unbound",
                        "blockers": ["registry_unavailable_or_invalid"],
                    }
                ],
            }
        else:
            report["embodiment"] = assess_embodiment_readiness(
                self.embodiment_registry
            )
        report["resume_ready"] = report["ready"] and report["embodiment"]["ready"]
        return report

    def _load_verified_fleet_receipt(self) -> Dict[str, Any]:
        """Read, hash, and parse the exact receipt bytes retained by the runtime."""
        expected_hash = self.baseline.get("authority", {}).get("fleet", {}).get(
            "receipt_sha256"
        )
        try:
            raw = FLEET_AUTHORITY_RECEIPT_PATH.read_bytes()
        except OSError as exc:
            raise PreflightError(
                "fleet authority receipt became unavailable after preflight"
            ) from exc
        actual_hash = hashlib.sha256(raw).hexdigest()
        if actual_hash != expected_hash:
            raise PreflightError(
                "fleet authority receipt hash changed after preflight"
            )
        try:
            receipt = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PreflightError(
                "fleet authority receipt became invalid after preflight"
            ) from exc
        if not isinstance(receipt, dict):
            raise PreflightError("fleet authority receipt must remain a JSON object")
        self.fleet_receipt_sha256 = actual_hash
        return receipt

    def _load_verified_embodiment_registry(self) -> Dict[str, Any]:
        """Bind exact non-activating registry bytes retained by this runtime."""
        authority = self.baseline.get("authority", {}).get(
            "embodiment_registry", {}
        )
        if (
            authority.get("status")
            != "verified_recovery_projection_activation_blocked"
        ):
            raise PreflightError("embodiment registry authority status is unsupported")
        if authority.get("projection_role") != "runtime_projection_non_authoritative":
            raise PreflightError("embodiment registry projection role is unsupported")
        if authority.get("activation_authority") is not False:
            raise PreflightError("embodiment registry cannot grant activation authority")
        if authority.get("registry_path") != "config/l1_embodiment_registry.json":
            raise PreflightError("embodiment registry path is unsupported")
        expected_hash = authority.get("registry_sha256")
        try:
            raw = EMBODIMENT_REGISTRY_PATH.read_bytes()
        except OSError as exc:
            raise PreflightError("embodiment registry is unavailable") from exc
        actual_hash = hashlib.sha256(raw).hexdigest()
        if actual_hash != expected_hash:
            raise PreflightError("embodiment registry hash does not match baseline")
        try:
            registry = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PreflightError("embodiment registry is invalid") from exc
        if not isinstance(registry, dict):
            raise PreflightError("embodiment registry must be a JSON object")
        try:
            validate_embodiment_registry(registry)
        except ValueError as exc:
            raise PreflightError("embodiment registry contract is invalid") from exc
        self.embodiment_registry_sha256 = actual_hash
        return registry

    def init_run(
        self,
        *,
        cloudbank_revision: str,
        seed: int,
        canonrec_revision: Optional[str] = None,
        run_root: Optional[Path] = None,
        persist: bool = True,
    ) -> L1RunState:
        """Create a tick-zero L1 run without advancing world state."""
        report = self.preflight()
        if not report["ready"]:
            raise PreflightError("; ".join(report["blockers"]))
        self._validate_revision(cloudbank_revision, "cloudbank_revision")
        seed = required_int(seed, "seed")
        canonrec_revision = self._resolve_canonrec_revision(canonrec_revision)
        resolved_run_root = self._prepare_run_root(run_root, persist)
        manifest = self._build_manifest(
            cloudbank_revision,
            canonrec_revision,
            seed,
        )
        new_state = self._build_initial_state(manifest)
        self.state = new_state
        self._rng = DeterministicReplayRNG(seed)
        self._run_root = resolved_run_root
        if persist:
            self._persist()
        return new_state

    def load_run(
        self,
        run_id: str,
        *,
        run_root: Optional[Path] = None,
    ) -> L1RunState:
        """Restore a persisted run and its deterministic replay position."""
        report = self.preflight()
        if not report["ready"]:
            raise PreflightError("; ".join(report["blockers"]))
        normalized_run_id = self._validated_run_id(run_id)
        resolved_run_root = self._resolve_run_root(run_root or DEFAULT_RUN_ROOT)
        state_path = resolved_run_root / normalized_run_id / "state.json"
        try:
            payload = read_json(state_path)
            restored = l1_run_state_from_payload(payload)
        except (OSError, ValueError, TypeError) as exc:
            raise PreflightError(
                "persisted L1 run state is unavailable or invalid"
            ) from exc
        source_contract_version = restored.manifest.runtime_contract_version
        self._validate_loaded_state(restored, normalized_run_id)
        self._upgrade_loaded_fleet(restored, source_contract_version)
        self._upgrade_loaded_embodiments(restored, source_contract_version)
        self.state = restored
        self._run_root = resolved_run_root
        self._restore_replay_generator(restored)
        return restored

    def _resolve_canonrec_revision(self, override: Optional[str]) -> str:
        expected = self.baseline["authority"]["canonrec"]["revision"]
        if override is not None and override != expected:
            raise PreflightError(
                "CanonRec revision override does not match the preflight authority receipt"
            )
        self._validate_revision(expected, "canonrec_revision")
        return expected

    def _prepare_run_root(
        self,
        run_root: Optional[Path],
        persist: bool,
    ) -> Optional[Path]:
        if not persist:
            return None
        return self._resolve_run_root(run_root or DEFAULT_RUN_ROOT)

    def _build_manifest(
        self,
        cloudbank_revision: str,
        canonrec_revision: str,
        seed: int,
    ) -> RunManifest:
        defaults = self.baseline["run_defaults"]
        return RunManifest(
            schema_version=1,
            runtime_contract_version=self.baseline["runtime_contract_version"],
            run_id=str(uuid.uuid4()),
            created_at=utcnow(),
            cloudbank_revision=cloudbank_revision,
            canonrec_revision=canonrec_revision,
            fleet_authority_receipt_sha256=self._require_fleet_receipt_sha256(),
            embodiment_registry_sha256=self._require_embodiment_registry_sha256(),
            seed=seed,
            station_cycle_length_minutes=int(defaults["station_cycle_length_minutes"]),
            station_cycle_minute=int(defaults["station_cycle_start_minute"]),
            tick=0,
            status="INITIALIZED",
            canon_status="run_state",
            active_quarantines=[
                "orion_exact_lagrange_point",
                "current_crew_81",
            ],
            population=self.population,
        )

    def _build_initial_state(self, manifest: RunManifest) -> L1RunState:
        return L1RunState(
            manifest=manifest,
            fleet=build_initial_fleet_state(self._require_fleet_receipt()),
            embodiments=build_initial_embodiment_state(
                self._require_embodiment_registry(),
                self._require_embodiment_registry_sha256(),
            ),
            world_state={
                "station": "Orion Station",
                "l1_status": "initialized",
                "pilot": {
                    "role": "Pilot",
                    "residency": "Earth",
                    "l1_entity": False,
                },
                "orbital_locus": {
                    "status": self.baseline["orbital_locus"]["status"],
                    "certainty": self.baseline["orbital_locus"]["certainty"],
                    "siting_class": self.baseline["orbital_locus"]["siting_class"],
                    "description": self.baseline["orbital_locus"][
                        "safe_runtime_description"
                    ],
                    "unresolved_parameters": copy.deepcopy(
                        self.baseline["orbital_locus"]["unresolved_parameters"]
                    ),
                },
                "communications": {
                    "latency": copy.deepcopy(
                        self.baseline["orbital_locus"]["communications_latency"]
                    )
                },
                "population": asdict(self.population),
            },
        )

    def plan_staffing(self, demand: StaffingDemand) -> StaffingDecision:
        """Plan from institutional evidence without mutating personnel state."""
        state = self._require_state()
        return plan_staffing_action(state.staffing, demand)

    def apply_staffing(
        self,
        demand: StaffingDemand,
        decision: StaffingDecision,
        *,
        receipt: GovernanceReceipt,
    ) -> Dict[str, Any]:
        """Apply a deterministic HR decision under complete Triplex authority."""
        state = self._require_state()
        self._require_complete_staffing_receipt(receipt)
        action = apply_staffing_decision(
            state.staffing,
            demand,
            decision,
            receipt_id=receipt.receipt_id,
            tick=state.manifest.tick,
        )
        state.governance_receipts.append(receipt)
        state.events.append(self._staffing_event(action))
        self._project_staffing_counters(state)
        self._persist_if_configured()
        return action

    def identify_background_crew(
        self,
        assignment: StaffingDemand,
        *,
        receipt: GovernanceReceipt,
    ) -> Dict[str, Any]:
        """Give an unnamed crew member already aboard a minimal run record."""
        state = self._require_state()
        self._require_complete_staffing_receipt(receipt)
        action = identify_background_crew(
            state.staffing,
            assignment,
            limit=background_limit(state.manifest.population),
            receipt_id=receipt.receipt_id,
            tick=state.manifest.tick,
        )
        self._record_staffing_action(state, action, receipt)
        return action

    def staffing_coverage(
        self,
        required: Mapping[str, int],
        named_by_department: Mapping[str, int],
    ) -> CoverageReport:
        """Report how named and unnamed crew meet a requirement, without changing the run."""
        state = self._require_state()
        assigned = Counter(named_by_department)
        assigned.update(
            record.department
            for record in state.staffing.personnel.values()
            if record.employment_status not in {"departed", "off_station"}
        )
        background = state.manifest.population.unresolved_or_background_crew
        if background is not None:
            background = max(0, background - identified_background_count(state.staffing))
        return cover_requirement(required, assigned, background)

    def observe_personnel(
        self,
        personnel_id: str,
        observations: Dict[str, str],
        *,
        provenance: str,
    ) -> PersonnelRecord:
        """Resolve only observed operational traits, never a generated biography."""
        state = self._require_state()
        record = record_personnel_observation(
            state.staffing,
            personnel_id,
            observations,
            provenance=provenance,
        )
        state.events.append(
            {
                "event_id": str(uuid.uuid4()),
                "tick": state.manifest.tick,
                "kind": "staffing_personnel_observation",
                "personnel_id": personnel_id,
                "observation_fields": sorted(observations),
                "provenance": provenance,
                "canon_status": "run_state",
            }
        )
        self._project_staffing_counters(state)
        self._persist_if_configured()
        return record

    def resolve_personnel_persona(
        self,
        personnel_id: str,
        *,
        receipt: GovernanceReceipt,
    ) -> Dict[str, Any]:
        """Resolve an observed run persona without promoting repository canon."""
        state = self._require_state()
        self._require_complete_staffing_receipt(receipt)
        action = mark_persona_resolved(
            state.staffing,
            personnel_id,
            receipt_id=receipt.receipt_id,
            tick=state.manifest.tick,
        )
        state.governance_receipts.append(receipt)
        state.events.append(self._staffing_event(action))
        self._project_staffing_counters(state)
        self._persist_if_configured()
        return action

    def transfer_personnel_off_station(
        self,
        personnel_id: str,
        *,
        provenance: str,
        rationale: str,
        receipt: GovernanceReceipt,
    ) -> Dict[str, Any]:
        """Transfer an assigned human from Orion without deleting identity."""
        state = self._require_state()
        self._require_complete_staffing_receipt(receipt)
        action = transfer_personnel_from_orion(
            state.staffing,
            personnel_id,
            provenance=provenance,
            rationale=rationale,
            receipt_id=receipt.receipt_id,
            tick=state.manifest.tick,
        )
        self._record_staffing_action(state, action, receipt)
        return action

    def retire_staffing_seat(
        self,
        staffing_seat: str,
        *,
        provenance: str,
        rationale: str,
        receipt: GovernanceReceipt,
    ) -> Dict[str, Any]:
        """Retire a vacant run-scoped role/seat under complete authority."""
        state = self._require_state()
        self._require_complete_staffing_receipt(receipt)
        action = retire_staffing_seat(
            state.staffing,
            staffing_seat,
            provenance=provenance,
            rationale=rationale,
            receipt_id=receipt.receipt_id,
            tick=state.manifest.tick,
        )
        self._record_staffing_action(state, action, receipt)
        return action

    def advance(self, elapsed_minutes: int = 15) -> Dict[str, Any]:
        """Advance autonomous station state; observation focus is not consulted."""
        state = self._require_state()
        if elapsed_minutes <= 0 or elapsed_minutes > 1440:
            raise ValueError("elapsed_minutes must be between 1 and 1440")
        if state.manifest.status not in {"INITIALIZED", "ACTIVE"}:
            raise RuntimeError("run is not advancement-capable")
        if self._rng is None:
            raise RuntimeError("runtime replay generator is unavailable")

        state.manifest.status = "ACTIVE"
        state.manifest.tick += 1
        state.manifest.station_cycle_minute = (
            state.manifest.station_cycle_minute + elapsed_minutes
        ) % state.manifest.station_cycle_length_minutes

        roll = self._rng.random()
        kind, summary = event_for_roll(roll)
        fleet_transitions = advance_fleet_world_process(
            state.fleet,
            seed=state.manifest.seed,
            tick=state.manifest.tick,
            elapsed_minutes=elapsed_minutes,
        )
        event = self._record_autonomous_event(
            elapsed_minutes,
            kind,
            summary,
            fleet_transitions,
        )
        self._deliver_queued_communications()
        self._queue_due_station_responses()
        self._persist_if_configured()
        return event

    def _record_autonomous_event(
        self,
        elapsed_minutes: int,
        kind: str,
        summary: str,
        fleet_transitions: list[Dict[str, Any]],
    ) -> Dict[str, Any]:
        state = self._require_state()
        event = {
            "event_id": str(uuid.uuid4()),
            "tick": state.manifest.tick,
            "elapsed_minutes": elapsed_minutes,
            "kind": kind,
            "summary": summary,
            "cause": "autonomous_world_process",
            "pilot_attention_influenced_probability": False,
            "governance": "standing_authority_routine",
            "fleet_transition_ids": [
                transition["transition_id"] for transition in fleet_transitions
            ],
            "canon_status": "run_state",
        }
        state.events.append(event)
        state.station_records.append(
            EpistemicRecord(
                record_id=str(uuid.uuid4()),
                subject=f"event:{event['event_id']}",
                value=summary,
                epistemic_class="station_record",
                provenance="autonomous_runtime_event_ledger",
                confidence=1.0,
                tick=state.manifest.tick,
            )
        )
        return event

    def _deliver_queued_communications(self) -> None:
        """Deliver prior-tick Earth traffic after a positive time advance."""
        state = self._require_state()
        latency = self.baseline["orbital_locus"]["communications_latency"]
        for message in state.communications:
            if not self._communication_is_due(message, state.manifest.tick):
                continue
            direction = self._communication_direction(message)
            if direction is None:
                raise RuntimeError("queued communication direction is unsupported")
            message["delivered_tick"] = state.manifest.tick
            message["latency"] = copy.deepcopy(latency)
            if direction == "earth_to_orion":
                self._record_station_delivery(message)
            else:
                self._record_earth_delivery(message)

    @staticmethod
    def _communication_is_due(message: Dict[str, Any], tick: int) -> bool:
        queued_tick = message.get("tick")
        return (
            message.get("status") == "queued"
            and isinstance(queued_tick, int)
            and not isinstance(queued_tick, bool)
            and queued_tick < tick
        )

    @staticmethod
    def _communication_direction(message: Dict[str, Any]) -> Optional[str]:
        direction = message.get("direction")
        if direction in {"earth_to_orion", "station_to_earth"}:
            return direction
        if direction is not None:
            return None
        if message.get("origin") == "Earth":
            return "earth_to_orion"
        if message.get("origin") == "Orion Station":
            return "station_to_earth"
        return None

    def _record_station_delivery(self, message: Dict[str, Any]) -> None:
        state = self._require_state()
        message["status"] = "delivered_to_station"
        station_record = EpistemicRecord(
            record_id=str(uuid.uuid4()),
            subject=f"communication:{message['message_id']}",
            value=self._communication_record_value(message),
            epistemic_class="station_record",
            provenance="earth_to_orion_communications_ledger",
            confidence=1.0,
            tick=state.manifest.tick,
        )
        state.station_records.append(station_record)
        self._record_direct_character_delivery(message, station_record)

    def _record_direct_character_delivery(
        self,
        message: Dict[str, Any],
        station_record: EpistemicRecord,
    ) -> None:
        target = message.get("target")
        if not isinstance(target, str) or not target:
            return
        state = self._require_state()
        state.character_knowledge.setdefault(target, []).append(
            EpistemicRecord(
                record_id=str(uuid.uuid4()),
                subject=station_record.subject,
                value=copy.deepcopy(station_record.value),
                epistemic_class="testimony",
                provenance="direct_communication_delivery",
                confidence=1.0,
                tick=state.manifest.tick,
            )
        )

    def _record_earth_delivery(self, message: Dict[str, Any]) -> None:
        state = self._require_state()
        message["status"] = "delivered_to_earth"
        state.pilot_knowledge.append(
            EpistemicRecord(
                record_id=str(uuid.uuid4()),
                subject=f"communication:{message['message_id']}",
                value=self._communication_record_value(message),
                epistemic_class="testimony",
                provenance="station_to_earth_communications_ledger",
                confidence=1.0,
                tick=state.manifest.tick,
            )
        )

    @staticmethod
    def _communication_record_value(message: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "message_id": message["message_id"],
            "origin": message["origin"],
            "sender_id": message["sender_id"],
            "target": message.get("target"),
            "content": message["content"],
            "status": message["status"],
        }

    def _queue_due_station_responses(self) -> None:
        state = self._require_state()
        replied_to = {
            item.get("reply_to_message_id")
            for item in state.communications
            if self._communication_direction(item) == "station_to_earth"
        }
        for message in tuple(state.communications):
            if not self._commander_response_is_due(message, replied_to):
                continue
            decision = self._commander_actor.decide(self._commander_context(message))
            response = self._build_commander_action_response(message, decision)
            decision["response_message_id"] = response["message_id"]
            decision["operational_steps"][-1]["message_id"] = response["message_id"]
            state.character_actions.append(decision)
            state.communications.append(response)
            self._record_character_action_knowledge(decision)

    def _commander_context(self, inbound: Dict[str, Any]) -> CharacterContext:
        state = self._require_state()
        recent_watch_records = (
            record for record in reversed(state.station_records) if not is_research_record(record)
        )
        watch_window = list(islice(recent_watch_records, 8))
        return CharacterContext(
            run_id=state.manifest.run_id,
            tick=state.manifest.tick,
            inbound=copy.deepcopy(inbound),
            station_records=tuple(asdict(item) for item in reversed(watch_window)),
            character_knowledge=tuple(
                asdict(item)
                for item in state.character_knowledge.get("CMD_001", [])[-8:]
            ),
            recent_events=tuple(copy.deepcopy(state.events[-8:])),
            prior_actions=tuple(
                copy.deepcopy(
                    [
                        item
                        for item in state.character_actions
                        if item.get("actor_id") == "CMD_001"
                    ][-8:]
                )
            ),
            unresolved_facts=self._commander_unresolved_facts(),
            governed_records=self._commander_governed_records(),
        )

    def _commander_governed_records(self) -> tuple[Dict[str, Any], ...]:
        """Bound actor context while retaining the current emergency fact."""
        state = self._require_state()
        latest_by_subject = {}
        for record in state.governed_records:
            latest_by_subject.pop(record.subject, None)
            latest_by_subject[record.subject] = record
        emergency = latest_by_subject.pop("emergency_active", None)
        limit = 7 if emergency is not None else 8
        records = list(latest_by_subject.values())[-limit:]
        if emergency is not None:
            records.append(emergency)
        return tuple(asdict(item) for item in records)

    def _commander_unresolved_facts(self) -> tuple[str, ...]:
        state = self._require_state()
        unresolved = list(
            state.world_state["orbital_locus"].get("unresolved_parameters", [])
        )
        if state.manifest.population.current_human_crew_complement is None:
            unresolved.append("exact_current_human_crew_complement")
        return tuple(unresolved)

    def _record_character_action_knowledge(
        self,
        decision: Dict[str, Any],
    ) -> None:
        state = self._require_state()
        knowledge = state.character_knowledge.setdefault("CMD_001", [])
        known_subjects = {item.subject for item in knowledge}
        station_by_id = {item.record_id: item for item in state.station_records}
        for item in decision["knowledge_inputs"]:
            if item.get("scope") != "station_record":
                continue
            source = station_by_id.get(item["record_id"])
            if source is None or source.subject in known_subjects:
                continue
            knowledge.append(self._character_review_record(source, decision))
            known_subjects.add(source.subject)
        knowledge.append(
            EpistemicRecord(
                record_id=str(uuid.uuid4()),
                subject=f"character_action:{decision['action_id']}",
                value={
                    "selected_action": decision["selected_action"],
                    "rationale": decision["rationale"],
                    "commitments": copy.deepcopy(decision["commitments"]),
                    "response_message_id": decision["response_message_id"],
                },
                epistemic_class="inference",
                provenance=decision["policy"],
                confidence=1.0,
                tick=state.manifest.tick,
            )
        )

    def _character_review_record(
        self,
        source: EpistemicRecord,
        decision: Dict[str, Any],
    ) -> EpistemicRecord:
        state = self._require_state()
        return EpistemicRecord(
            record_id=str(uuid.uuid4()),
            subject=source.subject,
            value=copy.deepcopy(source.value),
            epistemic_class="station_record",
            provenance=f"character_review:{decision['action_id']}:{source.provenance}",
            confidence=source.confidence,
            tick=state.manifest.tick,
        )

    def _commander_response_is_due(
        self,
        message: Dict[str, Any],
        replied_to: set[Any],
    ) -> bool:
        return (
            self._communication_direction(message) == "earth_to_orion"
            and message.get("status") == "delivered_to_station"
            and message.get("target") == "CMD_001"
            and message.get("message_id") not in replied_to
        )

    def _build_commander_action_response(
        self,
        inbound: Dict[str, Any],
        decision: Dict[str, Any],
    ) -> Dict[str, Any]:
        state = self._require_state()
        response_id = str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"aurora:l1:response:{decision['action_id']}",
            )
        )
        latency = self.baseline["orbital_locus"]["communications_latency"]
        return {
            "message_id": response_id,
            "reply_to_message_id": inbound["message_id"],
            "caused_by_action_id": decision["action_id"],
            "tick": state.manifest.tick,
            "direction": "station_to_earth",
            "sender_id": "CMD_001",
            "sender_name": decision["actor_name"],
            "origin": "Orion Station",
            "target": "pilot",
            "content": decision["response_content"],
            "status": "queued",
            "delivery_resolution": latency["delivery_resolution"],
            "modeled_one_way_light_time_seconds": latency[
                "modeled_one_way_light_time_seconds"
            ],
            "latency_certainty": latency["certainty"],
            "automatic_l1_action": False,
            "pilot_directed_content": False,
            "response_policy": decision["policy"],
            "canon_status": "run_state",
        }

    def observe(self, focus: str = "station") -> Dict[str, Any]:
        """Expose instrumentation without advancing or rearranging L1."""
        state = self._require_state()
        provider_payload = embodiment_observation(state, focus)
        if provider_payload is None:
            provider_payload = observation_for_focus(state, focus)
        recent = [asdict(item) for item in state.station_records[-5:]]
        payload = {
            "observation_id": str(uuid.uuid4()),
            "tick": state.manifest.tick,
            "focus": focus.strip() or "station",
            "instrumentation": True,
            "pilot_embodied": False,
            "generated_world_event": False,
            "records": recent if provider_payload is None else provider_payload["records"],
        }
        if provider_payload is not None:
            payload.update(
                {
                    key: copy.deepcopy(value)
                    for key, value in provider_payload.items()
                    if key not in {"tick", "records"}
                }
            )
        observation = EpistemicRecord(
            record_id=payload["observation_id"],
            subject=f"observation:{payload['focus']}",
            value=copy.deepcopy(payload),
            epistemic_class="runtime_observation",
            provenance="l1_observation_aperture",
            confidence=1.0,
            tick=state.manifest.tick,
        )
        state.runtime_observations.append(observation)
        state.pilot_knowledge.append(
            EpistemicRecord(
                record_id=str(uuid.uuid4()),
                subject=observation.subject,
                value=copy.deepcopy(payload),
                epistemic_class="pilot_knowledge",
                provenance=f"runtime_observation:{observation.record_id}",
                confidence=1.0,
                tick=state.manifest.tick,
            )
        )
        self._persist_if_configured()
        return copy.deepcopy(payload)

    def propose_ord_physical_mission(
        self,
        order: DispatchOrder,
        *,
        physical_mission_class: str,
        docking_location_class: str,
    ) -> OrdPhysicalMissionProposal:
        """Create a non-executing bridge proposal from ORD MCP policy."""
        self._require_state()
        return self._ord_physical_adapter.propose(
            order,
            physical_mission_class=physical_mission_class,
            docking_location_class=docking_location_class,
        )

    def activate_ord_physical_mission(
        self,
        proposal: OrdPhysicalMissionProposal,
        *,
        receipt: GovernanceReceipt,
    ) -> Dict[str, Any]:
        """Apply an explicit physical ORD mission without advancing simulation time."""
        state = self._require_state()
        transitions = self._ord_physical_adapter.activate(
            state.fleet,
            proposal,
            receipt=receipt,
            tick=state.manifest.tick,
        )
        state.governance_receipts.append(receipt)
        event = {
            "event_id": str(uuid.uuid4()),
            "tick": state.manifest.tick,
            "kind": "governed_ord_physical_mission_activation",
            "cause": "explicit_ord_physical_mission_adapter",
            "proposal_id": proposal.proposal_id,
            "policy_mission_id": proposal.policy_mission_id,
            "receipt_id": receipt.receipt_id,
            "transition_ids": [item["transition_id"] for item in transitions],
            "pilot_attention_influenced_probability": False,
            "canon_status": "run_state",
        }
        state.events.append(event)
        self._persist_if_configured()
        return event

    def route_operator_input(
        self,
        text: str,
        explicit_kind: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Route operator input; only explicit communications cross into L1."""
        normalized = text.strip()
        if explicit_kind == "communication":
            return self.send_communication(normalized)
        self._validate_operator_input_kind(explicit_kind)
        routed = self._route_control_input(normalized)
        if routed is not None:
            return routed
        return {
            "kind": "control",
            "action": "no_op",
            "transmitted": False,
            "reason": "ambiguous operator input defaults to control-plane handling",
        }

    @staticmethod
    def _validate_operator_input_kind(explicit_kind: Optional[str]) -> None:
        if explicit_kind in {None, "control"}:
            return
        raise ValueError("explicit_kind must be 'control', 'communication', or None")

    def _route_control_input(self, normalized: str) -> Optional[Dict[str, Any]]:
        lowered = normalized.lower()
        if lowered in {"continue", "advance", "next"}:
            return {
                "kind": "control",
                "action": "advance",
                "event": self.advance(),
            }
        for prefix in ("observe ", "show "):
            if lowered.startswith(prefix):
                focus = normalized[len(prefix) :].strip() or "station"
                return {
                    "kind": "control",
                    "action": "observe",
                    "observation": self.observe(focus),
                }
        if lowered.startswith("stay with"):
            focus = normalized[len("stay with") :].strip() or "current aperture"
            return {
                "kind": "control",
                "action": "observe",
                "observation": self.observe(focus),
            }
        return None

    def send_communication(
        self,
        content: str,
        target: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Queue explicit Earth→Orion communication without auto-executing it."""
        state = self._require_state()
        if not content:
            raise ValueError("communication content cannot be empty")
        latency = self.baseline["orbital_locus"]["communications_latency"]
        message = {
            "message_id": str(uuid.uuid4()),
            "tick": state.manifest.tick,
            "direction": "earth_to_orion",
            "sender_id": "pilot",
            "sender_name": "Pilot",
            "origin": "Earth",
            "target": target,
            "content": content,
            "status": "queued",
            "delivery_resolution": latency["delivery_resolution"],
            "modeled_one_way_light_time_seconds": latency[
                "modeled_one_way_light_time_seconds"
            ],
            "latency_certainty": latency["certainty"],
            "automatic_l1_action": False,
            "canon_status": "run_state",
        }
        state.communications.append(message)
        self._persist_if_configured()
        return {"kind": "communication", "message": message}

    def record_character_belief(
        self,
        character_id: str,
        subject: str,
        value: Any,
        *,
        confidence: float,
        provenance: str,
    ) -> EpistemicRecord:
        state = self._require_state()
        record = EpistemicRecord(
            record_id=str(uuid.uuid4()),
            subject=subject,
            value=value,
            epistemic_class="character_belief",
            provenance=provenance,
            confidence=confidence,
            tick=state.manifest.tick,
        )
        state.character_knowledge.setdefault(character_id, []).append(record)
        self._persist_if_configured()
        return record

    def apply_governed_event(
        self,
        *,
        subject: str,
        value: Any,
        receipt: GovernanceReceipt,
    ) -> EpistemicRecord:
        """Apply an exceptional fact only after complete Triplex authorization."""
        state = self._require_state()
        if not receipt.complete:
            raise GovernanceError(
                "Triplex authorization incomplete; actionable event rejected"
            )
        record = EpistemicRecord(
            record_id=str(uuid.uuid4()),
            subject=subject,
            value=value,
            epistemic_class="world_fact",
            provenance=f"triplex:{receipt.receipt_id}:{receipt.provenance}",
            confidence=1.0,
            tick=state.manifest.tick,
        )
        state.governance_receipts.append(receipt)
        state.governed_records.append(record)
        state.world_state[subject] = value
        state.events.append(
            {
                "event_id": str(uuid.uuid4()),
                "tick": state.manifest.tick,
                "kind": "governed_action",
                "subject": subject,
                "record_id": record.record_id,
                "receipt_id": receipt.receipt_id,
                "canon_status": "run_state",
            }
        )
        self._persist_if_configured()
        return record

    def nominate_for_canon_review(
        self,
        record_id: str,
        rationale: str,
    ) -> Dict[str, Any]:
        """Mark a run artifact as a candidate only; never mutate repository canon."""
        state = self._require_state()
        candidate = {
            "candidate_id": str(uuid.uuid4()),
            "source_record_id": record_id,
            "rationale": rationale,
            "status": "candidate_promotion",
            "repository_mutated": False,
            "tick": state.manifest.tick,
        }
        state.promotion_candidates.append(candidate)
        self._persist_if_configured()
        return candidate

    def close(self) -> None:
        state = self._require_state()
        state.manifest.status = "CLOSED"
        self._persist_if_configured()

    def export_state(self) -> Dict[str, Any]:
        state = self._require_state()
        return export_run_state(state)

    @staticmethod
    def resolve_cloudbank_revision(project_root: Path = PROJECT_ROOT) -> str:
        """Resolve a checked-out git SHA without executing a subprocess."""
        return resolve_cloudbank_revision(project_root)

    def _persist_if_configured(self) -> None:
        if self._run_root is not None:
            self._persist()

    def _persist(self) -> None:
        state = self._require_state()
        if self._run_root is None:
            raise RuntimeError("run persistence root is not configured")
        persist_run_state(state, self._run_root)

    def _validate_loaded_state(self, state: L1RunState, run_id: str) -> None:
        manifest = state.manifest
        if manifest.run_id != run_id:
            raise PreflightError("persisted run ID does not match its persistence path")
        if manifest.schema_version != 1:
            raise PreflightError("persisted run schema version is unsupported")
        compatible_versions = self.baseline.get(
            "compatible_persisted_contract_versions",
            [self.baseline["runtime_contract_version"]],
        )
        if manifest.runtime_contract_version not in compatible_versions:
            raise PreflightError("persisted run contract does not match this runtime")
        if (
            manifest.canonrec_revision
            != self.baseline["authority"]["canonrec"]["revision"]
        ):
            raise PreflightError(
                "persisted run CanonRec revision does not match preflight"
            )
        self._validate_revision(manifest.cloudbank_revision, "cloudbank_revision")
        self._validate_revision(manifest.canonrec_revision, "canonrec_revision")
        self._validate_loaded_fleet_receipt_digest(state)
        self._validate_loaded_embodiment_registry_digest(state)
        if manifest.tick < 0:
            raise PreflightError("persisted run tick cannot be negative")
        if (
            not 0
            <= manifest.station_cycle_minute
            < manifest.station_cycle_length_minutes
        ):
            raise PreflightError("persisted station cycle minute is out of range")
        manifest.population.validate()
        self._validate_loaded_world_state(state)
        self._validate_loaded_communications(state)
        self._validate_loaded_character_actions(state)
        self._validate_autonomous_event_replay(state)
        self._validate_loaded_fleet(state)
        self._validate_loaded_staffing(state)
        self._validate_loaded_embodiments(state)

    @staticmethod
    def _validate_loaded_staffing(state: L1RunState) -> None:
        try:
            state.staffing.validate()
        except ValueError as exc:
            raise PreflightError("persisted staffing state is invalid") from exc
        receipts = OrionL1Runtime._complete_receipt_ids(state)
        if not OrionL1Runtime._staffing_receipts_are_complete(state, receipts):
            raise PreflightError(
                "persisted staffing action lacks complete Triplex evidence"
            )
        if not OrionL1Runtime._staffing_actions_match_events(state):
            raise PreflightError(
                "persisted staffing action lacks matching audit event"
            )
        OrionL1Runtime._validate_loaded_staffing_projection(state)

    @staticmethod
    def _validate_loaded_staffing_projection(state: L1RunState) -> None:
        population = state.world_state.get("population")
        if not isinstance(population, dict):
            raise PreflightError("persisted population projection must be an object")
        projection = population.get("run_staffing")
        if not state.staffing.actions and projection is None:
            if state.staffing.personnel or state.staffing.seats:
                raise PreflightError(
                    "persisted staffing ledger requires a population projection"
                )
            return
        expected = OrionL1Runtime._staffing_counter_payload(state)
        if projection != expected:
            raise PreflightError(
                "persisted staffing counters do not match personnel state"
            )

    @staticmethod
    def _complete_receipt_ids(state: L1RunState) -> set[str]:
        return {
            receipt.receipt_id
            for receipt in state.governance_receipts
            if receipt.complete
        }

    @staticmethod
    def _staffing_receipts_are_complete(
        state: L1RunState,
        receipts: set[str],
    ) -> bool:
        return all(
            action.get("receipt_id") in receipts
            for action in state.staffing.actions
        )

    @staticmethod
    def _staffing_actions_match_events(state: L1RunState) -> bool:
        actions = {
            action["action_id"]: action for action in state.staffing.actions
        }
        events = [
            event
            for event in state.events
            if event.get("kind") == "governed_staffing_action"
        ]
        if len(events) != len(actions):
            return False
        for event in events:
            action = actions.get(event.get("staffing_action_id"))
            if action is None:
                return False
            expected = (
                action.get("receipt_id"),
                action.get("personnel_id"),
                action.get("staffing_seat"),
                action.get("tick"),
            )
            actual = (
                event.get("receipt_id"),
                event.get("personnel_id"),
                event.get("staffing_seat"),
                event.get("tick"),
            )
            if actual != expected:
                return False
        return True

    @staticmethod
    def _validate_loaded_world_state(state: L1RunState) -> None:
        world_state = state.world_state
        locus = world_state.get("orbital_locus")
        pilot = world_state.get("pilot")
        if not isinstance(world_state.get("station"), str):
            raise PreflightError("persisted world state lacks its station identity")
        if not isinstance(locus, dict) or not isinstance(
            locus.get("unresolved_parameters"), list
        ):
            raise PreflightError("persisted world state lacks its orbital locus")
        if not isinstance(pilot, dict) or (
            pilot.get("residency") != "Earth" or pilot.get("l1_entity") is not False
        ):
            raise PreflightError("persisted world state violates the Pilot boundary")

    def _validate_loaded_character_actions(self, state: L1RunState) -> None:
        action_ids = set()
        response_ids = set()
        messages = {item["message_id"]: item for item in state.communications}
        for index, action in enumerate(state.character_actions):
            prefix = f"persisted character action {index}"
            action_id = self._require_action_string(action, "action_id", prefix)
            actor_id = self._require_action_string(action, "actor_id", prefix)
            trigger_id = self._require_action_string(
                action, "trigger_message_id", prefix
            )
            response_id = self._require_action_string(
                action, "response_message_id", prefix
            )
            self._require_action_string(action, "selected_action", prefix)
            policy = self._require_action_string(action, "policy", prefix)
            self._require_action_string(action, "response_content", prefix)
            if actor_id != "CMD_001" or policy != POLICY_VERSION:
                raise PreflightError(f"{prefix} actor or policy is unsupported")
            if action_id in action_ids:
                raise PreflightError("persisted character actions contain duplicate IDs")
            if response_id in response_ids:
                raise PreflightError(
                    "persisted character actions reuse a response communication"
                )
            self._validate_character_action_references(
                prefix, trigger_id, response_id, messages
            )
            self._validate_character_action_links(prefix, action, messages)
            self._validate_character_action_tick(
                prefix, action.get("tick"), state.manifest.tick
            )
            action_ids.add(action_id)
            response_ids.add(response_id)
        self._validate_character_response_coverage(messages, response_ids)

    def _validate_character_response_coverage(
        self,
        messages: Dict[str, Dict[str, Any]],
        response_ids: set[str],
    ) -> None:
        unlinked_responses = {
            message_id
            for message_id, message in messages.items()
            if self._communication_direction(message) == "station_to_earth"
            and message_id not in response_ids
        }
        if unlinked_responses:
            raise PreflightError(
                "persisted station-to-Earth communication lacks a character action"
            )

    @staticmethod
    def _validate_character_action_references(
        prefix: str,
        trigger_id: str,
        response_id: str,
        messages: Dict[str, Dict[str, Any]],
    ) -> None:
        if trigger_id not in messages or response_id not in messages:
            raise PreflightError(f"{prefix} references an unavailable communication")

    @staticmethod
    def _validate_character_action_tick(
        prefix: str,
        tick: Any,
        manifest_tick: int,
    ) -> None:
        if type(tick) is not int or not 0 <= tick <= manifest_tick:
            raise PreflightError(f"{prefix} tick is invalid")

    def _validate_character_action_links(
        self,
        prefix: str,
        action: Dict[str, Any],
        messages: Dict[str, Dict[str, Any]],
    ) -> None:
        action_id = action["action_id"]
        actor_id = action["actor_id"]
        policy = action["policy"]
        trigger_id = action["trigger_message_id"]
        response_id = action["response_message_id"]
        trigger = messages[trigger_id]
        response = messages[response_id]
        expected_response_fields = {
            "reply_to_message_id": trigger_id,
            "caused_by_action_id": action_id,
            "sender_id": actor_id,
            "response_policy": policy,
            "content": action["response_content"],
        }
        links_match = (
            self._communication_direction(trigger) == "earth_to_orion"
            and self._communication_direction(response) == "station_to_earth"
            and all(
                response.get(field) == expected
                for field, expected in expected_response_fields.items()
            )
        )
        if not links_match:
            raise PreflightError(f"{prefix} communication causality is inconsistent")

    @staticmethod
    def _require_action_string(
        action: Dict[str, Any],
        field: str,
        prefix: str,
    ) -> str:
        value = action.get(field)
        if not isinstance(value, str) or not value:
            raise PreflightError(f"{prefix} {field} must be a non-empty string")
        return value

    def _validate_autonomous_event_replay(self, state: L1RunState) -> None:
        autonomous_events = [
            event
            for event in state.events
            if event.get("cause") == "autonomous_world_process"
        ]
        if len(autonomous_events) != state.manifest.tick:
            raise PreflightError(
                "persisted autonomous event ledger does not match run tick"
            )
        for expected_tick, event in enumerate(autonomous_events, start=1):
            event_tick = event.get("tick")
            if (type(event_tick), event_tick) != (int, expected_tick):
                raise PreflightError(
                    "persisted autonomous event ledger is not contiguous"
                )
            elapsed = event.get("elapsed_minutes")
            if type(elapsed) is not int or elapsed <= 0:
                raise PreflightError(
                    "persisted autonomous event elapsed time is invalid"
                )

    def _validate_loaded_fleet(self, state: L1RunState) -> None:
        try:
            state.fleet.validate()
            if state.fleet.provider_status == "bound":
                validate_fleet_identity_projection(
                    state.fleet,
                    self._require_fleet_receipt(),
                )
        except ValueError as exc:
            raise PreflightError("persisted fleet state is invalid") from exc
        current_version = self.baseline["runtime_contract_version"]
        if (
            state.manifest.runtime_contract_version == current_version
            and state.fleet.provider_status != "bound"
        ):
            raise PreflightError("persisted current-contract fleet provider is unbound")
        if (
            state.fleet.provider_status == "bound"
            and state.fleet.process_position != state.manifest.tick
        ):
            raise PreflightError("persisted fleet replay position does not match run tick")
        self._validate_loaded_ord_adapter_evidence(state)

    def _validate_loaded_fleet_receipt_digest(self, state: L1RunState) -> None:
        manifest = state.manifest
        digest = manifest.fleet_authority_receipt_sha256
        if manifest.runtime_contract_version == "1.1.0":
            if digest is not None:
                raise PreflightError(
                    "persisted contract 1.1.0 cannot claim a fleet receipt digest"
                )
            return
        if manifest.runtime_contract_version == "1.2.0" and digest is None:
            return
        if digest != self._require_fleet_receipt_sha256():
            raise PreflightError(
                "persisted fleet authority receipt digest does not match runtime"
            )

    def _validate_loaded_embodiment_registry_digest(self, state: L1RunState) -> None:
        manifest = state.manifest
        digest = manifest.embodiment_registry_sha256
        if manifest.runtime_contract_version in {"1.1.0", "1.2.0"}:
            if digest is not None:
                raise PreflightError(
                    "persisted pre-1.3.0 contract cannot claim an embodiment digest"
                )
            return
        if digest != self._require_embodiment_registry_sha256():
            raise PreflightError(
                "persisted embodiment registry digest does not match runtime"
            )

    def _validate_loaded_embodiments(self, state: L1RunState) -> None:
        try:
            state.embodiments.validate()
            if state.embodiments.registry_status == "bound":
                validate_embodiment_projection(
                    state.embodiments,
                    self._require_embodiment_registry(),
                    self._require_embodiment_registry_sha256(),
                )
        except ValueError as exc:
            raise PreflightError("persisted embodiment state is invalid") from exc
        current_version = self.baseline["runtime_contract_version"]
        if (
            state.manifest.runtime_contract_version == current_version
            and state.embodiments.registry_status != "bound"
        ):
            raise PreflightError(
                "persisted current-contract embodiment registry is unbound"
            )

    def _validate_loaded_ord_adapter_evidence(self, state: L1RunState) -> None:
        active_entities = [
            entity
            for entity in state.fleet.entities.values()
            if entity.mission_state_class == "active_explicit_adapter"
        ]
        for entity in active_entities:
            transition = self._loaded_adapter_transition(state, entity)
            receipt_id = transition.get("governance_receipt_id")
            self._require_loaded_triplex_receipt(state, receipt_id)
            self._require_loaded_adapter_event(state, entity, transition, receipt_id)

    @staticmethod
    def _loaded_adapter_transition(
        state: L1RunState,
        entity: FleetEntityState,
    ) -> Dict[str, Any]:
        candidates = [
            item
            for item in state.fleet.transitions
            if OrionL1Runtime._is_adapter_transition_for_entity(item, entity)
        ]
        if len(candidates) != 1:
            raise PreflightError(
                "persisted ORD adapter state lacks an exact activation transition"
            )
        transition = candidates[0]
        if not OrionL1Runtime._adapter_transition_matches_entity(
            transition,
            entity,
        ):
            raise PreflightError(
                "persisted ORD adapter transition does not match active fleet state"
            )
        transition_id = transition.get("transition_id")
        if not isinstance(transition_id, str) or not transition_id:
            raise PreflightError(
                "persisted ORD adapter transition lacks transition identity"
            )
        return transition

    @staticmethod
    def _is_adapter_transition_for_entity(
        transition: Dict[str, Any],
        entity: FleetEntityState,
    ) -> bool:
        return (
            transition.get("fleet_id") == entity.fleet_id
            and transition.get("tick") == entity.last_transition_tick
            and transition.get("cause") == "explicit_ord_physical_mission_adapter"
        )

    @staticmethod
    def _adapter_transition_matches_entity(
        transition: Dict[str, Any],
        entity: FleetEntityState,
    ) -> bool:
        after = transition.get("after")
        expected = {
            "status": entity.status,
            "mission_state_class": entity.mission_state_class,
            "docking_location_class": entity.docking_location_class,
            "mission_id": entity.mission_id,
            "mission_class": entity.mission_class,
        }
        return isinstance(after, dict) and all(
            after.get(field) == value for field, value in expected.items()
        )

    @staticmethod
    def _require_loaded_triplex_receipt(
        state: L1RunState,
        receipt_id: Any,
    ) -> None:
        if not isinstance(receipt_id, str) or not receipt_id:
            raise PreflightError(
                "persisted ORD adapter transition lacks Triplex receipt identity"
            )
        if not any(
            receipt.receipt_id == receipt_id and receipt.complete
            for receipt in state.governance_receipts
        ):
            raise PreflightError(
                "persisted ORD adapter transition lacks complete Triplex evidence"
            )

    @staticmethod
    def _require_loaded_adapter_event(
        state: L1RunState,
        entity: FleetEntityState,
        transition: Dict[str, Any],
        receipt_id: str,
    ) -> None:
        transition_id = transition["transition_id"]
        matching_events = [
            event
            for event in state.events
            if OrionL1Runtime._is_loaded_adapter_event(
                event,
                entity,
                transition,
                receipt_id,
                transition_id,
            )
        ]
        if len(matching_events) != 1:
            raise PreflightError(
                "persisted ORD adapter transition lacks a governed activation event"
            )

    @staticmethod
    def _is_loaded_adapter_event(
        event: Dict[str, Any],
        entity: FleetEntityState,
        transition: Dict[str, Any],
        receipt_id: str,
        transition_id: str,
    ) -> bool:
        transition_ids = event.get("transition_ids")
        return (
            event.get("kind") == "governed_ord_physical_mission_activation"
            and event.get("cause") == "explicit_ord_physical_mission_adapter"
            and event.get("tick") == transition.get("tick")
            and event.get("proposal_id") == entity.mission_id
            and event.get("receipt_id") == receipt_id
            and isinstance(transition_ids, list)
            and transition_id in transition_ids
        )

    def _upgrade_loaded_fleet(
        self,
        state: L1RunState,
        source_contract_version: str,
    ) -> None:
        current_version = self.baseline["runtime_contract_version"]
        receipt = self._require_fleet_receipt()
        if state.fleet.provider_status == "unbound":
            state.fleet = build_initial_fleet_state(receipt)
            autonomous_events = [
                event
                for event in state.events
                if event.get("cause") == "autonomous_world_process"
            ]
            for event in autonomous_events:
                advance_fleet_world_process(
                    state.fleet,
                    seed=state.manifest.seed,
                    tick=event["tick"],
                    elapsed_minutes=event["elapsed_minutes"],
                )
            state.fleet.migrated_from_contract_version = source_contract_version
            state.manifest.fleet_authority_receipt_sha256 = (
                self._require_fleet_receipt_sha256()
            )
        if state.fleet.authority_receipt_id != receipt.get("receipt_id"):
            raise PreflightError("persisted fleet authority receipt does not match runtime")
        try:
            validate_fleet_identity_projection(state.fleet, receipt)
        except ValueError as exc:
            raise PreflightError(
                "persisted fleet identities do not match runtime authority receipt"
            ) from exc
        if state.manifest.fleet_authority_receipt_sha256 is None:
            state.manifest.fleet_authority_receipt_sha256 = (
                self._require_fleet_receipt_sha256()
            )
        state.manifest.runtime_contract_version = current_version

    def _upgrade_loaded_embodiments(
        self,
        state: L1RunState,
        source_contract_version: str,
    ) -> None:
        registry = self._require_embodiment_registry()
        digest = self._require_embodiment_registry_sha256()
        if state.embodiments.registry_status == "unbound":
            state.embodiments = build_initial_embodiment_state(registry, digest)
            state.embodiments.migrated_from_contract_version = source_contract_version
        try:
            validate_embodiment_projection(state.embodiments, registry, digest)
        except ValueError as exc:
            raise PreflightError(
                "persisted embodiment projection does not match runtime registry"
            ) from exc
        state.manifest.embodiment_registry_sha256 = digest
        state.manifest.runtime_contract_version = self.baseline[
            "runtime_contract_version"
        ]

    def _validate_loaded_communications(self, state: L1RunState) -> None:
        message_ids = set()
        for index, message in enumerate(state.communications):
            self._validate_loaded_communication(message, index)
            message_id = message["message_id"]
            if message_id in message_ids:
                raise PreflightError("persisted communications contain duplicate IDs")
            message_ids.add(message_id)

    def _validate_loaded_communication(
        self,
        message: Dict[str, Any],
        index: int,
    ) -> None:
        prefix = f"persisted communication {index}"
        self._require_message_string(message, "message_id", prefix)
        self._require_message_string(message, "content", prefix)
        self._require_message_string(message, "sender_id", prefix)
        self._require_message_string(message, "origin", prefix)
        if type(message.get("tick")) is not int:
            raise PreflightError(f"{prefix} tick must be an integer")
        status = message.get("status")
        if status not in {
            "queued",
            "delivered_to_station",
            "delivered_to_earth",
        }:
            raise PreflightError(f"{prefix} status is unsupported")
        direction = self._communication_direction(message)
        if direction is None:
            raise PreflightError(f"{prefix} direction is unsupported")
        allowed_statuses = {
            "earth_to_orion": {"queued", "delivered_to_station"},
            "station_to_earth": {"queued", "delivered_to_earth"},
        }[direction]
        if status not in allowed_statuses:
            raise PreflightError(f"{prefix} status contradicts direction")
        expected_origin = {
            "earth_to_orion": "Earth",
            "station_to_earth": "Orion Station",
        }[direction]
        if message["origin"] != expected_origin:
            raise PreflightError(f"{prefix} origin does not match direction")

    @staticmethod
    def _require_message_string(
        message: Dict[str, Any],
        field: str,
        prefix: str,
    ) -> None:
        value = message.get(field)
        if not isinstance(value, str) or not value:
            raise PreflightError(f"{prefix} {field} must be a non-empty string")

    def _restore_replay_generator(self, state: L1RunState) -> None:
        self._rng = DeterministicReplayRNG(state.manifest.seed)
        autonomous_event_count = sum(
            event.get("cause") == "autonomous_world_process" for event in state.events
        )
        for _ in range(autonomous_event_count):
            self._rng.random()

    @staticmethod
    def _validated_run_id(run_id: str) -> str:
        try:
            normalized = str(uuid.UUID(run_id))
        except (AttributeError, TypeError, ValueError) as exc:
            raise PreflightError("run_id must be a canonical UUID") from exc
        if normalized != run_id:
            raise PreflightError("run_id must be a canonical UUID")
        return normalized

    @staticmethod
    def _resolve_run_root(path: Path) -> Path:
        return resolve_run_root(path, PROJECT_ROOT)

    @staticmethod
    def _validate_revision(value: str, field_name: str) -> None:
        validate_revision(value, field_name)

    def _require_fleet_receipt(self) -> Dict[str, Any]:
        if self.fleet_receipt is None:
            raise PreflightError("fleet authority receipt is unavailable after preflight")
        return self.fleet_receipt

    @staticmethod
    def _require_complete_staffing_receipt(receipt: GovernanceReceipt) -> None:
        if not receipt.complete:
            raise GovernanceError(
                "Triplex authorization incomplete; staffing action rejected"
            )

    @staticmethod
    def _staffing_event(action: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "event_id": str(uuid.uuid4()),
            "tick": action["tick"],
            "kind": "governed_staffing_action",
            "staffing_action_id": action["action_id"],
            "personnel_id": action.get("personnel_id"),
            "staffing_seat": action.get("staffing_seat"),
            "receipt_id": action["receipt_id"],
            "canon_status": action["canon_status"],
        }

    @staticmethod
    def _staffing_counter_payload(state: L1RunState) -> Dict[str, int]:
        identified = identified_background_count(state.staffing)
        return {
            # Written only when used, so runs saved before this counter still match.
            **({"background_crew_identified": identified} if identified else {}),
            "operational_personnel_records": len(state.staffing.personnel),
            "human_complement_delta": state.staffing.human_complement_delta,
            "persona_resolved_delta": state.staffing.persona_resolved_delta,
            "active_staffing_seats": sum(
                seat.status == "active" for seat in state.staffing.seats.values()
            ),
            "retired_staffing_seats": sum(
                seat.status == "retired" for seat in state.staffing.seats.values()
            ),
        }

    def _record_staffing_action(
        self,
        state: L1RunState,
        action: Dict[str, Any],
        receipt: GovernanceReceipt,
    ) -> None:
        state.governance_receipts.append(receipt)
        state.events.append(self._staffing_event(action))
        self._project_staffing_counters(state)
        self._persist_if_configured()

    @staticmethod
    def _project_staffing_counters(state: L1RunState) -> None:
        population = state.world_state.setdefault("population", {})
        if not isinstance(population, dict):
            raise PreflightError("runtime population projection must be a JSON object")
        population["run_staffing"] = OrionL1Runtime._staffing_counter_payload(state)

    def _require_fleet_receipt_sha256(self) -> str:
        if self.fleet_receipt_sha256 is None:
            raise PreflightError(
                "fleet authority receipt digest is unavailable after preflight"
            )
        return self.fleet_receipt_sha256

    def _require_embodiment_registry(self) -> Dict[str, Any]:
        if self.embodiment_registry is None:
            raise PreflightError("embodiment registry is unavailable after preflight")
        return self.embodiment_registry

    def _require_embodiment_registry_sha256(self) -> str:
        if self.embodiment_registry_sha256 is None:
            raise PreflightError(
                "embodiment registry digest is unavailable after preflight"
            )
        return self.embodiment_registry_sha256

    def _require_state(self) -> L1RunState:
        if self.state is None:
            raise RuntimeError("INIT has not created an L1 run")
        return self.state
