"""Insight Ledger mirror for continuity policy records and decisions (issue #1380, phase 4).

Every consent, grant, confirmation, revocation and decision receipt the policy store
appends is also written as an AUDIT entry in the Insight Ledger, inside the same
store transaction, so the ledger's hash chain covers policy history alongside the
continuity asset events. The store stays the source for evaluation; the ledger is
the tamper-evident audit trail. Free text (purpose, revocation evidence) is not
copied into the ledger.
"""

from __future__ import annotations

from typing import Any, Dict, List

from modules.insight_ledger.ledger_core import InsightLedger
from modules.insight_ledger.schemas import AuditQuery, InsightRecord, InsightType

from .policy_store import AuditSink

LEDGER_SOURCE = "continuity_policy_store"
LEDGER_PAGE = 10_000


def ledger_sink(ledger: InsightLedger) -> AuditSink:
    """Return an audit sink that appends each policy event to the ledger."""

    def write(event: Dict[str, Any]) -> None:
        subject = event.get("record_id") or event.get("decision_id")
        ledger.record_insight(
            InsightRecord(
                insight_type=InsightType.AUDIT,
                content=f"{event['event']} {subject}",
                context=dict(event),
                source=LEDGER_SOURCE,
                tags=["continuity_policy", event["event"]],
            )
        )

    return write


def policy_events(ledger: InsightLedger) -> List[Dict[str, Any]]:
    """Return every policy event in the ledger, oldest first.

    ``query_history`` counts ``offset`` in ledger lines but ``limit`` in matches, so pages are read unfiltered
    (one entry per line) and filtered here; a source-filtered page could skip or repeat entries.
    """
    events: List[Dict[str, Any]] = []
    offset = 0
    while True:
        page = ledger.query_history(AuditQuery(limit=LEDGER_PAGE, offset=offset))
        events.extend(dict(entry.context or {}) for entry in page if entry.source == LEDGER_SOURCE)
        if len(page) < LEDGER_PAGE:
            return events
        offset += LEDGER_PAGE
