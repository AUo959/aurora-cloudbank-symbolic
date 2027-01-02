"""ORI-R03: run-local research records in the existing L1 station ledger.

Reference adapter for an already authorized L1 caller, not an authority gate,
actor, scheduler or canon promotion mechanism. No disk or network I/O.
"""

from __future__ import annotations

import copy
import math
from datetime import datetime
from typing import Any

from l1_runtime_types import EpistemicRecord, L1RunState

SUBJECT = "orion.research.v1"
PREFIX = "research:"
DISPOSITIONS = {
    "provisional", "ambiguous", "methodologically_exhausted", "referred",
    "reopened", "unresolved",
}
REPLICATION_CLASSES = {"not_replicated", "replicated", "independently_replicated"}
RUN_RESULTS = {"completed", "failed", "interrupted"}
# Field types are plain JSON. References are opaque, not executable instructions.
FIELDS = {
    "question": {
        "observation": str, "source_ref": str, "alternatives": list,
        "next_action": str,
    },
    "plan": {
        "question_id": str, "supersedes": (str, type(None)), "investigator": str,
        "contributors": list, "objective": str, "controls": list, "mode": str,
        "sampling_and_analysis": str, "budget_ref": str, "authority_ref": str,
        "review_refs": list, "stop_rules": list,
    },
    "plan_review": {"plan_id": str, "review_refs": list},
    "run_started": {
        "plan_id": str, "environment_ref": str, "code_revision": str,
        "model_revision": str, "tool_refs": list, "input_refs": list,
        "seed": (int, type(None)), "retry_of": (str, type(None)),
    },
    "run_ended": {
        "run_id": str, "result": str, "deviations": list,
        "resource_use_ref": str, "output_refs": list, "checkpoint_ref": str,
        "next_action": str,
    },
    "finding": {
        "plan_id": str, "claim": str, "scope": str, "run_end_ids": list,
        "contrary_evidence": list, "limitations": list, "replication_class": str,
        "disposition": str, "review_refs": list,
    },
    "dissent": {"finding_id": str, "objection": str, "evidence_refs": list},
    "status": {"question_id": str, "disposition": str, "reason": str, "next_action": str,
               "finding_id": (str, type(None))},
    "handoff": {
        "plan_id": str, "checkpoint_id": str, "recipient": str,
        "release_ref": str, "ack_ref": str, "relief_ref": str,
        "acknowledged_by": str, "acknowledged_checkpoint": str,
        "next_action": str,
    },
}
COMMON = {"schema_version", "layer", "station_run_id", "event_id", "previous",
          "kind", "actor", "recorded_at", "source_ref", "source_layer", "data"}


def is_research_record(record: EpistemicRecord) -> bool:
    """Identify research records, including the original shared subject."""
    return (record.subject == SUBJECT or record.subject.startswith(SUBJECT + ":")
            or record.record_id.startswith(PREFIX))


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _validate_fields(event: dict) -> None:
    _require(isinstance(event, dict) and set(event) == COMMON, "invalid research envelope")
    _require(type(event["schema_version"]) is int and event["schema_version"] == 1,
             "unsupported research schema")
    _require(event["layer"] == event["source_layer"] == "L1", "only L1 research records are accepted")
    for key in ("station_run_id", "event_id", "actor", "recorded_at", "source_ref", "kind"):
        _require(_text(event[key]), f"invalid {key}")
    _require(event["previous"] is None or _text(event["previous"]), "invalid previous reference")
    timestamp = datetime.fromisoformat(event["recorded_at"])
    _require(timestamp.utcoffset() is not None, "recorded_at requires a time zone")
    kind = event["kind"]
    _require(kind in FIELDS, "unsupported record kind")
    data = event["data"]
    _require(isinstance(data, dict) and set(data) == set(FIELDS[kind]), "invalid research data fields")
    _validate_data(kind, data)


def _validate_data(kind: str, data: dict) -> None:
    for field, expected in FIELDS[kind].items():
        value = data[field]
        _require(isinstance(value, expected) and type(value) is not bool, f"invalid {field}")
        if isinstance(value, str):
            _require(_text(value), f"empty {field}")
        elif isinstance(value, list):
            _require(all(_text(ref) for ref in value), f"invalid reference or text list: {field}")
    _validate_evidence_refs(data)


def _validate_evidence_refs(data: dict) -> None:
    for field in {"input_refs", "output_refs", "evidence_refs", "contrary_evidence"} & data.keys():
        for ref in data[field]:
            if ref in {"L2", "L3"} or ref.startswith(("L2:", "L3:")):
                parts = ref.split(":", 2)
                _require(len(parts) == 3 and all(_text(part) for part in parts[1:]),
                         f"invalid layer-qualified reference: {field}")


class ResearchHistory:
    """Rebuild a validated index from station records, without altering them."""

    def __init__(self, state: L1RunState):
        self.station_run_id = state.manifest.run_id
        self.tick = state.manifest.tick
        self.events: dict[str, dict] = {}
        self.latest_plan: dict[str, str] = {}
        self.custodian: dict[str, str] = {}
        self.reviewed_plans: set[str] = set()
        self.ended: dict[str, str] = {}
        self.disposition: dict[str, str] = {}
        self.last: str | None = None
        self.last_tick = -1
        ids: set[str] = set()
        for record in state.station_records:
            if is_research_record(record):
                _require(record.record_id not in ids, "duplicate research station record ID")
                self._read(record)
            ids.add(record.record_id)

    def _read(self, record: EpistemicRecord) -> None:
        event = record.value
        _validate_fields(event)
        _require(record.subject in {SUBJECT, SUBJECT + ":" + event["event_id"]}
                 and record.epistemic_class == "station_record"
                 and record.canon_status == "run_state", "invalid research epistemic envelope")
        _require(record.record_id == PREFIX + event["event_id"]
                 and record.provenance == event["source_ref"], "record identity or provenance mismatch")
        _require(math.isfinite(record.confidence) and 0 <= record.confidence <= 1,
                 "invalid confidence")
        _require(type(record.tick) is int and 0 <= record.tick <= self.tick
                 and record.tick >= self.last_tick, "invalid research tick")
        self._apply(event)
        self.last_tick = record.tick

    def _ref(self, event_id: str, kind: str) -> dict:
        event = self.events.get(event_id)
        _require(event is not None and event["kind"] == kind, f"missing or wrong {kind} reference")
        return event["data"]

    def _apply(self, event: dict) -> None:
        eid, kind, data = event["event_id"], event["kind"], event["data"]
        _require(event["station_run_id"] == self.station_run_id, "cross-run research record")
        _require(eid not in self.events and event["previous"] == self.last,
                 "duplicate event or broken append chain")
        handlers = {
            "question": self._apply_question,
            "plan": self._apply_plan,
            "run_started": self._apply_run_started,
            "run_ended": self._apply_run_ended,
            "finding": self._apply_finding,
            "dissent": self._apply_dissent,
            "status": self._apply_status,
            "handoff": self._apply_handoff,
            "plan_review": self._apply_plan_review,
        }
        handlers[kind](eid, event["actor"], data)
        self.events[eid] = copy.deepcopy(event)
        self.last = eid

    def _apply_question(self, eid: str, _actor: str, _data: dict) -> None:
        self.disposition[eid] = "unresolved"

    def _apply_plan(self, eid: str, actor: str, data: dict) -> None:
        qid = data["question_id"]
        self._ref(qid, "question")
        _require(data["supersedes"] == self.latest_plan.get(qid), "stale plan revision")
        if data["supersedes"] is not None:
            self._require_custodian(data["supersedes"], actor)
        _require(actor == data["investigator"], "plan investigator mismatch")
        _require(data["mode"] in {"exploratory", "confirmatory"}, "unknown plan mode")
        self.latest_plan[qid] = eid
        self.custodian[eid] = data["investigator"]

    def _apply_run_started(self, _eid: str, actor: str, data: dict) -> None:
        plan = data["plan_id"]
        plan_data = self._ref(plan, "plan")
        self._require_custodian(plan, actor)
        _require(self.latest_plan[plan_data["question_id"]] == plan, "cannot start a stale plan")
        _require(plan_data["mode"] != "confirmatory" or plan in self.reviewed_plans,
                 "confirmatory review pending")
        if data["retry_of"] is not None:
            earlier = self._ref(data["retry_of"], "run_ended")
            earlier_start = self._ref(earlier["run_id"], "run_started")
            _require(earlier_start["plan_id"] == plan and earlier["result"] != "completed",
                     "retry must reference failed or interrupted run of this plan")

    def _apply_run_ended(self, eid: str, actor: str, data: dict) -> None:
        started = self._ref(data["run_id"], "run_started")
        self._require_custodian(started["plan_id"], actor)
        _require(data["run_id"] not in self.ended and data["result"] in RUN_RESULTS,
                 "run already ended or unknown outcome")
        _require(data["result"] != "completed" or bool(data["output_refs"]),
                 "completed run requires an output receipt")
        self.ended[data["run_id"]] = eid

    def _apply_finding(self, _eid: str, _actor: str, data: dict) -> None:
        self._validate_finding(data)

    def _apply_dissent(self, _eid: str, _actor: str, data: dict) -> None:
        self._ref(data["finding_id"], "finding")

    def _apply_status(self, _eid: str, _actor: str, data: dict) -> None:
        self._ref(data["question_id"], "question")
        _require(data["disposition"] in DISPOSITIONS, "unknown disposition")
        finding = None
        if data["finding_id"] is not None:
            finding = self._ref(data["finding_id"], "finding")
            plan = self._ref(finding["plan_id"], "plan")
            _require(plan["question_id"] == data["question_id"], "status finding mismatch")
        if data["disposition"] == "provisional":
            _require(finding is not None and finding["disposition"] == "provisional",
                     "provisional status requires linked provisional finding")
        self.disposition[data["question_id"]] = data["disposition"]

    def _apply_handoff(self, _eid: str, actor: str, data: dict) -> None:
        plan = data["plan_id"]
        self._ref(plan, "plan")
        self._require_custodian(plan, actor)
        checkpoint = self._ref(data["checkpoint_id"], "run_ended")
        started = self._ref(checkpoint["run_id"], "run_started")
        _require(started["plan_id"] == plan and data["recipient"] != actor,
                 "handoff checkpoint or recipient mismatch")
        _require(data["acknowledged_by"] == data["recipient"]
                 and data["acknowledged_checkpoint"] == data["checkpoint_id"],
                 "handoff acknowledgment mismatch")
        _require(not any(self.events[run]["data"]["plan_id"] == plan
                         for run in self.pending_runs()),
                 "handoff requires terminal receipts for all runs of this plan")
        self.custodian[plan] = data["recipient"]

    def _apply_plan_review(self, _eid: str, actor: str, data: dict) -> None:
        plan = self._ref(data["plan_id"], "plan")
        _require(data["plan_id"] == self.latest_plan[plan["question_id"]],
                 "cannot review a stale plan")
        _require(actor not in {plan["investigator"], self.custodian[data["plan_id"]],
                               *plan["contributors"]},
                 "plan reviewer must be independent")
        _require(bool(data["review_refs"]), "plan review requires receipt references")
        self.reviewed_plans.add(data["plan_id"])

    def _require_custodian(self, plan: str, actor: str) -> None:
        _require(self.custodian.get(plan) == actor, "actor is not recorded research custodian")

    def _validate_finding(self, data: dict) -> None:
        self._ref(data["plan_id"], "plan")
        _require(data["disposition"] in DISPOSITIONS, "unknown finding disposition")
        _require(data["replication_class"] in REPLICATION_CLASSES, "unknown replication class")
        _require(bool(data["run_end_ids"]) and len(set(data["run_end_ids"])) == len(data["run_end_ids"]),
                 "finding requires distinct run receipts")
        completed = False
        for ref in data["run_end_ids"]:
            end = self._ref(ref, "run_ended")
            start = self._ref(end["run_id"], "run_started")
            _require(start["plan_id"] == data["plan_id"], "finding uses run from another plan")
            completed |= end["result"] == "completed"
        _require(data["disposition"] != "provisional" or completed,
                 "failed or interrupted runs alone cannot support a provisional finding")

    def pending_runs(self) -> list[str]:
        """An unclosed run remains pending after restart, never silently completed."""
        return [eid for eid, event in self.events.items()
                if event["kind"] == "run_started" and eid not in self.ended]


def append_research_record(state: L1RunState, event: dict, *, confidence: float) -> EpistemicRecord:
    """Append one checked record to a caller-owned L1 run state.

    Call only after verifying applicable source, actor, access and ORI-R02
    receipts externally. This function does not persist or authorize execution.
    Existing run persistence serializes the station ledger, not a second store.
    """
    history = ResearchHistory(state)
    _validate_fields(event)
    _require(isinstance(confidence, (int, float)) and not isinstance(confidence, bool)
             and 0 <= confidence <= 1 and math.isfinite(confidence), "invalid confidence")
    record = EpistemicRecord(
        record_id=PREFIX + event["event_id"], subject=SUBJECT + ":" + event["event_id"],
        value=copy.deepcopy(event),
        epistemic_class="station_record", provenance=event["source_ref"],
        confidence=confidence, tick=state.manifest.tick, canon_status="run_state",
    )
    history._read(record)
    _require(not any(r.record_id == record.record_id for r in state.station_records),
             "duplicate station record ID")
    state.station_records.append(record)
    return copy.deepcopy(record)
