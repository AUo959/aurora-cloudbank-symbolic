"""Who has a terminal, what it is called, and which login may use it."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Dict, FrozenSet, List, Mapping, Optional, Set

from ..manifests import normalize_lookup
from ..models import AgentManifest
from ..terminals import PersonalTerminalProfile, TerminalDirectory
from .models import Availability, Terminal, UnknownTerminalError

BINDINGS_ENV = "AURORA_PAT_BINDINGS"
MESH_CHANNEL = "#mesh"
PRIVATE_GROUP_PREFIX = "#pat-private-"
AURORA_AGENT = "aurora"
_HONORIFICS = frozenset({"dr", "lt", "chief", "commander", "ensign", "cmdr"})
_WORD = re.compile(r"[\w'-]+")


def _station_terminal(profile: PersonalTerminalProfile, manifest: Optional[AgentManifest]) -> Terminal:
    overlay = profile.pat_overlay
    visibility = getattr(overlay, "visibility", "")
    known = {item.value for item in Availability}
    return Terminal(
        terminal_id=profile.terminal_id,
        display_name=profile.owner_display_name,
        agent_id=profile.mesh_route.owner_agent_id if profile.routable else None,
        role=getattr(overlay, "pat_role", ""),
        thread=getattr(overlay, "thread", None),
        channels=tuple(name for name in manifest.channels if name.startswith("#")) if manifest else (),
        default_availability=visibility if visibility in known else Availability.AVAILABLE.value,
    )


class PatDirectory:
    """Station terminals from the L1 registry, plus the Pilot's ground terminal."""

    def __init__(
        self,
        station: TerminalDirectory,
        manifests: Mapping[str, AgentManifest],
        pilot_path: Path,
        environ: Optional[Mapping[str, str]] = None,
    ) -> None:
        """Index every terminal and read the login bindings."""
        self._station = station
        self._terminals: Dict[str, Terminal] = {}
        for profile in station.list_profiles():
            manifest = manifests.get(profile.mesh_route.owner_agent_id or "")
            self._terminals[profile.terminal_id] = _station_terminal(profile, manifest)
        pilot = json.loads(pilot_path.read_text(encoding="utf-8"))
        self.pilot = Terminal(
            terminal_id=pilot["terminal_id"],
            display_name=pilot["owner_display_name"],
            segment=pilot["segment"],
            role=pilot["role_ref"],
            channels=tuple(pilot["channels"]),
        )
        self._terminals[self.pilot.terminal_id] = self.pilot
        names = [pilot["terminal_id"], pilot["terminal_namespace"], pilot["owner_display_name"], *pilot["aliases"]]
        self._pilot_keys: FrozenSet[str] = frozenset(normalize_lookup(name) for name in names)
        self._bindings = self._load_bindings(os.environ if environ is None else environ)
        self._mention_names = self._build_mention_names()

    def _load_bindings(self, environ: Mapping[str, str]) -> Dict[str, str]:
        raw = environ.get(BINDINGS_ENV, "")
        if not raw:
            return {}
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"{BINDINGS_ENV} must be a JSON object of username to terminal id") from exc
        if not isinstance(payload, dict):
            raise RuntimeError(f"{BINDINGS_ENV} must be a JSON object of username to terminal id")
        unknown = sorted(str(value) for value in payload.values() if str(value) not in self._terminals)
        if unknown:
            raise RuntimeError(f"{BINDINGS_ENV} names unknown terminals: {', '.join(unknown)}")
        return {str(user): str(terminal_id) for user, terminal_id in payload.items()}

    def get(self, terminal_id: str) -> Terminal:
        """Return a terminal by its exact id."""
        return self._terminals[terminal_id]

    def name_of(self, terminal_id: str) -> str:
        """Return a display name, falling back to the id for a retired terminal."""
        terminal = self._terminals.get(terminal_id)
        return terminal.display_name if terminal else terminal_id

    def reachable(self) -> List[Terminal]:
        """Return every terminal that can receive a message."""
        return [item for item in self._terminals.values() if item.agent_id or item.is_ground]

    def aurora(self) -> Terminal:
        """Return Aurora's terminal, the default recipient."""
        return next(item for item in self._terminals.values() if item.agent_id == AURORA_AGENT)

    def for_login(self, username: str, is_admin: bool) -> Optional[Terminal]:
        """Return the terminal a login may use. Only an administrator defaults to the Pilot's."""
        bound = self._bindings.get(username)
        if bound:
            return self._terminals[bound]
        return self.pilot if is_admin else None

    def resolve(self, name: str) -> List[Terminal]:
        """Return the reachable terminals a name refers to. An anchor node may name several."""
        if normalize_lookup(name) in self._pilot_keys:
            return [self.pilot]
        matches = [self._terminals[profile.terminal_id] for profile in self._station.resolve(name)]
        reachable = [item for item in matches if item.agent_id]
        if matches and not reachable:
            raise UnknownTerminalError(f"'{name}' has a terminal record but no route on the mesh.")
        if not reachable:
            raise UnknownTerminalError(f"No terminal answers to '{name}'.")
        return reachable

    def channels_for(self, terminal: Terminal) -> List[str]:
        """Return the group channels a terminal belongs to."""
        return [MESH_CHANNEL, *(channel for channel in terminal.channels if not channel.startswith(PRIVATE_GROUP_PREFIX))]

    def members(self, channel: str) -> List[Terminal]:
        """Return a group channel's members."""
        return [item for item in self.reachable() if channel in self.channels_for(item)]

    def _build_mention_names(self) -> Dict[str, Set[str]]:
        """Map each terminal to the names that single it out. A shared first name singles out nobody."""
        owners: Dict[str, Set[str]] = {}
        for terminal in self.reachable():
            words = [word.lower() for word in _WORD.findall(terminal.display_name)]
            for word in words:
                if len(word) > 1 and word not in _HONORIFICS:
                    owners.setdefault(word, set()).add(terminal.terminal_id)
        names: Dict[str, Set[str]] = {}
        for word, terminal_ids in owners.items():
            if len(terminal_ids) == 1:
                names.setdefault(next(iter(terminal_ids)), set()).add(word)
        return names

    def mentioned(self, text: str) -> Set[str]:
        """Return the terminals whose owner is named, with a capital letter, in the text."""
        words = {word.lower() for word in _WORD.findall(text) if word[0].isupper()}
        words |= {word[:-2] for word in words if word.endswith("'s")}
        found = {terminal_id for terminal_id, names in self._mention_names.items() if names & words}
        return found | self._named_in_full(text)

    def _named_in_full(self, text: str) -> Set[str]:
        full_names = [item for item in self.reachable() if " " in item.display_name]
        return {item.terminal_id for item in full_names if item.display_name in text}
