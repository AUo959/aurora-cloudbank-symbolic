"""Read-only view of what Aurora currently observes.

GET /api/aurora/awareness returns the awareness loop's state and its latest
saved observations. It cannot start, stop or direct the loop.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query

from src.aurora_orchestrator.autonomous_orchestrator import (
    AuroraOrchestrator,
    OrchestrationConfig,
    OrchestrationMode,
)
from src.aurora_orchestrator.conversation import Conversation, open_conversation
from src.aurora_orchestrator.repo_shelf import RepoShelf, open_shelf
from src.security.oauth2 import get_current_active_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/aurora", tags=["Aurora Awareness"])

_loop: Optional[AuroraOrchestrator] = None
_conversation: Optional[Conversation] = None
_shelf: Optional[RepoShelf] = None


def awareness_enabled() -> bool:
    """Return whether the operator turned the awareness loop on."""
    return os.environ.get("AURORA_AWARENESS_ENABLED", "false").strip().lower() == "true"


def _interval_seconds() -> int:
    """Return the observation interval, never shorter than ten seconds."""
    return max(10, int(os.environ.get("AURORA_AWARENESS_INTERVAL_SECONDS", "60")))


async def start_awareness(workers: int = 1) -> Optional[AuroraOrchestrator]:
    """Start the observe-only loop when enabled; one process keeps one memory."""
    global _loop, _shelf
    if not awareness_enabled():
        return None
    if workers > 1:
        logger.warning("Aurora's awareness loop needs a single worker; not started")
        return None
    config = OrchestrationConfig(
        initial_mode=OrchestrationMode.PASSIVE,
        observation_interval_seconds=_interval_seconds(),
    )
    loop = AuroraOrchestrator(config=config)
    await loop.start_orchestration()
    _loop = loop
    _shelf = open_shelf()
    if _shelf is not None:
        _shelf.start()  # the loop reads new GUMAS runs from these copies, with or without conversation
    _start_conversation(loop, _shelf)
    return loop


def _start_conversation(loop: AuroraOrchestrator, shelf: Optional[RepoShelf]) -> None:
    """Start Aurora's private conversation when enabled; a failure leaves observing intact."""
    global _conversation
    try:
        _conversation = open_conversation(loop.journal, shelf)
    except Exception:  # observing must survive a bad conversation setting
        logger.exception("Aurora's conversation did not start")
        return
    if _conversation is not None:
        _conversation.start()
        logger.info("Aurora's conversation started (replies and notices in one private repository only)")


async def stop_awareness() -> None:
    """Stop the loop; its saved memory stays on disk."""
    global _loop, _conversation, _shelf
    conversation, _conversation = _conversation, None
    if conversation is not None:
        await conversation.stop()
    shelf, _shelf = _shelf, None
    if shelf is not None:
        await shelf.stop()
    loop, _loop = _loop, None
    if loop is not None and loop.running:
        await loop.stop_orchestration()


@router.get("/awareness", dependencies=[Depends(get_current_active_user)])
async def get_awareness(limit: int = Query(default=1, ge=1, le=50)) -> Dict[str, Any]:
    """Return the loop's state and its latest observations."""
    loop = _loop
    if loop is None or loop.journal is None:
        return {"running": False, "enabled": awareness_enabled(), "memory": None, "observations": []}
    return {
        "running": loop.running,
        "enabled": True,
        "mode": loop.mode.value,
        "memory": loop.journal.summary(),
        "observations": loop.journal.recent(limit),
    }
