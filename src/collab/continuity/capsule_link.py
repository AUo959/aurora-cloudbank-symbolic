"""Capsule integration for continuity identity and assets (issue #1368, phase 3).

Capsules carry references and counts only. They never copy asset history,
which stays in the Insight Ledger behind ContinuityAssetRegistry.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.collab.capsule_schema import CapsuleVersion, MultiRepoCapsule

from .assets import OPEN_DISPOSITIONS, AssetNotFoundError, AssetWarning, ContinuityAssetRegistry
from .identity import ContinuityIdentityRegistry, NotFoundError


def continuity_block(
    identity: ContinuityIdentityRegistry,
    assets: ContinuityAssetRegistry,
    namespace: str,
    object_id: str,
) -> Dict[str, Any]:
    """Build the capsule continuity block for one continuity object."""
    obj = identity.get_object(namespace, object_id)
    history = identity.alias_history(namespace, obj.object_id)
    active = [a for a in history if a.active]
    open_assets = assets.list_assets(namespace, object_id=obj.object_id, dispositions=OPEN_DISPOSITIONS)
    return {
        "namespace": namespace,
        "object_id": obj.object_id,
        "alias_ref": active[0].alias_id if active else None,
        "unresolved_asset_refs": sorted(a.asset_id for a in open_assets),
        "unresolved_asset_counts": assets.open_counts(namespace, obj.object_id),
    }


def attach_continuity(capsule: MultiRepoCapsule, block: Dict[str, Any]) -> MultiRepoCapsule:
    """Attach a continuity block, moving the capsule to schema version 2.1."""
    capsule.continuity = dict(block)
    capsule.capsule_version = CapsuleVersion.V2_1.value
    return capsule


def adopt_capsule(identity: ContinuityIdentityRegistry, namespace: str, capsule: MultiRepoCapsule) -> str:
    """Return the continuity object ID for a capsule, adopting its legacy capsule_id if needed."""
    current = (capsule.continuity or {}).get("object_id")
    if current:
        return identity.get_object(namespace, current).object_id
    return identity.adopt_capsule(namespace, capsule.capsule_id, capsule.title or capsule.capsule_id).object_id


def check_capsule_refs(
    assets: ContinuityAssetRegistry, namespace: str, capsule: MultiRepoCapsule
) -> List[AssetWarning]:
    """Warn about capsule asset references that are missing or not visible in the namespace."""
    refs = (capsule.continuity or {}).get("unresolved_asset_refs") or []
    found: List[AssetWarning] = []
    for ref in refs:
        if _visible(assets, namespace, ref) is None:
            found.append(AssetWarning(str(ref), "capsule_ref_missing", "capsule references an inaccessible asset"))
    return found


def _visible(assets: ContinuityAssetRegistry, namespace: str, asset_id: str) -> Optional[str]:
    """Return asset_id if the asset is visible in the namespace, else None."""
    try:
        return assets.get(namespace, asset_id).asset_id
    except (AssetNotFoundError, NotFoundError):
        return None
