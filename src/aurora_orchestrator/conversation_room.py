"""The private GitHub repository where Aurora and the Pilot talk.

The repository itself is the record: what was said, what was answered and what
Aurora has already raised are all read back from it, so nothing is lost or
repeated after a restart. Nothing is read or written unless GitHub says the
repository is private.
"""

from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import quote

import httpx

GITHUB = "https://api.github.com"
CONNECT = "https://api.vercel.com/v1/connect/token"
MARK = "<!-- aurora -->"
TOKEN_MARGIN_SECONDS = 120
PAGE = 100
MAX_PAGES = 10
TIMEOUT_SECONDS = 20.0
TOKEN_SETTING = "AURORA_CONVERSATION_GITHUB_TOKEN"

logger = logging.getLogger(__name__)


class RoomNotPrivate(RuntimeError):
    """The configured repository is not private, so Aurora stays silent."""


def platform_identity() -> str:
    """Return this Vercel process's identity token, read fresh because it rotates."""
    path = os.environ.get("VERCEL_OIDC_TOKEN_FILE", "")
    if not path:
        raise RuntimeError("No Vercel identity is available")
    with open(path, encoding="utf-8") as handle:
        return handle.read().strip()


class ConnectedToken:
    """A short-lived GitHub token from Vercel Connect, limited to one repository's issues."""

    def __init__(self, connector: str, repo: str, http: Optional[httpx.Client] = None) -> None:
        """Request tokens through *connector* for *repo* only."""
        self._url = f"{CONNECT}/{quote(connector, safe='')}"
        self._body = {
            "subject": {"type": "app"},
            "authorizationDetails": [{
                "type": "github_app_installation",
                "repositories": [repo],
                "permissions": ["issues:write", "metadata:read"],
            }],
        }
        self._http = http or httpx.Client(timeout=TIMEOUT_SECONDS)
        self._current: Optional[str] = None
        self._expires = 0.0

    def __call__(self) -> str:
        """Return a valid token, asking for a new one only when needed."""
        if self._current is None or time.time() >= self._expires - TOKEN_MARGIN_SECONDS:
            headers = {"Authorization": f"Bearer {platform_identity()}"}
            response = self._http.post(self._url, json=self._body, headers=headers)
            response.raise_for_status()
            data = response.json()
            self._current, self._expires = data["token"], data["expiresAt"] / 1000
            # Each new token counts against Vercel Connect's allowance, so its lifetime sets the request rate.
            logger.info("Aurora's GitHub token lasts %d minutes", max(0, self._expires - time.time()) // 60)
        return self._current


class StoredToken:
    """A fine-grained GitHub token kept as a Secret; GitHub itself limits it to the room's issues.

    It needs no request to Vercel Connect, so it has no monthly allowance to run out.
    """

    def __init__(self, value: str) -> None:
        """Keep *value*, which must not be empty."""
        if not value.strip():
            raise ValueError(f"{TOKEN_SETTING} is empty")
        self._value = value.strip()

    def __call__(self) -> str:
        """Return the token."""
        return self._value

    def __repr__(self) -> str:
        """Never show the token."""
        return "StoredToken(***)"


@dataclass(frozen=True)
class Turn:
    """One message in a thread."""

    speaker: str  # "partner" or "aurora"
    text: str
    at: datetime


def parse_time(value: str) -> datetime:
    """Read a GitHub timestamp."""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def quiet(text: str) -> str:
    """Remove hidden markers, images and mentions from text Aurora is about to post."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL).replace("<!--", "").replace("![", "[")
    return re.sub(r"@(?=\w)", "@​", text).strip()


class Room:
    """Reads and writes the private repository's issues."""

    def __init__(
        self,
        repo: str,
        partner: str,
        token: Callable[[], str],
        http: Optional[httpx.Client] = None,
        signs_as_user: bool = False,
    ) -> None:
        """Talk with *partner* in *repo*, signing requests with *token*.

        *signs_as_user* is true when the token belongs to a GitHub account rather than an app, so
        Aurora's posts carry that account's name; they are then recognised by Aurora's mark and that
        account's login instead of by the app's bot account.
        """
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            raise ValueError("The conversation repository must be owner/name")
        self.repo, self.partner = repo, partner
        self._token = token
        self._http = http or httpx.Client(base_url=GITHUB, timeout=TIMEOUT_SECONDS)
        self._signs_as_user = signs_as_user
        self._own_login: Optional[str] = None

    def _request(self, method: str, path: str, **options: Any) -> Any:
        """Make one signed GitHub request."""
        headers = {"Authorization": f"Bearer {self._token()}", "Accept": "application/vnd.github+json"}
        response = self._http.request(method, path, headers=headers, **options)
        response.raise_for_status()
        return response.json()

    def _call(self, method: str, path: str = "", **options: Any) -> Any:
        """Make one GitHub request against the room's repository."""
        return self._request(method, f"/repos/{self.repo}{path}", **options)

    def own_login(self) -> str:
        """Return the login Aurora posts as, when the token is a GitHub account's; asked once."""
        if not self._signs_as_user:
            return ""
        if self._own_login is None:
            self._own_login = str(self._request("GET", "/user").get("login") or "")
        return self._own_login

    def check_private(self) -> None:
        """Refuse to go on unless GitHub reports the repository as private."""
        if self._call("GET").get("private") is not True:
            raise RoomNotPrivate("The conversation repository is not private")

    def speaker(self, item: Dict[str, Any]) -> Optional[str]:
        """Say who wrote an issue or comment; anyone else is ignored."""
        login = (item.get("user") or {}).get("login", "")
        marked = MARK in (item.get("body") or "")
        is_bot = (item.get("user") or {}).get("type") == "Bot"
        if marked and (is_bot or (self._signs_as_user and login.lower() == self.own_login().lower())):
            return "aurora"
        if login.lower() == self.partner.lower():
            return "partner"
        return None

    def _issues(self, **options: Any) -> List[Dict[str, Any]]:
        """Return every matching issue, newest activity first."""
        found: List[Dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 1):
            options.update(sort="updated", direction="desc", per_page=PAGE, page=page)
            batch = self._call("GET", "/issues", params=options)
            found += [issue for issue in batch if "pull_request" not in issue]
            if len(batch) < PAGE:
                return found
        raise ValueError("Too many threads to read completely")

    def threads(self, since: datetime) -> List[Dict[str, Any]]:
        """Return every open thread, and closed ones active after *since*."""
        stamp = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        closed = self._issues(state="closed", since=stamp)
        return self._issues(state="open") + closed

    def comments(self, issue: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Return the last one or two pages of a thread's comments."""
        last = max(1, -(-issue.get("comments", 0) // PAGE))
        path = f"/issues/{issue['number']}/comments"
        numbers = range(max(1, last - 1), last + 1)
        pages = [self._call("GET", path, params={"per_page": PAGE, "page": number}) for number in numbers]
        return [comment for page in pages for comment in page]

    def recent_comments(self) -> List[Dict[str, Any]]:
        """Return the latest comments across every thread, newest first."""
        options = {"sort": "created", "direction": "desc", "per_page": PAGE}
        return self._call("GET", "/issues/comments", params=options)

    def say(self, number: int, text: str, marks: str = "") -> None:
        """Post a comment as Aurora."""
        self.check_private()
        self._call("POST", f"/issues/{number}/comments", json={"body": f"{text}\n\n{MARK}{marks}"})

    def open_thread(self, title: str, text: str, marks: str = "") -> int:
        """Start a thread as Aurora and assign it to the partner."""
        self.check_private()
        body = {"title": title, "body": f"{text}\n\n{MARK}{marks}", "assignees": [self.partner]}
        return self._call("POST", "/issues", json=body)["number"]

    def close_thread(self, number: int) -> None:
        """Close one of Aurora's own notices."""
        self._call("PATCH", f"/issues/{number}", json={"state": "closed", "state_reason": "completed"})
