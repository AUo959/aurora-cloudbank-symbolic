"""Personal Access Terminal profiles for mesh routing compatibility."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .manifests import normalize_lookup
from .models import AgentManifest


class PersonnelAttentionTagError(ValueError):
    """Raised when EVA/HUD tag syntax is used as a terminal route."""


def is_personnel_attention_tag(value: str) -> bool:
    """Return true for EVA/HUD Personnel Attention Tag syntax."""

    candidate = value.strip()
    if not candidate.startswith("{{@") or not candidate.endswith("}}"):
        return False

    label, separator, message = candidate[3:-2].partition(":::")
    return bool(
        separator
        and label
        and message
        and "{" not in label
        and "}" not in label
        and "\n" not in message
    )


@dataclass
class MeshTerminalRoute:
    """Runtime mesh target attached to a terminal profile."""

    owner_agent_id: Optional[str] = None
    channel_id: str = ""
    route_kind: str = "mesh_agent"
    routable: bool = True

    @classmethod
    def from_dict(cls, payload: Optional[Dict[str, Any]]) -> "MeshTerminalRoute":
        payload = payload or {}
        return cls(
            owner_agent_id=payload.get("owner_agent_id"),
            channel_id=str(payload.get("channel_id") or ""),
            route_kind=str(payload.get("route_kind") or "mesh_agent"),
            routable=bool(payload.get("routable", True)),
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PatOverlay:
    """Recovered Personal Access Terminal routing overlay metadata."""

    pat_role: str
    status: str
    visibility: str
    anchor_node: str
    thread: Optional[str] = None
    source_pointers: List[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "PatOverlay":
        return cls(
            pat_role=str(payload.get("pat_role", "")),
            status=str(payload.get("status", "")),
            visibility=str(payload.get("visibility", "")),
            anchor_node=str(payload.get("anchor_node", "")),
            thread=payload.get("thread"),
            source_pointers=list(payload.get("source_pointers", [])),
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# Owner classes renamed after canon settled relay residency at L1 (CanonRec canon/L1/station/RELAY_AGENTS.md).
# Profiles written with the old value still load; they are read as the current class.
DEPRECATED_OWNER_CLASS_ALIASES: Dict[str, str] = {"l2_relay": "l1_relay"}


def normalize_owner_class(owner_class: str) -> str:
    """Return the current owner class for a possibly deprecated value."""

    return DEPRECATED_OWNER_CLASS_ALIASES.get(owner_class, owner_class)


@dataclass
class PersonalTerminalProfile:
    """Terminal profile between CanonRec identity and CloudBank mesh routing."""

    terminal_id: str
    owner_display_name: str
    owner_class: str
    terminal_namespace: str
    owner_agent_id: Optional[str] = None
    canon_entity_id: Optional[str] = None
    canon_preferred_name: str = ""
    canon_layer: str = ""
    canon_type: str = ""
    canon_authority: str = ""
    canon_source: str = ""
    l1_station_layer: str = "L1"
    terminal_type: str = "crew"
    station_context: Dict[str, Any] = field(default_factory=dict)
    mesh_route: MeshTerminalRoute = field(default_factory=MeshTerminalRoute)
    aliases: List[str] = field(default_factory=list)
    source_pointers: List[str] = field(default_factory=list)
    pat_overlay: Optional[PatOverlay] = None

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "PersonalTerminalProfile":
        pat_payload = payload.get("pat_overlay")
        return cls(
            terminal_id=str(payload["terminal_id"]),
            owner_agent_id=payload.get("owner_agent_id"),
            owner_display_name=str(payload.get("owner_display_name", "")),
            owner_class=normalize_owner_class(str(payload.get("owner_class", ""))),
            canon_entity_id=payload.get("canon_entity_id"),
            canon_preferred_name=str(payload.get("canon_preferred_name", "")),
            canon_layer=str(payload.get("canon_layer", "")),
            canon_type=str(payload.get("canon_type", "")),
            canon_authority=str(payload.get("canon_authority", "")),
            canon_source=str(payload.get("canon_source", "")),
            l1_station_layer=str(payload.get("l1_station_layer", "L1")),
            terminal_namespace=str(payload.get("terminal_namespace", "")),
            terminal_type=str(payload.get("terminal_type", "crew")),
            station_context=dict(payload.get("station_context", {})),
            mesh_route=MeshTerminalRoute.from_dict(payload.get("mesh_route")),
            aliases=list(payload.get("aliases", [])),
            source_pointers=list(payload.get("source_pointers", [])),
            pat_overlay=PatOverlay.from_dict(pat_payload) if pat_payload else None,
        )

    @property
    def routable(self) -> bool:
        return bool(self.mesh_route.routable and self.mesh_route.owner_agent_id)

    def lookup_values(self) -> List[str]:
        values = [
            self.terminal_id,
            self.terminal_namespace,
            self.owner_display_name,
            self.canon_preferred_name,
            *self.aliases,
        ]
        if self.owner_agent_id:
            values.append(self.owner_agent_id)
        if self.mesh_route.channel_id:
            values.append(self.mesh_route.channel_id)
        if self.pat_overlay and self.pat_overlay.anchor_node:
            values.append(self.pat_overlay.anchor_node)
        return [value for value in values if value]

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["mesh_route"] = self.mesh_route.to_dict()
        payload["pat_overlay"] = self.pat_overlay.to_dict() if self.pat_overlay else None
        payload["routable"] = self.routable
        return payload


@dataclass
class TerminalGroup:
    """Resolved group of terminal profiles sharing one compatibility alias."""

    lookup_key: str
    members: List[PersonalTerminalProfile]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "terminal_id": self.lookup_key,
            "terminal_namespace": self.lookup_key,
            "terminal_group": True,
            "owner_class": "terminal_group",
            "terminal_type": "group",
            "members": [member.to_dict() for member in self.members],
            "member_terminal_ids": [member.terminal_id for member in self.members],
            "mesh_routes": [member.mesh_route.to_dict() for member in self.members if member.routable],
        }


class TerminalDirectory:
    """Lookup index for terminal profiles and compatibility aliases."""

    def __init__(self, profiles: Iterable[PersonalTerminalProfile]) -> None:
        self.profiles: Dict[str, PersonalTerminalProfile] = {profile.terminal_id: profile for profile in profiles}
        self.alias_index: Dict[str, List[str]] = {}
        for profile in self.profiles.values():
            for value in profile.lookup_values():
                key = normalize_lookup(value)
                if not key:
                    continue
                self.alias_index.setdefault(key, [])
                if profile.terminal_id not in self.alias_index[key]:
                    self.alias_index[key].append(profile.terminal_id)

    def list_profiles(self) -> List[PersonalTerminalProfile]:
        return sorted(self.profiles.values(), key=lambda profile: (profile.owner_class, profile.owner_display_name))

    def resolve(self, value: str) -> List[PersonalTerminalProfile]:
        if is_personnel_attention_tag(value):
            raise PersonnelAttentionTagError(
                "Personnel Attention Tags are not Personal Access Terminal routes"
            )
        key = normalize_lookup(value)
        terminal_ids = self.alias_index.get(key, [])
        return [self.profiles[terminal_id] for terminal_id in terminal_ids]

    @staticmethod
    def _canonical_group_key(
        normalized_key: str, matches: Iterable[PersonalTerminalProfile]
    ) -> str:
        """Choose one deterministic presentation for a shared normalized alias."""

        candidates = {
            candidate
            for profile in matches
            for candidate in profile.lookup_values()
            if normalize_lookup(candidate) == normalized_key
        }
        if not candidates:
            return normalized_key
        return min(candidates, key=lambda candidate: (candidate.casefold(), candidate))

    def resolve_presented(self, value: str) -> Dict[str, Any]:
        normalized_key = normalize_lookup(value)
        matches = self.resolve(value)
        if not matches:
            raise ValueError(f"Unknown terminal '{value}'")
        if len(matches) == 1:
            return matches[0].to_dict()
        return TerminalGroup(
            lookup_key=self._canonical_group_key(normalized_key, matches),
            members=matches,
        ).to_dict()


def _apply_manifest_to_profile(profile: PersonalTerminalProfile, manifest: AgentManifest) -> None:
    """Fill in a profile's blank fields from its owning agent manifest, in place."""

    if not profile.owner_display_name:
        profile.owner_display_name = manifest.display_name
    if not profile.mesh_route.owner_agent_id:
        profile.mesh_route.owner_agent_id = manifest.id
    if not profile.mesh_route.channel_id:
        profile.mesh_route.channel_id = manifest.default_channel
    profile.aliases.extend(alias for alias in manifest.aliases if alias not in profile.aliases)


def _reconcile_profile_with_manifest(profile: PersonalTerminalProfile, manifests: Dict[str, AgentManifest]) -> None:
    """Fill in profile fields from its owning agent manifest, or mark it non-routable if orphaned."""

    if profile.owner_agent_id and profile.owner_agent_id in manifests:
        _apply_manifest_to_profile(profile, manifests[profile.owner_agent_id])
    elif profile.mesh_route.routable:
        profile.mesh_route.routable = False


def _apply_pat_overlay(registry_dir: Path, by_agent_id: Dict[str, PersonalTerminalProfile]) -> None:
    """Attach PAT overlay metadata (if present) to the matching profiles, in place."""

    overlay_path = registry_dir / "pat_live_subset.v1.json"
    if not overlay_path.exists():
        return

    overlay_payload = json.loads(overlay_path.read_text(encoding="utf-8"))
    for item in overlay_payload.get("overlays", []):
        owner_agent_id = item.get("owner_agent_id")
        profile = by_agent_id.get(owner_agent_id)
        if profile:
            profile.pat_overlay = PatOverlay.from_dict(item)


def load_terminal_directory(registry_dir: Path, manifests: Dict[str, AgentManifest]) -> TerminalDirectory:
    """Load L1 terminal profiles and apply optional PAT overlay metadata."""

    registry_path = registry_dir / "l1_terminal_registry.v1.json"
    if not registry_path.exists():
        return TerminalDirectory([])

    payload = json.loads(registry_path.read_text(encoding="utf-8"))
    profiles = [PersonalTerminalProfile.from_dict(item) for item in payload.get("profiles", [])]
    by_agent_id = {profile.owner_agent_id: profile for profile in profiles if profile.owner_agent_id}

    for profile in profiles:
        _reconcile_profile_with_manifest(profile, manifests)

    _apply_pat_overlay(registry_dir, by_agent_id)

    return TerminalDirectory(profiles)
