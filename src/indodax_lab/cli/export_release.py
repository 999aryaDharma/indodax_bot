"""Stage a Production release bundle from Research candidates (CR-20261022).

Research side only: reads the research root's verified candidates and writes the immutable bundle
`runtimes.production.release_agents` reads. Copy the resulting ``release/`` directory to the
Production state root; Production re-verifies every artifact on load. No credentials, no network.

    python -m indodax_lab.cli.export_release --research-root R --out OUT --release-id rel-1 \
        --agent btc-c07:btc_idr:cand_exp_812f218ef0ce [--agent ...]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from indodax_lab.contracts.identity import ArtifactRef, manifest_digest
from indodax_lab.control.proposal_emitter import agent_kind_for_pipeline
from indodax_lab.models.registry import ModelRegistry
from indodax_lab.paper.research_composition import STRATEGY_CONFIG_DIR, research_resolver
from indodax_lab.pipelines.registry import PipelineService
from indodax_lab.runtimes.production.release_agents import (
    CrossPairEntry,
    ReleaseEntry,
    write_release,
)
from indodax_lab.strategies.registry import component_id_for_strategy
from indodax_lab.strategies.store import StrategyService, StrategyStore


def build_entry(
    research_root: Path, agent_id: str, pair: str, candidate_id: str, version: str | None = None,
    *, config_dir: Path = STRATEGY_CONFIG_DIR,
) -> ReleaseEntry:
    resolver = research_resolver(research_root, config_dir=config_dir)
    matches = [
        m for m in resolver.candidates.list_candidates()
        if m.candidate_id == candidate_id and (version is None or m.version == version)
    ]
    if not matches:
        raise ValueError(f"CANDIDATE_NOT_FOUND:{candidate_id}")
    manifest = matches[-1]
    ref = ArtifactRef(
        kind="candidate", id=manifest.candidate_id, version=manifest.version,
        sha256=manifest_digest(manifest),
    )
    verified = resolver.candidates.verify(ref)
    if pair not in manifest.universe:
        raise ValueError(f"CANDIDATE_PAIR_NOT_IN_UNIVERSE:{pair}")
    strategy_service = StrategyService(StrategyStore(research_root / "strategies.sqlite"))
    pipelines = PipelineService(
        research_root / "pipelines.sqlite",
        strategy_service,
        ModelRegistry(research_root / "models"),
    )
    pipeline = pipelines.store.get_published(verified.candidate.pipeline_ref)
    kind = agent_kind_for_pipeline(pipeline)
    if kind is None:
        raise ValueError("CANDIDATE_PIPELINE_HAS_NO_TA_NODE")
    strategies = [
        strategy_service.store.get(r)
        for r in pipeline.component_refs
        if r.kind == "strategy_manifest"
    ]
    models = ModelRegistry(research_root / "models")
    gate_models = []
    for component in pipeline.component_refs:
        if component.kind == "model":
            model, _ref, _loader = models.verified_manifest(component)
            gate_models.append((model, models.read_object(model.artifact_refs[0])))
    specs = [
        (Path(config_dir) / f"{component_id_for_strategy(s.strategy_id)}_v1.yaml").read_bytes()
        for s in strategies
    ]
    return ReleaseEntry(
        agent_id=agent_id, pair=pair, agent_kind=kind, candidate=verified,
        plan=resolver.plan_of(ref), pipeline=pipeline, strategies=strategies,
        strategy_spec_yaml=specs, models=gate_models,
    )


def main(argv: Sequence[str] | None = None, *, stdout: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--research-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="directory receiving release/")
    parser.add_argument("--release-id", required=True)
    parser.add_argument(
        "--agent", action="append", default=[],
        help="AGENT_ID:PAIR:CANDIDATE_ID[:VERSION]; repeat per agent",
    )
    parser.add_argument(
        "--cross-pair", action="append", default=[],
        help="AGENT_ID:c04|c11|c12:PAIR,PAIR[,...] (cross-pair strategy on the shared pool)",
    )
    args = parser.parse_args(argv)
    try:
        entries, cross = [], []
        for raw in args.agent:
            parts = raw.split(":")
            if len(parts) not in (3, 4):
                raise ValueError(f"AGENT_ARGUMENT_INVALID:{raw}")
            entries.append(build_entry(args.research_root, *parts))
        for raw in args.cross_pair:
            parts = raw.split(":")
            if len(parts) != 3:
                raise ValueError(f"CROSS_PAIR_ARGUMENT_INVALID:{raw}")
            agent_id, strategy, pairs = parts
            spec = (STRATEGY_CONFIG_DIR / f"{strategy.upper()}_v1.yaml").read_bytes()
            cross.append(CrossPairEntry(agent_id, strategy, pairs.split(","), spec))
        if not entries and not cross:
            raise ValueError("NO_AGENTS: give --agent and/or --cross-pair")
        release = write_release(args.out, args.release_id, entries, cross)
    except (ValueError, KeyError, OSError) as exc:
        stdout.write(json.dumps({"ok": False, "error": str(exc)}) + "\n")
        return 1
    stdout.write(json.dumps(
        {"ok": True, "release": str(release), "agents": len(entries) + len(cross)}
    ) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
