"""Production agents from an immutable, staged release bundle (CR-20261022).

Layout under ``<state_root>/release/``::

    agents.json                 ReleaseAgents: which candidate runs on which pair
    artifacts/<digest>.json     candidate / runtime plan / pipeline / strategy manifests
    artifacts/<sha256>.yaml     the strategy specification bytes the candidate was built with
    models/                     a model registry with the gate models the pipelines pin (if any)

Every artifact is named by the digest the candidate lineage already uses (``manifest_digest`` of
the manifest, sha256 of the YAML bytes) and is re-verified after parsing, so a bundle copied
between hosts is checked on the receiving side. Research writes a bundle (`write_release`);
Production only reads one and never imports a Research module or opens a Research store.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from indodax_lab.contracts.identity import ArtifactRef, manifest_digest
from indodax_lab.contracts.workbench import (
    PipelineManifest,
    StrategyManifest,
    VerifiedCandidate,
    VerifiedRuntimePlan,
)
from indodax_lab.control.approval import AgentKind
from indodax_lab.models.registry import ModelManifest, ModelRegistry
from indodax_lab.runtime.candidate import CandidateRuntime
from indodax_lab.strategies.registry import StrategyRegistry, component_id_for_strategy

RELEASE_DIR = "release"
AGENTS_FILE = "agents.json"
ARTIFACTS_DIR = "artifacts"
MODELS_DIR = "models"
_DIGEST = re.compile(r"[0-9a-f]{64}")
_PAIR = re.compile(r"[a-z0-9]+_idr")


class ReleaseError(ValueError):
    """The release bundle is missing, corrupt or does not verify."""


class ReleaseAgentSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_id: str
    pair: str
    agent_kind: AgentKind
    candidate: str
    plan: str
    pipeline: str
    strategies: tuple[str, ...]
    strategy_specs: tuple[str, ...]

    @field_validator("pair")
    @classmethod
    def _pair(cls, value: str) -> str:
        if not _PAIR.fullmatch(value):
            raise ValueError("RELEASE_PAIR_INVALID")
        return value

    @field_validator("candidate", "plan", "pipeline")
    @classmethod
    def _digest(cls, value: str) -> str:
        if not _DIGEST.fullmatch(value):
            raise ValueError("RELEASE_DIGEST_INVALID")
        return value


class CrossPairAgentSpec(BaseModel):
    """A cross-pair strategy (C04/C11/C12) ranking several IDR pairs on one shared pool."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_id: str
    strategy: Literal["c04", "c11", "c12"]
    pairs: tuple[str, ...]
    strategy_spec: str

    @field_validator("pairs")
    @classmethod
    def _pairs(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) < 2 or len(set(value)) != len(value) or any(
            not _PAIR.fullmatch(p) for p in value
        ):
            raise ValueError("CROSS_PAIR_NEEDS_TWO_DISTINCT_IDR_PAIRS")
        return tuple(sorted(value))

    @field_validator("strategy_spec")
    @classmethod
    def _digest(cls, value: str) -> str:
        if not _DIGEST.fullmatch(value):
            raise ValueError("RELEASE_DIGEST_INVALID")
        return value


class ReleaseAgents(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    release_id: str
    agents: tuple[ReleaseAgentSpec, ...] = ()
    cross_pair: tuple[CrossPairAgentSpec, ...] = ()

    @model_validator(mode="after")
    def _unique(self) -> ReleaseAgents:
        ids = [agent.agent_id for agent in (*self.agents, *self.cross_pair)]
        if not ids or len(set(ids)) != len(ids):
            raise ValueError("RELEASE_AGENT_IDS_INVALID")
        return self


@dataclass(frozen=True)
class ReleaseAgent:
    spec: ReleaseAgentSpec
    candidate: VerifiedCandidate
    runtime: CandidateRuntime

    @property
    def strategy_id(self) -> str:
        return self.candidate.candidate.candidate_id


@dataclass(frozen=True)
class CrossPairAgent:
    spec: CrossPairAgentSpec
    decide: Callable[[Any], list[Any]]

    @property
    def strategy_id(self) -> str:
        return self.spec.strategy.upper()


@dataclass(frozen=True)
class CrossPairEntry:
    agent_id: str
    strategy: str
    pairs: Sequence[str]
    strategy_spec_yaml: bytes


@dataclass(frozen=True)
class ReleaseEntry:
    """What Research hands over for one agent (objects, not stores)."""

    agent_id: str
    pair: str
    agent_kind: AgentKind
    candidate: VerifiedCandidate
    plan: VerifiedRuntimePlan
    pipeline: PipelineManifest
    strategies: Sequence[StrategyManifest]
    strategy_spec_yaml: Sequence[bytes]
    #: (manifest, its one loader artifact) per gate model the pipeline pins (TA+ML/DL agents).
    models: Sequence[tuple[ModelManifest, bytes]] = ()


def _write_once(path: Path, data: bytes) -> None:
    if path.exists():
        if path.read_bytes() != data:
            raise ReleaseError(f"RELEASE_ARTIFACT_CONFLICT:{path.name}")
        return
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_bytes(data)
    temp.replace(path)


def bundle_models(registry: ModelRegistry, models: Sequence[tuple[ModelManifest, bytes]]) -> None:
    """Register each gate model with the one loader artifact its manifest pins."""
    for model, data in models:
        [artifact] = model.artifact_refs
        stored = registry.put_bytes(
            data, kind=artifact.kind, artifact_id=artifact.id, version=artifact.version
        )
        if stored != artifact:  # the bytes must be the ones the manifest pins
            raise ReleaseError(f"RELEASE_MODEL_BYTES_MISMATCH:{model.model_id}")
        registry.register(model)


def write_release(
    state_root: Path,
    release_id: str,
    entries: Sequence[ReleaseEntry],
    cross_pair: Sequence[CrossPairEntry] = (),
) -> Path:
    """Stage a bundle; an existing different ``agents.json`` is never overwritten."""
    release = Path(state_root) / RELEASE_DIR
    artifacts = release / ARTIFACTS_DIR
    artifacts.mkdir(parents=True, exist_ok=True)
    specs = []
    for entry in entries:
        manifests = {
            "candidate": (entry.candidate.candidate_digest, entry.candidate),
            "plan": (entry.plan.plan_digest, entry.plan),
            "pipeline": (manifest_digest(entry.pipeline), entry.pipeline),
        }
        for digest, model in manifests.values():
            _write_once(artifacts / f"{digest}.json", model.model_dump_json().encode("utf-8"))
        strategy_digests = []
        for manifest in entry.strategies:
            digest = manifest_digest(manifest)
            _write_once(artifacts / f"{digest}.json", manifest.model_dump_json().encode("utf-8"))
            strategy_digests.append(digest)
        if entry.models:
            bundle_models(ModelRegistry(release / MODELS_DIR), entry.models)
        spec_digests = []
        for raw in entry.strategy_spec_yaml:
            digest = hashlib.sha256(raw).hexdigest()
            _write_once(artifacts / f"{digest}.yaml", raw)
            spec_digests.append(digest)
        specs.append(
            ReleaseAgentSpec(
                agent_id=entry.agent_id,
                pair=entry.pair,
                agent_kind=entry.agent_kind,
                candidate=manifests["candidate"][0],
                plan=manifests["plan"][0],
                pipeline=manifests["pipeline"][0],
                strategies=tuple(strategy_digests),
                strategy_specs=tuple(spec_digests),
            )
        )
    cross_specs = []
    for entry in cross_pair:
        digest = hashlib.sha256(entry.strategy_spec_yaml).hexdigest()
        _write_once(artifacts / f"{digest}.yaml", entry.strategy_spec_yaml)
        cross_specs.append(CrossPairAgentSpec(
            agent_id=entry.agent_id, strategy=entry.strategy, pairs=tuple(entry.pairs),
            strategy_spec=digest,
        ))
    body = ReleaseAgents(release_id=release_id, agents=tuple(specs), cross_pair=tuple(cross_specs))
    _write_once(release / AGENTS_FILE, (body.model_dump_json(indent=2) + "\n").encode("utf-8"))
    return release


def _artifact(release: Path, digest: str, suffix: str = ".json") -> bytes:
    path = release / ARTIFACTS_DIR / f"{digest}{suffix}"
    try:
        return path.read_bytes()
    except OSError as exc:
        raise ReleaseError(f"RELEASE_ARTIFACT_MISSING:{digest}") from exc


def _verified(release: Path, digest: str, model: type[BaseModel], semantic: Callable[[Any], str]):
    try:
        parsed = model.model_validate_json(_artifact(release, digest))
    except ValueError as exc:
        raise ReleaseError(f"RELEASE_ARTIFACT_INVALID:{digest}") from exc
    if semantic(parsed) != digest:
        raise ReleaseError(f"RELEASE_ARTIFACT_DIGEST_MISMATCH:{digest}")
    return parsed


def read_release_agents(state_root: Path) -> ReleaseAgents:
    path = Path(state_root) / RELEASE_DIR / AGENTS_FILE
    try:
        return ReleaseAgents.model_validate_json(path.read_bytes())
    except OSError as exc:
        raise ReleaseError("RELEASE_AGENTS_MISSING") from exc
    except ValueError as exc:
        raise ReleaseError("RELEASE_AGENTS_INVALID") from exc


def load_release_agent(
    state_root: Path, spec: ReleaseAgentSpec, **context: Any
) -> ReleaseAgent:
    """Verify one agent's artifacts and build its candidate runtime.

    Gate models load from the bundle's own registry, which re-hashes every byte; the pipeline digest
    already pins each model's manifest sha256.
    """
    release = Path(state_root) / RELEASE_DIR
    if (release / MODELS_DIR).is_dir():
        context.setdefault("models", ModelRegistry(release / MODELS_DIR))
    candidate = _verified(release, spec.candidate, VerifiedCandidate, lambda c: c.candidate_digest)
    plan = _verified(release, spec.plan, VerifiedRuntimePlan, lambda p: manifest_digest(p.plan))
    pipeline = _verified(release, spec.pipeline, PipelineManifest, manifest_digest)
    if candidate.candidate.pipeline_ref.sha256 != spec.pipeline:
        raise ReleaseError("RELEASE_PIPELINE_NOT_THE_CANDIDATES")
    strategies = {
        digest: _verified(release, digest, StrategyManifest, manifest_digest)
        for digest in spec.strategies
    }
    yaml_paths: dict[str, Path] = {}
    for digest in spec.strategy_specs:
        if hashlib.sha256(_artifact(release, digest, ".yaml")).hexdigest() != digest:
            raise ReleaseError(f"RELEASE_ARTIFACT_DIGEST_MISMATCH:{digest}")
        yaml_paths[digest] = release / ARTIFACTS_DIR / f"{digest}.yaml"
    registry = StrategyRegistry()
    specs_by_component = {}
    for path in yaml_paths.values():
        loaded = registry.load_specification_from_yaml(path)
        specs_by_component[component_id_for_strategy(loaded.strategy_id)] = loaded

    def resolve_strategy(ref: ArtifactRef) -> Any:
        manifest = strategies.get(ref.sha256)
        if manifest is None:
            raise ReleaseError(f"RELEASE_STRATEGY_NOT_BUNDLED:{ref.id}")
        component = component_id_for_strategy(manifest.strategy_id)
        if component not in specs_by_component:
            raise ReleaseError(f"RELEASE_STRATEGY_SPEC_NOT_BUNDLED:{component}")
        return registry.register_builtin(specs_by_component[component])

    try:
        runtime = CandidateRuntime.load(
            candidate, plan=plan, pipeline=pipeline, strategy_resolver=resolve_strategy, **context
        )
    except ReleaseError:
        raise
    except Exception as exc:  # noqa: BLE001 - every unresolved link fails closed, named
        raise ReleaseError(f"RELEASE_RUNTIME_UNRESOLVED:{type(exc).__name__}:{exc}") from exc
    return ReleaseAgent(spec=spec, candidate=candidate, runtime=runtime)


def load_cross_pair_agent(state_root: Path, spec: CrossPairAgentSpec) -> CrossPairAgent:
    """Verify the bundled specification and bind it to the allowlisted built-in decision."""
    from indodax_lab.strategies.c04 import c04_decide
    from indodax_lab.strategies.c11 import c11_decide
    from indodax_lab.strategies.c12 import c12_decide

    release = Path(state_root) / RELEASE_DIR
    if hashlib.sha256(_artifact(release, spec.strategy_spec, ".yaml")).hexdigest() \
            != spec.strategy_spec:
        raise ReleaseError(f"RELEASE_ARTIFACT_DIGEST_MISMATCH:{spec.strategy_spec}")
    loaded = StrategyRegistry().load_specification_from_yaml(
        release / ARTIFACTS_DIR / f"{spec.strategy_spec}.yaml"
    )
    # Cross-pair strategies are not single-pair runtime built-ins; the id itself must match.
    if loaded.strategy_id.rsplit("-", 1)[-1].upper() != spec.strategy.upper():
        raise ReleaseError(f"RELEASE_STRATEGY_SPEC_MISMATCH:{spec.strategy}")
    decide = {"c04": c04_decide, "c11": c11_decide, "c12": c12_decide}[spec.strategy]
    return CrossPairAgent(spec=spec, decide=lambda frame: decide(frame, loaded))


def release_summary(state_root: Path) -> Mapping[str, Any]:
    """Plain facts for the console; never raises."""
    try:
        body = read_release_agents(state_root)
    except ReleaseError as exc:
        return {"release_id": None, "error": str(exc), "agents": []}
    return json.loads(body.model_dump_json())
