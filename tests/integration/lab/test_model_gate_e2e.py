"""ADR-015 end to end: compose TA + M01, compile, validate, run, and see the veto in the result.

Seeded temp Research root (never the operator's state), a small M01 trained on synthetic rows over
the real registry feature names. No network, no credentials.
"""

from __future__ import annotations

import copy
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from indodax_lab.contracts.workbench import ModelManifest
from indodax_lab.models.artifacts import PortableBundle
from indodax_lab.models.m01_logistic import M01Config, M01LogisticTrainer
from indodax_lab.models.registry import ModelRegistry
from scripts.dev_research_server import create_local_research_app
from scripts.seed_local_research import seed_research_workspace

FEATURES = (
    "log_ret_1_1h",
    "log_ret_6_1h",
    "log_ret_24_1h",
    "atr_pct_14_1h",
    "ema_ratio_20_50_1h",
    "bb_z_20_1h",
    "bb_width_20_1h",
    "rsi_centered_14_1h",
    "adx_14_1h",
    "volume_z_20_1h",
)


def _register_m01(root: Path, pair: str = "btc_idr", base_strategy: str | None = None) -> dict:
    registry = ModelRegistry(root / "models")
    model_id = f"M01_{pair}" if base_strategy is None else f"M01_{pair}_{base_strategy.lower()}"
    rng = np.random.default_rng(11)
    x = pd.DataFrame(rng.standard_normal((300, len(FEATURES))), columns=list(FEATURES))
    y = pd.Series([i % 2 for i in range(300)])
    trainer = M01LogisticTrainer(config=M01Config(model_id=model_id, version="1.0.0", max_iter=50, seed=5))
    fitted = trainer.train_and_calibrate(
        X_train=x.iloc[:240], y_train=y.iloc[:240], X_val=x.iloc[240:], y_val=y.iloc[240:],
        feature_names=list(FEATURES),
    )
    payload = PortableBundle.from_m01(bundle=fitted, trainer=trainer).to_bytes()
    bundle_ref = registry.put_bytes(payload, kind="model", artifact_id=f"{model_id}_bundle", version="1.0.0")
    ref = registry.register(
        ModelManifest(
            model_id=model_id, architecture="m01_logistic", version="1.0.0",
            artifact_refs=(bundle_ref,), ordered_feature_schema=FEATURES, universe=(pair,),
            runtime_requirements={"base_strategy": base_strategy} if base_strategy else {},
        )
    )
    return ref.model_dump(mode="json")


@pytest.fixture()
def workspace(tmp_path: Path):
    root = tmp_path / "research"
    seed_research_workspace(root)
    model_ref = _register_m01(root)
    app = create_local_research_app(root, enable_experiments=True, enable_lifecycle=True)
    with TestClient(app) as client:
        yield client, model_ref, root


def _items(client: TestClient, collection: str) -> list[dict]:
    return client.get(f"/research/{collection}").json()["data"]["items"]


def _base_manifest(client: TestClient, pipeline_id: str) -> dict:
    base = next(p for p in _items(client, "pipelines") if p["manifest"]["pipeline_id"] == "pipe_c07_mean_reversion")
    manifest = copy.deepcopy(base["manifest"])
    manifest["pipeline_id"] = pipeline_id
    return manifest


def _with_model(manifest: dict, model_ref: dict, threshold) -> dict:
    manifest = copy.deepcopy(manifest)
    mid = model_ref["id"]
    manifest["nodes"] += [
        {"node_id": "feats", "kind": "indicators_features", "output_port": "FeatureFrame"},
        {"node_id": mid, "kind": "ml", "output_port": "ProbabilityVector"},
    ]
    manifest["edges"] += [
        {"source_node": "ds_1", "source_port": "MarketObservation", "target_node": "feats", "target_port": "MarketObservation"},
        {"source_node": "feats", "source_port": "FeatureFrame", "target_node": mid, "target_port": "FeatureFrame"},
        {"source_node": mid, "source_port": "ProbabilityVector", "target_node": "gate", "target_port": "ProbabilityVector"},
    ]
    manifest["component_refs"] = [*manifest["component_refs"], model_ref]
    manifest["ensemble_parameters"] = {} if threshold is None else {"veto_threshold": threshold}
    return manifest


def _publish(client: TestClient, manifest: dict) -> dict:
    created = client.post("/research/pipelines/drafts", json={"manifest": manifest})
    assert created.status_code == 200, created.text
    draft = created.json()["data"]
    published = client.post(
        f"/research/pipelines/drafts/{draft['draft_id']}/publish",
        json={"expected_revision": draft["revision"]},
    )
    assert published.status_code == 200, published.text
    return published.json()["data"]["artifact_ref"]


def _plan(client: TestClient, pipeline_ref: dict):
    dataset = _items(client, "datasets")[0]
    return client.post(
        "/research/pipelines/plans",
        json={"pipeline_ref": pipeline_ref, "dataset_ref": dataset["artifact_ref"], "seed": 7},
    ), dataset


def _run(client: TestClient, pipeline_ref: dict, dataset: dict, name: str) -> dict:
    created = client.post(
        "/research/experiments",
        json={
            "manifest": {
                "name": name, "dataset_ref": dataset["artifact_ref"], "pipeline_ref": pipeline_ref,
                "policy_version": "1.0.0", "seed": 7, "pairs": ["btc_idr"], "capital": "10000000",
            }
        },
    )
    experiment_id = created.json()["data"]["experiment_id"]
    assert client.post(f"/research/experiments/{experiment_id}/validate").json()["data"]["validation"]["valid"]
    ran = client.post(f"/research/experiments/{experiment_id}/run")
    assert ran.status_code == 200, ran.text
    assert ran.json()["data"]["status"] == "SUCCESS", ran.json()["data"].get("error_message")
    return ran.json()["data"]


def _order_count(record: dict) -> int:
    return sum(len(child["order_ids"]) for child in record["result"]["children"])


def test_the_plan_carries_the_union_of_strategy_and_model_features(workspace) -> None:
    client, model_ref, _root = workspace
    ref = _publish(client, _with_model(_base_manifest(client, "pipe_gated_plan"), model_ref, 0.5))
    plan, _ = _plan(client, ref)
    assert plan.status_code == 200, plan.text
    names = plan.json()["data"]["ordered_feature_names"]
    assert names[: len(names) - len(FEATURES)][0] == "close"
    assert tuple(names[-len(FEATURES):]) == FEATURES


def test_a_model_without_a_threshold_is_refused_when_compiling(workspace) -> None:
    client, model_ref, _root = workspace
    ref = _publish(client, _with_model(_base_manifest(client, "pipe_no_threshold"), model_ref, None))
    plan, _ = _plan(client, ref)
    assert plan.status_code == 400
    assert plan.json()["detail"].startswith("RUNTIME_VETO_THRESHOLD_REQUIRED")


def test_a_model_for_another_pair_is_refused_when_compiling(workspace) -> None:
    client, _, root = workspace
    eth = _register_m01(root, "eth_idr")
    ref = _publish(client, _with_model(_base_manifest(client, "pipe_wrong_pair_model"), eth, 0.5))
    plan, _ = _plan(client, ref)
    assert plan.status_code == 400
    assert plan.json()["detail"].startswith("MODEL_UNIVERSE_MISMATCH")


def test_a_gated_run_never_has_more_orders_than_the_technical_run(workspace) -> None:
    """Invariant on the seeded data (which gives the technical strategy no entries, so this only
    proves the gated pipeline runs and cannot add orders). The veto effect itself is proven on
    entries in tests/unit/lab/runtime/test_model_gate.py and on real candles by the first-launch
    verification in docs/implementation/LOCAL-RUN.md."""
    client, model_ref, _root = workspace
    ta_ref = _publish(client, _base_manifest(client, "pipe_gate_ta"))
    _, dataset = _plan(client, ta_ref)
    ta = _run(client, ta_ref, dataset, "ta only")
    gated_ref = _publish(client, _with_model(_base_manifest(client, "pipe_gate_any"), model_ref, 0.01))
    assert _plan(client, gated_ref)[0].status_code == 200
    gated = _run(client, gated_ref, dataset, "gated")
    assert _order_count(gated) <= _order_count(ta)


def test_a_model_bound_to_another_strategy_is_refused_at_compile(workspace) -> None:
    client, _model_ref, root = workspace
    bound = _register_m01(root, pair="btc_idr", base_strategy="C02")  # a model that learned C02 outcomes
    manifest = _with_model(_base_manifest(client, "pipe_bound"), bound, 0.4)
    ref = _publish(client, manifest)
    response, _dataset = _plan(client, ref)
    assert response.status_code == 400, response.text
    assert "MODEL_BASE_STRATEGY_MISMATCH" in response.text
