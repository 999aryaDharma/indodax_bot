"""Lenovo -> ASUS model packages (ADR-015).

Training happens on Lenovo; the Research host only receives, verifies and runs. A package is one
verified transfer bundle (`operations.backup` / `operations.staging`): the registered model
manifests and loader bytes, the feature-definition bytes the models were trained against, the cost
schedule digest, and the building environment. Installing it

* writes only into a Research root (a marker file pins the namespace; Production roots are refused),
* verifies every file hash before anything is changed,
* refuses models whose feature definitions differ from the receiving host's,
* proves parity on the receiving host by loading each bundle through its allowlisted loader
  (which replays the reference vectors shipped inside it) *before* registering it,
* registers a model whose runtime library is missing as REGISTERED_NOT_RUNNABLE with the reason,
* leaves a deployment evidence record.

Registered model versions are immutable, so a rollback is choosing the previous compatible version
in a pipeline, never overwriting one.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
import tempfile
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from indodax_lab.contracts.identity import ArtifactRef, canonical_bytes
from indodax_lab.contracts.workbench import ModelManifest
from indodax_lab.models.registry import (
    ARCHITECTURE_LOADERS,
    ModelRegistry,
    resolve_loader,
    unmet_runtime_requirements,
)
from indodax_lab.operations.backup import create_backup_bundle
from indodax_lab.operations.staging import stage_and_publish_transfer, verify_bundle

PACKAGE_FORMAT = "model_package_v1"
FEATURE_REGISTRIES = {"tabular_bar_v1": Path("configs/features/tabular_bar_v1.yaml")}
COST_SCHEDULE = Path("configs/costs/indodax_idr_v1.yaml")
NAMESPACE_MARKER = ".namespace"
RESEARCH_NAMESPACE = "research"


class ModelPackageError(RuntimeError):
    """Packaging or installation was refused; the message starts with the reason code."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code


class InstalledModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", protected_namespaces=())

    model_id: str
    version: str
    manifest_sha256: str
    loader_id: str
    status: str  # RUNNABLE | REGISTERED_NOT_RUNNABLE
    # PASS: reference vectors replayed here; HASH_ONLY: the format carries none (integrity checked);
    # NOT_RUN: the model is not runnable on this host
    parity: str
    reason: str | None = None
    latency_ms: float | None = None


class InstallReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    manifest_hash: str
    bundle_id: str
    host: str
    git_sha: str
    cost_schedule_matches: bool
    models: tuple[InstalledModel, ...]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# -- building (training host) -------------------------------------------------------------


def build_model_package(
    registry: ModelRegistry,
    refs: Sequence[ArtifactRef],
    out_dir: Path | str,
    *,
    repo_root: Path | str,
    git_sha: str,
    source_host: str = "lenovo",
) -> Path:
    """Verify each model on this host, then assemble the transfer bundle at ``out_dir``."""
    repo = Path(repo_root)
    models: list[dict[str, Any]] = []
    objects: dict[str, bytes] = {}
    feature_sets: set[str] = set()
    for ref in refs:
        try:
            predictor = registry.load_verified(ref)  # integrity, loader and parity on this host
        except Exception as exc:
            raise ModelPackageError(
                "PACKAGE_MODEL_REFUSED", f"{ref.id}:{ref.version} does not verify here: {exc}"
            ) from exc
        manifest = predictor.manifest
        feature_sets.add(manifest.runtime_requirements.get("feature_set", "tabular_bar_v1"))
        artifacts = []
        for artifact in manifest.artifact_refs:
            data = registry.read_object(artifact)
            objects[artifact.sha256] = data
            artifacts.append({"ref": artifact.model_dump(mode="json"), "file": artifact.sha256})
        models.append(
            {
                "manifest": json.loads(canonical_bytes(manifest)),
                "manifest_sha256": predictor.model_ref.sha256,
                "artifacts": artifacts,
            }
        )

    features: dict[str, dict[str, str]] = {}
    for feature_set in sorted(feature_sets):
        relative = FEATURE_REGISTRIES.get(feature_set)
        if relative is None:
            # The legacy set is code (`runtime/feature_providers.py`, held equal to the legacy engine by
            # a test), not a file: it is not pinned by a registry digest, only by the repo revision.
            continue
        data = (repo / relative).read_bytes()
        objects[_sha(data)] = data
        features[feature_set] = {"file": _sha(data), "sha256": _sha(data)}
    cost_bytes = (repo / COST_SCHEDULE).read_bytes()

    package = {
        "format": PACKAGE_FORMAT,
        "created_at": datetime.now(UTC).isoformat(),
        "source_host": source_host,
        "git_sha": git_sha,
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "libraries": _library_versions(),
        },
        "models": models,
        "feature_registries": features,
        "cost_schedule": {"sha256": _sha(cost_bytes), "path": COST_SCHEDULE.as_posix()},
    }

    out = Path(out_dir)
    with tempfile.TemporaryDirectory(prefix="model_package_") as scratch:
        source = Path(scratch) / "source"
        (source / "objects").mkdir(parents=True)
        for sha, data in objects.items():
            (source / "objects" / sha).write_bytes(data)
        (source / "package.json").write_bytes(
            json.dumps(package, sort_keys=True, indent=1).encode("utf-8")
        )
        return create_backup_bundle(
            source, ["objects", "package.json"], out, source_host=source_host
        )


def _library_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    for name in ("numpy", "pandas", "scikit-learn", "xgboost", "onnxruntime", "torch"):
        try:
            from importlib.metadata import version

            versions[name] = version(name)
        except Exception:
            versions[name] = "absent"
    return versions


# -- installing (Research host) -----------------------------------------------------------


def _related(a: Path, b: Path) -> bool:
    return a == b or a in b.parents or b in a.parents


def _assert_research_root(state_root: Path, *, init_research_root: bool = False) -> Path:
    """Resolve the root and prove it is a Research root; returns the resolved path.

    The guard fails closed: a root is accepted only with an existing `research` marker, or when
    the operator explicitly initializes it (`init_research_root`). A Production root (named so,
    marked so, or equal to / containing / inside `PRODUCTION_STATE_ROOT`) is never accepted.
    """
    state_root = state_root.resolve()
    production = os.environ.get("PRODUCTION_STATE_ROOT")
    if production and _related(state_root, Path(production).resolve()):
        raise ModelPackageError(
            "NAMESPACE_NOT_RESEARCH",
            f"{state_root} is, contains or sits inside PRODUCTION_STATE_ROOT; refusing to write",
        )
    lowered = str(state_root).replace("\\", "/").lower()
    if "production" in lowered.split("/") or any(
        part.startswith("production") for part in lowered.split("/")
    ):
        raise ModelPackageError(
            "NAMESPACE_NOT_RESEARCH", f"{state_root} looks like a Production root; refusing to write"
        )
    marker = state_root / NAMESPACE_MARKER
    if marker.is_file() and marker.read_text(encoding="utf-8").strip() != RESEARCH_NAMESPACE:
        raise ModelPackageError(
            "NAMESPACE_NOT_RESEARCH",
            f"{state_root} is marked {marker.read_text(encoding='utf-8').strip()!r}, not research",
        )
    if not marker.is_file() and not init_research_root:
        raise ModelPackageError(
            "NAMESPACE_UNMARKED",
            f"{state_root} has no research marker; pass --init-research-root only for a root you "
            "know is a Research root",
        )
    return state_root


def install_model_package(
    bundle_dir: Path | str,
    state_root: Path | str,
    *,
    repo_root: Path | str,
    host: str,
    init_research_root: bool = False,
) -> InstallReport:
    repo = Path(repo_root)
    root = _assert_research_root(Path(state_root), init_research_root=init_research_root)
    # nothing has been created yet
    verify_bundle(bundle_dir)  # every file hash, before the destination is touched

    package = json.loads((Path(bundle_dir) / "package.json").read_text(encoding="utf-8"))
    if package.get("format") != PACKAGE_FORMAT:
        raise ModelPackageError("PACKAGE_FORMAT_UNSUPPORTED", f"{package.get('format')!r}")

    for feature_set, pinned in package.get("feature_registries", {}).items():
        relative = FEATURE_REGISTRIES.get(feature_set)
        local = repo / relative if relative else None
        if local is None or not local.is_file() or _sha(local.read_bytes()) != pinned["sha256"]:
            raise ModelPackageError(
                "FEATURE_REGISTRY_MISMATCH",
                f"the {feature_set} definition on this host differs from the one the models were "
                "trained against; their features would not be reproduced",
            )
    cost_file = repo / COST_SCHEDULE
    cost_matches = cost_file.is_file() and _sha(cost_file.read_bytes()) == package["cost_schedule"]["sha256"]

    root.mkdir(parents=True, exist_ok=True)
    (root / NAMESPACE_MARKER).write_text(RESEARCH_NAMESPACE + "\n", encoding="utf-8")
    staged = stage_and_publish_transfer(bundle_dir, root / "model_packages")
    objects = {
        path.name: path.read_bytes() for path in (staged.published_root / "objects").iterdir()
    }

    try:
        installed = _install_models(package, objects, root / "models")
    except Exception as exc:
        deployments = root / "deployments"
        deployments.mkdir(exist_ok=True)
        (deployments / f"failed-{staged.manifest_hash}.json").write_text(
            json.dumps(
                {
                    "status": "REFUSED",
                    "error": f"{type(exc).__name__}: {exc}",
                    "host": host,
                    "git_sha": package["git_sha"],
                    "failed_at": datetime.now(UTC).isoformat(),
                },
                sort_keys=True,
                indent=1,
            ),
            encoding="utf-8",
        )
        if isinstance(exc, ModelPackageError):
            raise
        raise ModelPackageError("PACKAGE_MODEL_REFUSED", f"{type(exc).__name__}: {exc}") from exc
    report = InstallReport(
        manifest_hash=staged.manifest_hash,
        bundle_id=staged.manifest.bundle_id,
        host=host,
        git_sha=package["git_sha"],
        cost_schedule_matches=bool(cost_matches),
        models=tuple(installed),
    )
    evidence = {
        **json.loads(report.model_dump_json()),
        "installed_at": datetime.now(UTC).isoformat(),
        "package_created_at": package["created_at"],
        "source_host": package["source_host"],
        "environment_on_source": package["environment"],
        "environment_here": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "libraries": _library_versions(),
        },
    }
    deployments = root / "deployments"
    deployments.mkdir(exist_ok=True)
    (deployments / f"{staged.manifest_hash}.json").write_text(
        json.dumps(evidence, sort_keys=True, indent=1), encoding="utf-8"
    )
    return report


def _install_models(
    package: Mapping[str, Any], objects: Mapping[str, bytes], models_root: Path
) -> list[InstalledModel]:
    """Check every model first, then register: a refusal leaves the registry as it was."""
    registry = ModelRegistry(models_root)
    existing = {
        (e.model_id, e.version): e.object_sha256 for e in registry.list_models() if e.registered
    }
    checked: list[tuple[ModelManifest, dict[str, Any], str, tuple[str, ...], str, float | None]] = []
    for entry in package["models"]:
        manifest = ModelManifest.model_validate(entry["manifest"])
        loader_id = ARCHITECTURE_LOADERS.get(manifest.architecture)
        if loader_id is None:
            raise ModelPackageError(
                "PACKAGE_MODEL_REFUSED",
                f"{manifest.model_id}: architecture {manifest.architecture!r} has no loader here",
            )
        if manifest.to_artifact_ref().sha256 != entry["manifest_sha256"]:
            raise ModelPackageError(
                "PACKAGE_MODEL_REFUSED", f"{manifest.model_id}: manifest identity changed in transit"
            )
        held = existing.get((manifest.model_id, manifest.version))
        if held is not None and held != entry["manifest_sha256"]:
            raise ModelPackageError(
                "PACKAGE_MODEL_REFUSED",
                f"{manifest.model_id}:{manifest.version} is already registered with different bytes",
            )
        for artifact in manifest.artifact_refs:
            data = objects.get(artifact.sha256)
            if data is None or hashlib.sha256(data).hexdigest() != artifact.sha256:
                raise ModelPackageError(
                    "PACKAGE_MODEL_REFUSED", f"{manifest.model_id}: object {artifact.sha256[:12]} missing or altered"
                )
        unmet = unmet_runtime_requirements(manifest.runtime_requirements, probe=None)
        latency: float | None = None
        parity = "NOT_RUN"
        if not unmet:
            try:
                # Parity first: the loader replays the reference vectors inside the bundle.
                bundle = resolve_loader(loader_id)(objects[manifest.artifact_refs[0].sha256])
            except Exception as exc:
                raise ModelPackageError(
                    "PACKAGE_MODEL_REFUSED",
                    f"{manifest.model_id}:{manifest.version} failed on this host: {exc}",
                ) from exc
            parity = "PASS" if getattr(bundle, "parity_checked", False) else "HASH_ONLY"
            latency = float(getattr(bundle, "latency_ms", 0.0)) or None
        checked.append((manifest, entry, loader_id, unmet, parity, latency))

    results: list[InstalledModel] = []
    for manifest, entry, loader_id, unmet, parity, latency in checked:
        for artifact in manifest.artifact_refs:
            registry.put_bytes(
                objects[artifact.sha256], kind=artifact.kind, artifact_id=artifact.id, version=artifact.version
            )
        ref = registry.register(manifest)
        results.append(
            InstalledModel(
                model_id=manifest.model_id,
                version=manifest.version,
                manifest_sha256=ref.sha256,
                loader_id=loader_id,
                status="REGISTERED_NOT_RUNNABLE" if unmet else "RUNNABLE",
                parity=parity,
                reason="; ".join(unmet) if unmet else None,
                latency_ms=latency,
            )
        )
    return results
