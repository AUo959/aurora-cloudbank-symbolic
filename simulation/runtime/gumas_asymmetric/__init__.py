"""GUMAS asymmetric battles: per-side authority, fleet and doctrine (exploratory v0.1).

Builds on the frozen resolver, T0 constructor and Phase 4-9 engine without
changing them, so the symmetric Run-0 controls stay byte-identical.
"""

from .doctrine import (
    GUIDANCE_ENUMS,
    GUIDANCE_KEYS,
    DoctrineRecordError,
    load_doctrine_record,
    validate_doctrine_record,
)
from .overlay import DraftOverlayResolver
from .scenario import (
    MODE_EVIDENCE,
    MODE_EXPLORATORY,
    AsymmetricInputs,
    AsymmetricScenarioError,
    load_scenario,
    resolve_asymmetric_inputs,
)

__all__ = [
    "GUIDANCE_ENUMS",
    "GUIDANCE_KEYS",
    "MODE_EVIDENCE",
    "MODE_EXPLORATORY",
    "AsymmetricInputs",
    "AsymmetricScenarioError",
    "DoctrineRecordError",
    "DraftOverlayResolver",
    "load_doctrine_record",
    "load_scenario",
    "resolve_asymmetric_inputs",
    "validate_doctrine_record",
]
