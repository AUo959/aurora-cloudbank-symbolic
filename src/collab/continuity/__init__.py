"""Continuity identity, aliases and unresolved-asset disposition (issue #1368).

Typed capabilities over the existing capsule and Insight Ledger foundations,
not a parallel identity, ledger or canon system.
"""

from .assets import (
    AssetChange,
    AssetSpec,
    AssetEvent,
    AssetRecord,
    AssetRegistryError,
    AssetType,
    ConcurrencyError,
    ContinuityAssetRegistry,
    Disposition,
    Evidence,
    EvidenceGateError,
    EvidenceKind,
)
from .classification import CanonStatus, ClassificationError, StateClassification
from .identity import (
    AliasConflictError,
    AliasGeneration,
    ContinuityIdentityRegistry,
    ContinuityObject,
    NotFoundError,
    ObjectKind,
    RegistryError,
)
from .ids import IdentifierError, new_object_id, normalize_alias

__all__ = [
    "AliasConflictError",
    "AliasGeneration",
    "AssetChange",
    "AssetEvent",
    "AssetRecord",
    "AssetRegistryError",
    "AssetSpec",
    "AssetType",
    "CanonStatus",
    "ClassificationError",
    "ConcurrencyError",
    "ContinuityAssetRegistry",
    "ContinuityIdentityRegistry",
    "ContinuityObject",
    "Disposition",
    "Evidence",
    "EvidenceGateError",
    "EvidenceKind",
    "IdentifierError",
    "NotFoundError",
    "ObjectKind",
    "RegistryError",
    "StateClassification",
    "new_object_id",
    "normalize_alias",
]
