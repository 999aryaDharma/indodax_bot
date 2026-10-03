"""First launch also publishes one gated pipeline per runnable veto model and matching technical pipeline."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from sklearn.ensemble import IsolationForest

from indodax_lab.contracts.workbench import ModelManifest
from indodax_lab.models.registry import ModelRegistry
from indodax_lab.models.tree_export import export_gbr_quantile, export_isolation_forest
from indodax_lab.pipelines.registry import PipelineService
from indodax_lab.strategies.store import StrategyService, StrategyStore
from scripts.bootstrap_first_launch import bootstrap, register_gated_pipelines

NAMES = ["atr_pct_14_1h", "bb_width_20_1h", "volume_z_20_1h", "log_ret_1_1h"]


def _register(registry: ModelRegistry, model_id: str, pair: str, data: bytes, arch: str):
    ref = registry.put_bytes(data, kind="model", artifact_id=f"{model_id}_bundle", version="1.0.0")
    return registry.register(
        ModelManifest(
            model_id=model_id, architecture=arch, version="1.0.0", artifact_refs=(ref,),
            ordered_feature_schema=tuple(NAMES), universe=(pair,),
            runtime_requirements={"feature_set": "tabular_bar_v1"},
        )
    )


def test_a_gated_pipeline_is_published_for_each_runnable_veto_model_of_the_pair(tmp_path: Path) -> None:
    root = tmp_path / "research"
    bootstrap(root, repo_root=tmp_path)  # no local candles here: strategies and technical pipelines only
    registry = ModelRegistry(root / "models")
    rng = np.random.default_rng(1)
    x = rng.normal(size=(300, 4))
    forest = IsolationForest(n_estimators=10, random_state=1).fit(x)
    gate = export_isolation_forest(
        forest, threshold=float(np.percentile(-forest.score_samples(x), 95)), model_id="M06_btc_idr",
        version="1.0.0", feature_names=NAMES, feature_set="tabular_bar_v1", parity_rows=x[:4].tolist(), provenance={},
    )
    _register(registry, "M06_btc_idr", "btc_idr", gate, "m06_anomaly_gate")
    from sklearn.ensemble import GradientBoostingRegressor

    y = x[:, 0] * 0.01
    lo = GradientBoostingRegressor(loss="quantile", alpha=0.1, n_estimators=5, max_depth=2, random_state=1).fit(x, y)
    hi = GradientBoostingRegressor(loss="quantile", alpha=0.9, n_estimators=5, max_depth=2, random_state=1).fit(x, y)
    quantile = export_gbr_quantile(
        lo, hi, model_id="M04_btc_idr", version="1.0.0", feature_names=NAMES,
        feature_set="tabular_bar_v1", parity_rows=x[:4].tolist(), provenance={},
    )
    _register(registry, "M04_btc_idr", "btc_idr", quantile, "m04_quantile_risk")

    published = register_gated_pipelines(root)
    assert sorted(published) == ["pipe_btc_c02_m06", "pipe_btc_c07_m06"]  # M04 is not a veto input

    strategies = StrategyService(StrategyStore(root / "strategies.sqlite"))
    service = PipelineService(root / "pipelines.sqlite", strategies, registry)
    for ref in service.store.list_published():
        manifest = service.store.get_published(ref)
        if manifest.pipeline_id in published:
            report = service.validate(manifest)
            assert report.valid, (manifest.pipeline_id, report.errors)
            assert manifest.ensemble_parameters == {"veto_threshold": 0.5}
            assert {r.kind for r in manifest.component_refs} == {"strategy_manifest", "model"}

    assert register_gated_pipelines(root) == []  # idempotent


def test_a_meta_label_model_only_gates_the_strategy_it_learned(tmp_path: Path) -> None:
    from sklearn.ensemble import RandomForestClassifier

    from indodax_lab.models.tree_export import export_rf_classifier

    root = tmp_path / "research"
    bootstrap(root, repo_root=tmp_path)
    registry = ModelRegistry(root / "models")
    rng = np.random.default_rng(2)
    x = rng.normal(size=(300, 4))
    y = (x[:, 0] > 0).astype(int)
    forest = RandomForestClassifier(n_estimators=5, max_depth=3, random_state=1).fit(x, y)
    data = export_rf_classifier(
        forest, model_id="M05_btc_idr", version="1.0.0", feature_names=NAMES,
        feature_set="tabular_bar_v1", positive_classes=[1], parity_rows=x[:4].tolist(), provenance={},
    )
    _register(registry, "M05_btc_idr", "btc_idr", data, "m05_meta_label")
    assert register_gated_pipelines(root) == ["pipe_btc_c02_m05"]  # not C07, not the other strategies
