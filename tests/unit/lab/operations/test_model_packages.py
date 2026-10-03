"""Lenovo -> ASUS model package: build, verify, install into a Research root, prove parity (ADR-015).

Temp roots only; nothing here can reach a Production root, a live key or the network.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from sklearn.ensemble import IsolationForest

from indodax_lab.contracts.workbench import ModelManifest
from indodax_lab.models.registry import FeatureFrame, ModelRegistry
from indodax_lab.models.tree_export import export_isolation_forest
from indodax_lab.operations.model_packages import (
    ModelPackageError,
    build_model_package,
    install_model_package,
)

REPO = Path(__file__).resolve().parents[4]
NAMES = ["atr_pct_14_1h", "bb_width_20_1h", "volume_z_20_1h"]


def _registry(root: Path, model_id: str = "M06_pkg") -> tuple[ModelRegistry, list]:
    registry = ModelRegistry(root / "models")
    rng = np.random.default_rng(3)
    x = rng.normal(size=(300, 3))
    forest = IsolationForest(n_estimators=20, random_state=1).fit(x)
    threshold = float(np.percentile(-forest.score_samples(x), 95))
    data = export_isolation_forest(
        forest, threshold=threshold, model_id=model_id, version="1.0.0", feature_names=NAMES,
        feature_set="tabular_bar_v1", parity_rows=x[:6].tolist(), provenance={"t": 1},
    )
    bundle_ref = registry.put_bytes(data, kind="model", artifact_id=f"{model_id}_bundle", version="1.0.0")
    ref = registry.register(
        ModelManifest(
            model_id=model_id, architecture="m06_anomaly_gate", version="1.0.0", artifact_refs=(bundle_ref,),
            ordered_feature_schema=tuple(NAMES), universe=("btc_idr",),
            runtime_requirements={"feature_set": "tabular_bar_v1"},
        )
    )
    return registry, [ref]


def _package(tmp_path: Path) -> Path:
    registry, refs = _registry(tmp_path / "lenovo")
    return build_model_package(
        registry, refs, tmp_path / "bundle", repo_root=REPO, git_sha="1" * 40, source_host="lenovo"
    )


def test_a_package_installs_into_a_fresh_research_root_and_the_model_is_runnable(tmp_path) -> None:
    bundle = _package(tmp_path)
    report = install_model_package(bundle, tmp_path / "asus", repo_root=REPO, host="asus-test", init_research_root=True)
    assert [m.status for m in report.models] == ["RUNNABLE"]
    model = report.models[0]
    assert model.model_id == "M06_pkg" and model.parity == "PASS" and model.loader_id == "tree_ensemble_json_v1"

    registry = ModelRegistry(tmp_path / "asus" / "models")
    entry = next(e for e in registry.list_models() if e.registered)
    assert entry.verified and entry.compatible and entry.runtime_eligible
    predictor = registry.load_verified(entry.manifest_ref)
    prob = predictor.predict_proba(
        FeatureFrame(feature_names=tuple(NAMES), rows=((0.0, 0.0, 0.0),))
    ).probabilities[0]
    assert prob in (0.0, 1.0)


def test_installation_leaves_evidence_and_a_namespace_marker(tmp_path) -> None:
    bundle = _package(tmp_path)
    report = install_model_package(bundle, tmp_path / "asus", repo_root=REPO, host="asus-test", init_research_root=True)
    evidence = json.loads((tmp_path / "asus" / "deployments" / f"{report.manifest_hash}.json").read_text())
    assert evidence["host"] == "asus-test" and evidence["git_sha"] == "1" * 40
    assert evidence["models"][0]["parity"] == "PASS"
    assert (tmp_path / "asus" / ".namespace").read_text().strip() == "research"


def test_installing_twice_is_idempotent(tmp_path) -> None:
    bundle = _package(tmp_path)
    first = install_model_package(bundle, tmp_path / "asus", repo_root=REPO, host="h", init_research_root=True)
    second = install_model_package(bundle, tmp_path / "asus", repo_root=REPO, host="h", init_research_root=True)
    assert first.manifest_hash == second.manifest_hash
    assert [m.status for m in second.models] == ["RUNNABLE"]


def test_a_tampered_package_file_is_refused_and_the_destination_stays_untouched(tmp_path) -> None:
    bundle = _package(tmp_path)
    victim = next((bundle / "objects").iterdir())
    victim.write_bytes(victim.read_bytes() + b" ")
    with pytest.raises(Exception, match="(?i)checksum|corrupt|mismatch"):
        install_model_package(bundle, tmp_path / "asus", repo_root=REPO, host="h", init_research_root=True)
    assert not (tmp_path / "asus" / "models").exists()


def test_a_production_root_is_never_written(tmp_path) -> None:
    bundle = _package(tmp_path)
    prod = tmp_path / "production" / "state"
    with pytest.raises(ModelPackageError, match="NAMESPACE_NOT_RESEARCH"):
        install_model_package(bundle, prod, repo_root=REPO, host="h")
    assert not prod.exists()

    other = tmp_path / "asus_other"
    other.mkdir()
    (other / ".namespace").write_text("production\n")
    with pytest.raises(ModelPackageError, match="NAMESPACE_NOT_RESEARCH"):
        install_model_package(bundle, other, repo_root=REPO, host="h")
    assert not (other / "models").exists()


def test_a_receiving_host_with_different_feature_definitions_refuses_the_models(tmp_path) -> None:
    bundle = _package(tmp_path)
    fake_repo = tmp_path / "fake_repo"
    (fake_repo / "configs" / "features").mkdir(parents=True)
    (fake_repo / "configs" / "costs").mkdir(parents=True)
    shutil.copy(REPO / "configs" / "costs" / "indodax_idr_v1.yaml", fake_repo / "configs" / "costs" / "indodax_idr_v1.yaml")
    (fake_repo / "configs" / "features" / "tabular_bar_v1.yaml").write_text("feature_set_id: other\n")
    with pytest.raises(ModelPackageError, match="FEATURE_REGISTRY_MISMATCH"):
        install_model_package(bundle, tmp_path / "asus", repo_root=fake_repo, host="h", init_research_root=True)
    assert not (tmp_path / "asus" / "models").exists()


def test_a_cost_schedule_that_differs_is_recorded_not_hidden(tmp_path) -> None:
    bundle = _package(tmp_path)
    fake_repo = tmp_path / "fake_repo2"
    shutil.copytree(REPO / "configs" / "features", fake_repo / "configs" / "features")
    (fake_repo / "configs" / "costs").mkdir(parents=True)
    (fake_repo / "configs" / "costs" / "indodax_idr_v1.yaml").write_text("# a newer schedule\n")
    report = install_model_package(bundle, tmp_path / "asus", repo_root=fake_repo, host="h", init_research_root=True)
    assert report.cost_schedule_matches is False
    assert [m.status for m in report.models] == ["RUNNABLE"]


def test_a_model_whose_library_is_missing_is_registered_but_not_runnable(tmp_path, monkeypatch) -> None:
    pytest.importorskip("xgboost")
    import xgboost as xgb

    from indodax_lab.models import registry as registry_module
    from indodax_lab.models.xgb_bundle import build_xgboost_bundle

    registry = ModelRegistry(tmp_path / "lenovo" / "models")
    rng = np.random.default_rng(1)
    x = rng.normal(size=(200, 3))
    booster = xgb.train(
        {"objective": "binary:logistic", "nthread": 1},
        xgb.DMatrix(x.astype(np.float32), label=(x[:, 0] > 0).astype(int)), num_boost_round=5,
    )
    data = build_xgboost_bundle(
        model_id="M02_pkg", version="1.0.0", feature_names=NAMES, feature_set="tabular_bar_v1",
        ubj_bytes=bytes(booster.save_raw(raw_format="ubj")), feature_means={n: 0.0 for n in NAMES},
        feature_stds={n: 1.0 for n in NAMES}, calibration={"method": "platt", "a": 1.0, "b": 0.0},
        parity_rows=x[:4].tolist(), provenance={},
    )
    bundle_ref = registry.put_bytes(data, kind="model", artifact_id="M02_pkg_bundle", version="1.0.0")
    ref = registry.register(
        ModelManifest(
            model_id="M02_pkg", architecture="m02_xgboost", version="1.0.0", artifact_refs=(bundle_ref,),
            ordered_feature_schema=tuple(NAMES), universe=("btc_idr",),
            runtime_requirements={"xgboost": "2", "feature_set": "tabular_bar_v1"},
        )
    )
    bundle = build_model_package(registry, [ref], tmp_path / "bundle", repo_root=REPO, git_sha="2" * 40, source_host="lenovo")
    monkeypatch.setattr(registry_module, "check_xgboost_availability", lambda: False)
    report = install_model_package(bundle, tmp_path / "asus", repo_root=REPO, host="asus-test", init_research_root=True)
    assert report.models[0].status == "REGISTERED_NOT_RUNNABLE"
    assert "XGBOOST_UNAVAILABLE" in report.models[0].reason


def test_a_model_that_fails_parity_on_the_receiving_host_is_not_registered(tmp_path, monkeypatch) -> None:
    from indodax_lab.models import registry as registry_module
    from indodax_lab.models.tree_bundle import TreeParityFailedError

    bundle = _package(tmp_path)

    def failing(_data: bytes):
        raise TreeParityFailedError("PARITY_FAILED: simulated drift on this host")

    monkeypatch.setitem(registry_module._LOADER_FUNCTIONS, "tree_ensemble_json_v1", failing)  # noqa: SLF001
    with pytest.raises(ModelPackageError, match="PACKAGE_MODEL_REFUSED"):
        install_model_package(bundle, tmp_path / "asus", repo_root=REPO, host="asus-test", init_research_root=True)
    registry = ModelRegistry(tmp_path / "asus" / "models")
    assert [e for e in registry.list_models() if e.registered] == []


def test_a_model_that_fails_parity_on_the_building_host_is_never_packaged(tmp_path, monkeypatch) -> None:
    from indodax_lab.models import registry as registry_module
    from indodax_lab.models.tree_bundle import TreeParityFailedError

    registry, refs = _registry(tmp_path / "lenovo")

    def failing(_data: bytes):
        raise TreeParityFailedError("PARITY_FAILED: simulated")

    monkeypatch.setitem(registry_module._LOADER_FUNCTIONS, "tree_ensemble_json_v1", failing)  # noqa: SLF001
    with pytest.raises(ModelPackageError, match="PACKAGE_MODEL_REFUSED"):
        build_model_package(registry, refs, tmp_path / "bundle", repo_root=REPO, git_sha="3" * 40, source_host="lenovo")
    assert not (tmp_path / "bundle").exists()


def test_a_format_without_reference_vectors_reports_hash_only_not_parity(tmp_path) -> None:
    import pandas as pd

    from indodax_lab.models.artifacts import PortableBundle
    from indodax_lab.models.m01_logistic import M01Config, M01LogisticTrainer

    registry = ModelRegistry(tmp_path / "lenovo" / "models")
    rng = np.random.default_rng(2)
    x = pd.DataFrame(rng.normal(size=(300, 3)), columns=NAMES)
    y = pd.Series([i % 2 for i in range(300)])
    trainer = M01LogisticTrainer(config=M01Config(model_id="M01_pkg", version="1.0.0", max_iter=50, seed=1))
    fitted = trainer.train_and_calibrate(
        X_train=x.iloc[:240], y_train=y.iloc[:240], X_val=x.iloc[240:], y_val=y.iloc[240:], feature_names=NAMES
    )
    data = PortableBundle.from_m01(bundle=fitted, trainer=trainer).to_bytes()
    bundle_ref = registry.put_bytes(data, kind="model", artifact_id="M01_pkg_bundle", version="1.0.0")
    ref = registry.register(
        ModelManifest(
            model_id="M01_pkg", architecture="m01_logistic", version="1.0.0", artifact_refs=(bundle_ref,),
            ordered_feature_schema=tuple(NAMES), universe=("btc_idr",),
            runtime_requirements={"feature_set": "tabular_bar_v1"},
        )
    )
    bundle = build_model_package(registry, [ref], tmp_path / "bundle", repo_root=REPO, git_sha="4" * 40, source_host="lenovo")
    report = install_model_package(bundle, tmp_path / "asus", repo_root=REPO, host="h", init_research_root=True)
    assert report.models[0].status == "RUNNABLE" and report.models[0].parity == "HASH_ONLY"


def test_an_unmarked_root_is_refused_unless_the_operator_initializes_it(tmp_path) -> None:
    bundle = _package(tmp_path)
    root = tmp_path / "some_state"
    with pytest.raises(ModelPackageError, match="NAMESPACE_UNMARKED"):
        install_model_package(bundle, root, repo_root=REPO, host="h")
    assert not root.exists()
    install_model_package(bundle, root, repo_root=REPO, host="h", init_research_root=True)
    # once marked, later installs need no flag
    install_model_package(bundle, root, repo_root=REPO, host="h")


def test_the_production_state_root_environment_is_never_written(tmp_path, monkeypatch) -> None:
    bundle = _package(tmp_path)
    prod = tmp_path / "var" / "lib" / "state"
    monkeypatch.setenv("PRODUCTION_STATE_ROOT", str(prod))
    for target in (prod, prod / "research", tmp_path / "var"):
        with pytest.raises(ModelPackageError, match="NAMESPACE_NOT_RESEARCH"):
            install_model_package(bundle, target, repo_root=REPO, host="h", init_research_root=True)
    assert not prod.exists()


def test_a_refusal_midway_registers_nothing_and_leaves_failure_evidence(tmp_path, monkeypatch) -> None:
    from indodax_lab.models import registry as registry_module
    from indodax_lab.models.tree_bundle import TreeEnsembleLoader, TreeParityFailedError

    registry, first = _registry(tmp_path / "lenovo")
    _, second = _registry(tmp_path / "lenovo", "M06_pkg_two")
    refs = [first[0], second[0]]
    bundle = build_model_package(
        registry, refs, tmp_path / "bundle", repo_root=REPO, git_sha="5" * 40, source_host="lenovo"
    )
    calls = {"n": 0}
    real = TreeEnsembleLoader().load_from_bytes

    def flaky(data: bytes):
        calls["n"] += 1
        if calls["n"] == 2:
            raise TreeParityFailedError("PARITY_FAILED: simulated on the second model")
        return real(data)

    monkeypatch.setitem(registry_module._LOADER_FUNCTIONS, "tree_ensemble_json_v1", flaky)  # noqa: SLF001
    with pytest.raises(ModelPackageError, match="PACKAGE_MODEL_REFUSED"):
        install_model_package(bundle, tmp_path / "asus", repo_root=REPO, host="h", init_research_root=True)
    assert [e for e in ModelRegistry(tmp_path / "asus" / "models").list_models() if e.registered] == []
    failed = list((tmp_path / "asus" / "deployments").glob("failed-*.json"))
    assert len(failed) == 1 and "PARITY_FAILED" in failed[0].read_text()
