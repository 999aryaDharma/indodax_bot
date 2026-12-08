"""Research candidate -> staged release bundle -> verified Production agent (CR-20261022)."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from indodax_lab.cli.export_release import main as export_main  # noqa: E402
from indodax_lab.runtimes.production.release_agents import (  # noqa: E402
    ReleaseError,
    load_release_agent,
    read_release_agents,
)
from scripts.seed_local_research import seed_research_workspace  # noqa: E402


@pytest.fixture(scope="module")
def research(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("research")
    seed_research_workspace(root)
    return root


def _candidate_id(root: Path) -> str:
    from indodax_lab.paper.research_composition import research_resolver

    return research_resolver(root).candidates.list_candidates()[0].candidate_id


def _export(research: Path, out: Path, *agents: str) -> dict:
    lines: list[str] = []

    class Out:
        def write(self, text: str) -> None:
            lines.append(text)

    code = export_main(
        ["--research-root", str(research), "--out", str(out), "--release-id", "rel-test",
         *[arg for agent in agents for arg in ("--agent", agent)]],
        stdout=Out(),
    )
    return {"code": code, **json.loads(lines[-1])}


def test_exported_candidate_loads_as_the_same_strategy(research: Path, tmp_path: Path) -> None:
    cid = _candidate_id(research)
    result = _export(research, tmp_path, f"btc-c07:btc_idr:{cid}")
    assert result["code"] == 0, result
    body = read_release_agents(tmp_path)
    [spec] = body.agents
    assert spec.pair == "btc_idr" and spec.agent_kind == "TA"
    agent = load_release_agent(tmp_path, spec)
    assert agent.runtime._strategy.specification.strategy_id == "C07"
    assert agent.strategy_id == cid


def test_a_tampered_artifact_is_refused(research: Path, tmp_path: Path) -> None:
    cid = _candidate_id(research)
    assert _export(research, tmp_path, f"a:btc_idr:{cid}")["code"] == 0
    spec = read_release_agents(tmp_path).agents[0]
    path = tmp_path / "release" / "artifacts" / f"{spec.pipeline}.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["version"] = doc["version"] + "-x"
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ReleaseError, match="RELEASE_ARTIFACT_DIGEST_MISMATCH"):
        load_release_agent(tmp_path, spec)


def test_a_missing_strategy_spec_fails_closed(research: Path, tmp_path: Path) -> None:
    cid = _candidate_id(research)
    assert _export(research, tmp_path, f"a:btc_idr:{cid}")["code"] == 0
    spec = read_release_agents(tmp_path).agents[0]
    (tmp_path / "release" / "artifacts" / f"{spec.strategy_specs[0]}.yaml").unlink()
    with pytest.raises(ReleaseError, match="RELEASE_ARTIFACT_MISSING"):
        load_release_agent(tmp_path, spec)


def test_an_existing_release_is_never_overwritten(research: Path, tmp_path: Path) -> None:
    cid = _candidate_id(research)
    assert _export(research, tmp_path, f"a:btc_idr:{cid}")["code"] == 0
    result = _export(research, tmp_path, f"b:btc_idr:{cid}")
    assert result["code"] == 1 and "RELEASE_ARTIFACT_CONFLICT" in result["error"]


def test_unknown_candidate_and_wrong_pair_are_named(research: Path, tmp_path: Path) -> None:
    assert "CANDIDATE_NOT_FOUND" in _export(research, tmp_path, "a:btc_idr:nope")["error"]
    cid = _candidate_id(research)
    assert "CANDIDATE_PAIR_NOT_IN_UNIVERSE" in _export(
        research, tmp_path / "x", f"a:doge_idr:{cid}"
    )["error"]


def test_bundle_survives_a_copy_to_another_root(research: Path, tmp_path: Path) -> None:
    cid = _candidate_id(research)
    assert _export(research, tmp_path / "staged", f"a:btc_idr:{cid}")["code"] == 0
    shutil.copytree(tmp_path / "staged" / "release", tmp_path / "prod" / "release")
    spec = read_release_agents(tmp_path / "prod").agents[0]
    assert load_release_agent(tmp_path / "prod", spec).runtime is not None


def test_cross_pair_agent_bundles_its_spec_and_binds_the_builtin(tmp_path: Path) -> None:
    lines: list[str] = []

    class Out:
        def write(self, text: str) -> None:
            lines.append(text)

    code = export_main(
        ["--research-root", str(tmp_path), "--out", str(tmp_path), "--release-id", "rel-x",
         "--cross-pair", "rot:c04:eth_idr,btc_idr"],
        stdout=Out(),
    )
    assert code == 0, lines
    from indodax_lab.runtimes.production.release_agents import load_cross_pair_agent

    [spec] = read_release_agents(tmp_path).cross_pair
    assert spec.pairs == ("btc_idr", "eth_idr")  # canonical order
    agent = load_cross_pair_agent(tmp_path, spec)
    assert agent.strategy_id == "C04" and callable(agent.decide)

    yaml_path = tmp_path / "release" / "artifacts" / f"{spec.strategy_spec}.yaml"
    yaml_path.write_bytes(yaml_path.read_bytes() + b"\n# tampered\n")
    with pytest.raises(ReleaseError, match="RELEASE_ARTIFACT_DIGEST_MISMATCH"):
        load_cross_pair_agent(tmp_path, spec)


def test_a_cross_pair_spec_of_another_strategy_is_refused(tmp_path: Path) -> None:
    from indodax_lab.runtimes.production.release_agents import (
        CrossPairEntry,
        load_cross_pair_agent,
        write_release,
    )

    c12 = (ROOT / "configs" / "strategies" / "C12_v1.yaml").read_bytes()
    write_release(tmp_path, "r", [], [CrossPairEntry("rot", "c04", ["btc_idr", "eth_idr"], c12)])
    [spec] = read_release_agents(tmp_path).cross_pair
    with pytest.raises(ReleaseError, match="RELEASE_STRATEGY_SPEC_MISMATCH"):
        load_cross_pair_agent(tmp_path, spec)



def test_a_gate_model_travels_in_the_bundle_and_is_verified_on_load(tmp_path: Path) -> None:
    """TA+ML agents in Main: the release carries the model the pipeline pins, hash-checked."""
    from indodax_lab.models.registry import ArtifactHashMismatchError, ModelRegistry
    from indodax_lab.runtimes.production.release_agents import bundle_models
    from tests.unit.lab.runtime.test_model_gate import _model

    source, ref = _model(tmp_path / "research")
    manifest, _ref, _loader = source.verified_manifest(ref)
    data = source.read_object(manifest.artifact_refs[0])

    registry = ModelRegistry(tmp_path / "release" / "models")
    bundle_models(registry, [(manifest, data)])
    assert registry.load_verified(ref).model_id == manifest.model_id

    with pytest.raises(ReleaseError, match="RELEASE_MODEL_BYTES_MISMATCH"):
        bundle_models(ModelRegistry(tmp_path / "other"), [(manifest, data + b" ")])
    registry.object_path(manifest.artifact_refs[0]).write_bytes(data + b" ")  # tampered on disk
    with pytest.raises(ArtifactHashMismatchError):
        registry.load_verified(ref)
