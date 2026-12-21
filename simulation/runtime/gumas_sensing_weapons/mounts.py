"""Multiple weapon mounts for Phase 6 (amendment 2026-12-21, fidelity packet P4).

A ship whose ``physical`` block carries ``weapon_mounts`` fires one attempt per mount
instead of one blended salvo. The ship's salvo, ammunition, energy and heat
are unchanged: each mount fires its share of the salvo and is charged its share
of the cost, so the expected effect is the same and only the spread changes.
With fire mode ``split`` the mounts work down the ship's ranked eligible
targets; with ``massed`` every mount engages the best one.

A ``guided`` mount firing at a target that states point defence and carries a
scenario-stated missile interception rate draws once for interception before
the hit draw. Other weapon kinds are never intercepted: canon scopes point
defence to missiles and fighter craft.

A ship without ``weapon_mounts`` fires exactly as before (one attempt, ordinal
0, no mount fields), so scenarios that do not name mounts keep their schema.
"""
from __future__ import annotations

import hashlib
from typing import Any, Mapping, Sequence

from .constants import (
    POINT_DEFENSE_FIELD,
    POINT_DEFENSE_MISSILE_INTERCEPT_FIELD,
    WEAPON_KINDS,
    WEAPON_MOUNT_FIRE_MODES,
    WEAPON_MOUNTS_FIELD,
    WEAPON_MOUNTS_MAX,
)

GUIDED = "guided"
_SINGLE = ({"ordinal": 0, "mount_id": None, "weapon_kind": None, "firepower_share_permille": 1000},)


class MountError(RuntimeError):
    """Raised when a ship's weapon mounts break the Phase-6 contract."""


def _check_mount(ship_id: str, index: int, mount: Mapping[str, Any]) -> int:
    """Validate one mount and return its firepower share."""
    share = mount.get("firepower_share_permille")
    if isinstance(share, bool) or not isinstance(share, int) or not 0 < share <= 1000:
        raise MountError(f"{ship_id} mount {index}: firepower_share_permille must be an int in 1..1000")
    if mount.get("weapon_kind") not in WEAPON_KINDS:
        raise MountError(f"{ship_id} mount {index}: unknown weapon_kind {mount.get('weapon_kind')!r}")
    if int(mount.get("ordinal", -1)) != index + 1:
        raise MountError(f"{ship_id} mount {index}: ordinals must run 1..N in order")
    return share


def ship_mounts(vessel: Mapping[str, Any]) -> tuple[str, tuple[Mapping[str, Any], ...]]:
    """Return (fire mode, mounts) for a shooter; one implicit mount when it has none."""
    spec = (vessel.get("physical") or {}).get(WEAPON_MOUNTS_FIELD)
    if not spec:
        return "massed", _SINGLE
    ship_id = str(vessel["ship_id"])
    mounts = tuple(spec.get("mounts") or ())
    if not 1 <= len(mounts) <= WEAPON_MOUNTS_MAX:
        raise MountError(f"{ship_id}: mount count outside 1..{WEAPON_MOUNTS_MAX}")
    if spec.get("fire_mode") not in WEAPON_MOUNT_FIRE_MODES:
        raise MountError(f"{ship_id}: unknown fire_mode {spec.get('fire_mode')!r}")
    if sum(_check_mount(ship_id, index, mount) for index, mount in enumerate(mounts)) != 1000:
        raise MountError(f"{ship_id}: mount shares must sum to 1000")
    return str(spec["fire_mode"]), mounts


def mount_targets(fire_mode: str, ranked: Sequence[Any], count: int) -> list[Any]:
    """Assign each mount a target from the ranked eligible list."""
    if fire_mode == "split":
        return [ranked[index % len(ranked)] for index in range(count)]
    return [ranked[0]] * count


def split_cost(total: int, mounts: Sequence[Mapping[str, Any]]) -> list[int]:
    """Split a ship-level cost over mounts by share, largest remainder first, summing exactly."""
    raw = [(total * int(m["firepower_share_permille"]), index) for index, m in enumerate(mounts)]
    parts = [value // 1000 for value, _ in raw]
    leftover = total - sum(parts)
    order = sorted(raw, key=lambda item: (-(item[0] % 1000), item[1]))
    for _, index in order[:leftover]:
        parts[index] += 1
    return parts


def mount_fields(mount: Mapping[str, Any]) -> dict[str, Any]:
    """Attempt fields for a real mount; empty for the implicit single mount."""
    if mount["mount_id"] is None:
        return {}
    return {
        "mount_id": mount["mount_id"],
        "weapon_kind": mount["weapon_kind"],
        "firepower_share_permille": int(mount["firepower_share_permille"]),
    }


def intercept_rate_q1000(mount: Mapping[str, Any], target: Mapping[str, Any]) -> int:
    """Interception chance for a guided mount against a point-defended target with a stated rate; else 0."""
    if mount.get("weapon_kind") != GUIDED:
        return 0
    physical = target.get("physical") or {}
    rate = physical.get(POINT_DEFENSE_MISSILE_INTERCEPT_FIELD)
    presence = physical.get(POINT_DEFENSE_FIELD)
    if rate is None or presence is None:
        return 0
    return int(rate) * int(presence) // 1000


def intercept_draw(
    seed_u64: int, macrostep: int, shooter_id: str, target_id: str, ordinal: int, source: str
) -> tuple[int, str]:
    """Deterministic interception draw, labelled apart from the hit draw."""
    material = (
        "AURORA::GUMAS::PHASE6::INTERCEPT::"
        f"{int(seed_u64):016x}::{int(macrostep)}::{shooter_id}::{target_id}::{int(ordinal)}::{source}"
    )
    digest = hashlib.sha256(material.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big", signed=False) * 1000 // (2**64), material
