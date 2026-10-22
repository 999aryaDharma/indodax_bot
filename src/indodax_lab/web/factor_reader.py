"""Read-only view of the registered feature sets (the platform's factor definitions).

Every row comes from a versioned feature-registry YAML loaded through the same strict loader the
runtime uses, so what the Factors page shows is what a pipeline can actually consume. Families the
platform has no registry for (fundamental, on-chain) are reported as UNAVAILABLE, never invented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from indodax_lab.features.registry import load_feature_registry

UNREGISTERED_FAMILIES = (
    {
        "family": "fundamental",
        "reason": "no fundamental factor registry exists; point-in-time sources are not onboarded",
    },
    {
        "family": "on_chain",
        "reason": "no on-chain factor registry exists; point-in-time sources are not onboarded",
    },
)


def read_feature_sets(
    directory: Path, factor_registry: Path | None = None, factor_store: Path | None = None
) -> dict[str, Any]:
    """Technical feature sets plus, when given, the external (fundamental/on-chain) registry."""
    directory = Path(directory)
    if not directory.is_dir():
        return {"status": "UNAVAILABLE", "reason": "FEATURE_REGISTRY_DIRECTORY_MISSING"}
    sets: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    for path in sorted(directory.glob("*.yaml")):
        try:
            loaded = load_feature_registry(path)
        except Exception as exc:  # strict loader refuses anything unsafe; surface the reason
            rejected.append({"file": path.name, "reason": f"{type(exc).__name__}: {exc}"[:240]})
            continue
        registry = loaded.registry
        sets.append(
            {
                "feature_set_id": registry.feature_set_id,
                "version": registry.version,
                "decision_interval": registry.decision_interval,
                "source_id": loaded.source_id,
                "features": [
                    {
                        "name": feature.name,
                        "family": feature.family,
                        "formula": feature.formula,
                        "source_columns": list(feature.source_columns),
                        "params": dict(feature.params),
                        "lookback_bars": feature.lookback_bars,
                        "lag_bars": feature.lag_bars,
                        "availability": feature.availability.value,
                        "missing_policy": feature.missing_policy.value,
                    }
                    for feature in registry.features
                ],
            }
        )
    registered: list[str] = []
    if factor_registry is not None:
        from indodax_lab.features.external_factors import read_external_factor_sets

        external = read_external_factor_sets(
            factor_registry, factor_store or Path(factor_registry) / "_no_store"
        )
        sets.extend(external["feature_sets"])
        rejected.extend(external["rejected"])
        registered = external["registered_families"]
    return {
        "status": "AVAILABLE",
        "feature_sets": sets,
        "rejected": rejected,
        "unregistered_families": [
            item for item in UNREGISTERED_FAMILIES if item["family"] not in registered
        ],
    }
