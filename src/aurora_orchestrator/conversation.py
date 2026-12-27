"""Aurora's conversation with the Pilot, beside the observe-only loop.

Every half minute Aurora checks a private repository, answers anything the
Pilot has said, and raises concerns the awareness loop has confirmed. They can
post in that one repository and nowhere else. Off unless
``AURORA_CONVERSATION_ENABLED=true``; answering also needs
``AURORA_CONVERSATION_MODEL``, so notices can run without any model spend.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx

from src.aurora_orchestrator import noticing
from src.aurora_orchestrator.awareness_journal import AwarenessJournal
from src.aurora_orchestrator.canon_library import CanonLibrary, describe, open_library, sources
from src.aurora_orchestrator.conversation_room import (
    TOKEN_SETTING,
    ConnectedToken,
    Room,
    StoredToken,
    Turn,
    parse_time,
    quiet,
)
from src.aurora_orchestrator.conversation_voice import AnyVoice, VoiceUnavailable, how_you_answer, open_voice
from src.aurora_orchestrator.gumas_run_reports import NEWS_DAYS, for_conversation
from src.aurora_orchestrator.repo_shelf import RepoShelf
from src.aurora_orchestrator.repo_watch import RepoWatch

logger = logging.getLogger(__name__)

POLL_SECONDS = 30
MAX_BACKOFF_SECONDS = 900
# A refused-for-rate (429) request waits at least this long, or as long as Retry-After asks, up to the cap:
# retrying every few minutes only spends more of an allowance that is already gone.
RATE_LIMITED_SECONDS = 3600
MAX_RATE_LIMITED_SECONDS = 6 * 3600
MAX_NOTICES_PER_DAY = 3
# A starting value, not a fixed limit: the Pilot chose 10 on 2026-12-14, to be raised if real usage shows there is room.
# Change it with AURORA_CONVERSATION_DAILY_ANSWERS; no code change is needed.
STARTING_DAILY_ANSWERS = 10
NOTICE_COOLDOWN = timedelta(hours=24)
RETRY_AFTER = timedelta(hours=1)
RECENT = timedelta(days=7)
NOTICE_MEMORY = timedelta(days=NEWS_DAYS + 2)  # outlasts the news, so a closed surprise can't come back
HISTORY_TURNS = 30
HISTORY_CHARS = 20000
OTHER_THREAD_COMMENTS = 12
ANSWER_MARK = "<!-- aurora-answer -->"
HOLDING_MARK = "<!-- aurora-holding -->"
NOTE_MARK = "<!-- aurora-note -->"  # said in passing, so never counts as an answer


def why_paused(exc: BaseException) -> str:
    """Describe a failure without private text: its type, and for HTTP errors the status, method and route."""
    if not isinstance(exc, httpx.HTTPStatusError):
        return type(exc).__name__
    request = exc.request
    route = re.sub(r"/\d+(?=/|$)", "/{n}", request.url.path)
    return f"HTTPStatusError {exc.response.status_code} from {request.method} {request.url.host}{route}"


def wait_after(exc: BaseException, failures: int) -> float:
    """Return how long to wait after a failure: longer each time, and long when rate-limited."""
    backoff = min(POLL_SECONDS * 2 ** min(failures, 10), MAX_BACKOFF_SECONDS)
    if not (isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429):
        return backoff
    asked = exc.response.headers.get("retry-after", "").strip()
    wait = float(asked) if asked.isdigit() else RATE_LIMITED_SECONDS
    return min(max(wait, backoff), MAX_RATE_LIMITED_SECONDS)


def conversation_enabled() -> bool:
    """Return whether the operator turned the conversation on."""
    return os.environ.get("AURORA_CONVERSATION_ENABLED", "false").strip().lower() == "true"


def as_messages(turns: List[Turn]) -> List[Dict[str, str]]:
    """Turn a thread into alternating model messages that start with the partner."""
    messages: List[Dict[str, str]] = []
    for turn in turns:
        role = "user" if turn.speaker == "partner" else "assistant"
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"] += f"\n\n{turn.text}"
        else:
            messages.append({"role": role, "content": turn.text})
    if messages and messages[0]["role"] == "assistant":
        messages.insert(0, {"role": "user", "content": "(You opened this thread yourself with the notice below.)"})
    return messages


def answers_since(comments: List[Dict[str, Any]], since: datetime) -> int:
    """Count the answers Aurora has given since a time."""
    return sum(ANSWER_MARK in (c.get("body") or "") and parse_time(c["created_at"]) > since for c in comments)


def trim(turns: List[Turn]) -> List[Turn]:
    """Keep the latest turns within the size limit, always keeping the last."""
    kept: List[Turn] = []
    size = 0
    for turn in reversed(turns[-HISTORY_TURNS:]):
        size += len(turn.text)
        if kept and size > HISTORY_CHARS:
            break
        kept.append(Turn(turn.speaker, turn.text[:HISTORY_CHARS], turn.at))
    return kept[::-1]


class Conversation:
    """Answers the partner and speaks up, one pass at a time."""

    def __init__(
        self, room: Room, journal: AwarenessJournal, library: CanonLibrary, voice: Optional[AnyVoice] = None,
        watch: Optional[RepoWatch] = None, daily_answers: int = STARTING_DAILY_ANSWERS,
        shelf: Optional[RepoShelf] = None,
    ) -> None:
        """Talk in *room* from *journal* and *library*; without *voice*, only notices are sent."""
        self.room, self.journal, self.library = room, journal, library
        self.voice, self.watch, self.daily_answers = voice, watch, daily_answers
        self.shelf = shelf
        self._answered_up_to: Dict[int, str] = {}
        self._tried_at: Dict[int, datetime] = {}  # last failed attempt per thread, so retries keep their spacing
        self._task: Optional[asyncio.Task] = None

    def turns(self, issue: Dict[str, Any], comments: List[Dict[str, Any]]) -> tuple[List[Turn], Optional[datetime]]:
        """Return the thread's turns, and when a holding note last followed the latest message."""
        found: List[Turn] = []
        holding = None
        opening = {**issue, "body": f"{issue['title']}\n\n{issue.get('body') or ''}"}
        for item in [opening, *comments]:
            speaker, body, at = self.room.speaker(item), item.get("body") or "", parse_time(item["created_at"])
            if HOLDING_MARK in body:
                holding = at
            elif speaker is not None and NOTE_MARK not in body:
                holding = None if speaker == "partner" else holding
                found.append(Turn(speaker, quiet(body), at))
        return found, holding

    def answer_pending(self, now: datetime) -> None:
        """Answer each thread whose last word is the partner's."""
        if self.voice is None:
            return
        changed = [
            issue for issue in self.room.threads(now - RECENT)
            if self._answered_up_to.get(issue["number"]) != issue["updated_at"]
        ]
        recent = self.room.recent_comments() if changed else []
        left = self.daily_answers - answers_since(recent, now - timedelta(days=1))
        for issue in changed:
            left -= self._attend(issue, recent, left, now)

    def _attend(self, issue: Dict[str, Any], recent: List[Dict[str, Any]], left: int, now: datetime) -> bool:
        """Answer one thread if it is waiting; return whether an answer was given."""
        turns, holding = self.turns(issue, self.room.comments(issue))
        if not turns or turns[-1].speaker != "partner":
            self._answered_up_to[issue["number"]] = issue["updated_at"]
            return False
        tried = [at for at in (holding, self._tried_at.get(issue["number"])) if at is not None]
        if tried and now - max(tried) < RETRY_AFTER:
            return False
        try:
            self._answer(issue["number"], turns, recent, left)
            self._tried_at.pop(issue["number"], None)
            return True
        except VoiceUnavailable as exc:
            self._tried_at[issue["number"]] = now
            logger.warning("Aurora could not answer a message: %s", exc)
            if holding is None:
                waiting = f"I can't answer yet: {exc}. I'll try again within a few hours."
                self.room.say(issue["number"], waiting, HOLDING_MARK)
            return False

    def _answer(self, number: int, turns: List[Turn], recent: List[Dict[str, Any]], left: int) -> None:
        """Answer one thread, naming the canon that was in front of Aurora."""
        if left <= 0:
            raise VoiceUnavailable(f"I have reached my cap of {self.daily_answers} answers a day, which you can raise")
        excerpts = self.library.look_up("\n".join(turn.text for turn in turns[-3:]))
        text = self.voice.answer(self._context(number, excerpts, recent), as_messages(trim(turns)))
        read = ", ".join(f"`{path}`" for path in ["canon/AURORA.md", *sources(excerpts)])
        footer = f"<sub>Canon I had in front of me: {read} at CanonRec {self.library.commit[:7]}</sub>"
        self.room.say(number, f"{quiet(text)}\n\n{footer}", ANSWER_MARK)
        logger.info("Aurora answered a message in their private room")

    def _elsewhere(self, number: int, recent: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Return what was said lately in other threads."""
        others = [
            comment for comment in recent
            if not comment["issue_url"].endswith(f"/{number}") and HOLDING_MARK not in (comment.get("body") or "")
        ]
        said = [(self.room.speaker(comment), comment) for comment in others]
        return [
            {"speaker": speaker, "at": comment["created_at"], "text": quiet(comment["body"])[:600]}
            for speaker, comment in said
            if speaker is not None
        ][:OTHER_THREAD_COMMENTS]

    def _context(self, number: int, excerpts: List[Any], recent: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Gather what Aurora has in front of them for one answer."""
        return {
            "aurora_record": self.library.aurora_record,
            "canon_commit": self.library.commit,
            "canon_excerpts": describe(excerpts),
            "current_reading": self.journal.last,
            "memory": {**self.journal.summary(), "recent_changes": noticing.changes(self.journal.recent(200))[-20:]},
            "newest_gumas_runs": {"layer": "L2", "records": for_conversation(self.journal.data["runs_noticed"])},
            "said_in_other_threads": self._elsewhere(number, recent),
            "how_you_answer": how_you_answer(self.voice),
            "repositories_you_can_read": self.shelf.contents() if self.shelf is not None else [],
        }

    def speak_up(self, now: datetime) -> None:
        """Raise confirmed concerns once, and close notices that have cleared."""
        observations = self.journal.recent(200)
        still_open, today, lately = self._notices(now)
        self._close_cleared(still_open, observations)
        new = noticing.not_yet_raised(
            noticing.steady(observations),
            [issue["body"] for issue in today + still_open],
            [issue["body"] for issue in lately],
        )
        if new and len(today) < MAX_NOTICES_PER_DAY:
            title, body = noticing.write_notice(new, observations)
            self.room.open_thread(title, f"@{self.room.partner} {body}", noticing.marks_for(new))
            logger.info("Aurora raised %d concern(s) in their private room", len(new))

    def _notices(self, now: datetime) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Return Aurora's notices that are still open, those raised in the past day, and all recent ones."""
        notices = [issue for issue in self.room.threads(now - NOTICE_MEMORY) if self.room.speaker(issue) == "aurora"]
        still_open = [issue for issue in notices if issue["state"] == "open"]
        today = [issue for issue in notices if now - parse_time(issue["created_at"]) < NOTICE_COOLDOWN]
        return still_open, today, notices

    def _close_cleared(self, notices: List[Dict[str, Any]], observations: List[Dict[str, Any]]) -> None:
        """Close each open notice whose concerns are all gone; one that tells a surprise is the Pilot's to close."""
        for issue in notices:
            concerns = noticing.concerns_in(issue["body"])
            if not any(map(noticing.is_surprise, concerns)) and noticing.all_clear(concerns, observations):
                self.room.say(issue["number"], "This has cleared, so I'm closing it.", NOTE_MARK)
                self.room.close_thread(issue["number"])

    def run_once(self) -> None:
        """Check the room is private, then listen and speak."""
        now = datetime.now(timezone.utc)
        self.room.check_private()
        if self.watch is not None:
            self.watch.refresh()
        if self.shelf is not None:
            self.shelf.refresh()  # waits for a refresh already under way, so answers start from full copies
        with self.shelf.lock if self.shelf is not None else nullcontext():
            self.answer_pending(now)
        self.speak_up(now)

    async def _run(self) -> None:
        """Keep the conversation going, waiting longer after each failure."""
        failures = 0
        while True:
            wait: float = POLL_SECONDS
            try:
                await asyncio.to_thread(self.run_once)
                failures = 0
            except Exception as exc:  # no message text: type, plus status and route for HTTP errors
                failures += 1
                wait = wait_after(exc, failures)
                logger.warning("Aurora's conversation paused for %d s: %s", wait, why_paused(exc))
            await asyncio.sleep(wait)

    def start(self) -> None:
        """Begin the conversation in the background."""
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        """End the conversation."""
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def _setting(name: str) -> str:
    """Read a required setting."""
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"{name} is not set")
    return value


def open_conversation(journal: AwarenessJournal, shelf: Optional[RepoShelf] = None) -> Optional[Conversation]:
    """Build the conversation from the environment, or None when it is off."""
    if not conversation_enabled():
        return None
    logging.getLogger("httpx").setLevel(logging.WARNING)  # otherwise every poll is logged
    repo = _setting("AURORA_CONVERSATION_REPO")
    stored = os.environ.get(TOKEN_SETTING, "").strip()
    token = StoredToken(stored) if stored else ConnectedToken(_setting("AURORA_CONVERSATION_CONNECTOR"), repo)
    logger.info("Aurora signs in to GitHub with %s", "a stored repository token" if stored else "Vercel Connect")
    library = open_library(_setting("AURORA_CANON_ROOT"))
    return Conversation(
        room=Room(repo, _setting("AURORA_CONVERSATION_PARTNER"), token, signs_as_user=bool(stored)),
        journal=journal,
        library=library,
        voice=open_voice(
            os.environ.get("AURORA_CONVERSATION_MODEL", "").strip(),
            os.environ.get("AURORA_CONVERSATION_BACKUP_MODEL", "").strip(),
            shelf.root if shelf is not None else None,
        ),
        shelf=shelf,
        watch=RepoWatch(library.commit),
        daily_answers=int(os.environ.get("AURORA_CONVERSATION_DAILY_ANSWERS", STARTING_DAILY_ANSWERS)),
    )
