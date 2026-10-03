"""Which data segments a calibrator may be fitted on (no heavy imports: a runtime host checks them too)."""

from __future__ import annotations

FORBIDDEN_SEGMENTS = frozenset(
    {"train", "training", "test", "sealed_test", "outer_test", "outer_val", "outer_validation"}
)
VALID_SEGMENTS = frozenset({"inner_heldout", "inner_val", "inner_validation", "validation", "heldout"})
