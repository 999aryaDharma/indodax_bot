"""ADR-015: model feature sets the runtime reproduces, and a legacy-feature XGBoost model gated end to end."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
import xgboost as xgb

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.contracts.workbench import ModelManifest, PipelineManifest, PipelineNode
from indodax_lab.models.registry import (
    RUNNABLE_FEATURE_SETS,
    ModelRegistry,
    RuntimeBlockedError,
)
from indodax_lab.models.xgb_bundle import build_xgboost_bundle
from indodax_lab.runtime import CandidateRuntime, CandidateRuntimeError
from indodax_lab.runtime.feature_providers import (
    LEGACY,
    LEGACY_FEATURES,
    LEGACY_MIN_BARS,
    LEGACY_WINDOW,
    compute_legacy_features,
    supported_feature_sets,
)
from .test_model_gate import (
    FEATURES,
    PAIR,
    _always_buy_strategy,
    _edge,
    _entries,
    _event,
    _model,
    _plan,
    _policy,
    _series,
    _state,
)


def _ohlcv_frame(n: int = 300, seed: int = 2) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 1000 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    return pd.DataFrame(
        {
            "high": close * (1 + rng.uniform(0.0, 0.01, n)),
            "low": close * (1 - rng.uniform(0.0, 0.01, n)),
            "close": close,
            "base_volume": rng.uniform(5, 50, n),
        }
    )


# Frozen copy of the retired paper/live_shadow_engine.py (removed 2026-12-11): the oracle the
# legacy_shadow_v2 models were trained against. Do not "fix" it; keep it AST-identical.
_ENGINE_FEATURE_COLS = (
    "log_ret_1", "log_ret_6", "log_ret_24", "atr_pct_14",
    "ema_ratio_20_50", "dist_ema_200", "bb_z", "bb_width",
    "rsi_14", "adx_14", "vol_z_20",
)


def _engine_compute_features(df: pd.DataFrame) -> pd.DataFrame:
    high, low, close = df["high"], df["low"], df["close"]
    prev_close = close.shift(1)
    tr = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
    ).max(axis=1)
    df["atr_14"] = tr.rolling(14).mean().fillna(0.0)
    df["ema_200"] = close.ewm(span=200, adjust=False).mean()
    df["ema_20"] = close.ewm(span=20, adjust=False).mean()
    df["ema_50"] = close.ewm(span=50, adjust=False).mean()
    df["log_ret_1"] = np.log(close / close.shift(1)).fillna(0.0)
    df["log_ret_6"] = np.log(close / close.shift(6)).fillna(0.0)
    df["log_ret_24"] = np.log(close / close.shift(24)).fillna(0.0)
    df["atr_pct_14"] = (df["atr_14"] / close).fillna(0.0)
    df["ema_ratio_20_50"] = ((df["ema_20"] / df["ema_50"]) - 1.0).fillna(0.0)
    df["dist_ema_200"] = ((close / df["ema_200"]) - 1.0).fillna(0.0)
    sma20 = close.rolling(20).mean()
    std20 = close.rolling(20).std(ddof=1)
    df["bb_z"] = ((close - sma20) / std20).fillna(0.0)
    df["bb_width"] = ((4 * std20) / sma20).fillna(0.0)
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    rs = gain.rolling(14).mean() / loss.rolling(14).mean().replace(0, np.nan)
    df["rsi_14"] = ((100 - (100 / (1 + rs))) / 100.0).fillna(0.5)
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    tr_14 = tr.rolling(14).sum().replace(0, np.nan)
    plus_di = 100 * pd.Series(plus_dm).rolling(14).sum() / tr_14
    minus_di = 100 * pd.Series(minus_dm).rolling(14).sum() / tr_14
    dx = (
        (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan) * 100
    ).fillna(0.0)
    df["adx_14"] = (dx.rolling(14).mean() / 100.0).fillna(0.0)
    vol_mean = df["base_volume"].rolling(20).mean()
    vol_std = df["base_volume"].rolling(20).std(ddof=1)
    df["vol_z_20"] = ((df["base_volume"] - vol_mean) / vol_std).fillna(0.0)
    return df


def test_the_legacy_feature_set_reproduces_the_shadow_engine_exactly() -> None:
    assert _ENGINE_FEATURE_COLS == LEGACY_FEATURES
    frame = _ohlcv_frame()
    theirs = _engine_compute_features(frame.copy())
    ours = compute_legacy_features(frame.copy())
    for name in LEGACY_FEATURES:
        assert np.array_equal(ours[name].to_numpy(), theirs[name].to_numpy()), name


def test_the_registry_and_the_runtime_agree_on_the_runnable_feature_sets() -> None:
    assert RUNNABLE_FEATURE_SETS == frozenset(supported_feature_sets())


def _xgb_model(tmp_path, registry: ModelRegistry, *, feature_set: str = LEGACY, model_id: str = "M02_legacy"):
    rng = np.random.default_rng(8)
    names = list(LEGACY_FEATURES)
    x = rng.normal(size=(400, len(names)))
    y = (x[:, 0] + rng.normal(scale=0.7, size=400) > 0).astype(int)
    means, stds = x.mean(axis=0), x.std(axis=0)
    booster = xgb.train(
        {"objective": "binary:logistic", "max_depth": 3, "eta": 0.2, "seed": 1, "nthread": 1},
        xgb.DMatrix(((x - means) / stds).astype(np.float32), label=y),
        num_boost_round=20,
    )
    data = build_xgboost_bundle(
        model_id=model_id, version="1.0.0", feature_names=names, feature_set=feature_set,
        ubj_bytes=bytes(booster.save_raw(raw_format="ubj")),
        feature_means=dict(zip(names, map(float, means), strict=True)),
        feature_stds=dict(zip(names, map(float, stds), strict=True)),
        calibration={"method": "platt", "a": 0.9, "b": 0.05}, parity_rows=x[:5].tolist(),
        provenance={"source": "unit test"},
    )
    ref = registry.put_bytes(data, kind="model", artifact_id=f"{model_id}_bundle", version="1.0.0")
    return registry.register(
        ModelManifest(
            model_id=model_id, architecture="m02_xgboost", version="1.0.0", artifact_refs=(ref,),
            ordered_feature_schema=tuple(names), universe=(PAIR,),
            runtime_requirements={"xgboost": "2", "feature_set": feature_set},
        )
    )


def _pipeline(model_refs: list[ArtifactRef], params: dict, *, ensemble: bool = False) -> PipelineManifest:
    nodes = [
        PipelineNode(node_id="ds_1", kind="dataset_input", output_port="MarketObservation"),
        PipelineNode(node_id="feats", kind="indicators_features", output_port="FeatureFrame"),
        PipelineNode(node_id="C02", kind="ta", output_port="DecisionProposal"),
        PipelineNode(node_id="gate", kind="gate_veto", output_port="SignalIntent"),
        PipelineNode(node_id="sizing", kind="sizing", output_port="SignalIntent"),
        PipelineNode(node_id="exits", kind="exits", output_port="SignalIntent"),
    ]
    edges = [
        _edge("ds_1", "MarketObservation", "feats", "MarketObservation"),
        _edge("ds_1", "MarketObservation", "C02", "MarketObservation"),
        _edge("C02", "DecisionProposal", "gate", "DecisionProposal"),
        _edge("gate", "SignalIntent", "sizing", "SignalIntent"),
        _edge("sizing", "SignalIntent", "exits", "SignalIntent"),
    ]
    for ref in model_refs:
        nodes.append(PipelineNode(node_id=ref.id, kind="ml", output_port="ProbabilityVector"))
        edges.append(_edge("feats", "FeatureFrame", ref.id, "FeatureFrame"))
    if ensemble:
        nodes.append(PipelineNode(node_id="ens", kind="ensemble", output_port="ProbabilityVector"))
        edges += [_edge(ref.id, "ProbabilityVector", "ens", "ProbabilityVector") for ref in model_refs]
        edges.append(_edge("ens", "ProbabilityVector", "gate", "ProbabilityVector"))
    else:
        edges.append(_edge(model_refs[0].id, "ProbabilityVector", "gate", "ProbabilityVector"))
    strategy_ref = ArtifactRef(kind="strategy_manifest", id="C02", version="1.0.0", sha256="0" * 64)
    return PipelineManifest(
        pipeline_id="pipe_mixed", version="1.0.0", nodes=tuple(nodes), edges=tuple(edges),
        component_refs=(strategy_ref, *model_refs), dataset_timeframe_constraints={PAIR: ("1h",)},
        ensemble_parameters=params, sizing_policy_ref=_policy("sizing_policy"),
        exit_policy_ref=_policy("exit_policy"), risk_policy_ref=_policy("risk_policy"),
        cost_policy_ref=_policy("cost_policy"), execution_policy_ref=_policy("execution_policy"),
    )


def _plan_with(names: tuple[str, ...]):
    from indodax_lab.contracts.workbench import RuntimePlan, verify_runtime_plan

    base = _plan().plan
    return verify_runtime_plan(RuntimePlan(**{**base.model_dump(), "ordered_feature_names": names}))


def test_a_legacy_feature_xgboost_model_gates_with_its_own_features_and_window(tmp_path) -> None:
    registry = ModelRegistry(tmp_path / "models")
    ref = _xgb_model(tmp_path, registry)
    plan = _plan_with(("ema_fast", "ema_slow", "atr_14", *LEGACY_FEATURES))
    runtime = CandidateRuntime.load_plan(
        plan, pipeline=_pipeline([ref], {"veto_threshold": 0.01}),
        strategy_resolver=_always_buy_strategy, models=registry,
    )
    assert runtime.required_window == LEGACY_WINDOW

    bars = _series(LEGACY_WINDOW + 30)
    intents, audit = runtime.evaluate_with_audit(
        _event(len(bars) - 1, bars[-1]), _state(plan, bars[:-1], window=LEGACY_WINDOW)
    )
    assert audit[0].passed and len(_entries(intents)) == 1

    frame = pd.DataFrame(
        {
            "high": [float(b.high) for b in bars][-LEGACY_WINDOW:],
            "low": [float(b.low) for b in bars][-LEGACY_WINDOW:],
            "close": [float(b.close) for b in bars][-LEGACY_WINDOW:],
            "base_volume": [float(b.base_volume) for b in bars][-LEGACY_WINDOW:],
        }
    )
    row = compute_legacy_features(frame).iloc[[-1]][list(LEGACY_FEATURES)]
    expected = registry.load_verified(ref)._bundle.predict_proba(row)[0]  # noqa: SLF001
    assert audit[0].probability == pytest.approx(expected, abs=1e-12)

    short = _series(LEGACY_MIN_BARS - 5)
    _, audit = runtime.evaluate_with_audit(
        _event(len(short) - 1, short[-1]), _state(plan, short[:-1], window=LEGACY_WINDOW)
    )
    assert audit[0].reason == "MODEL_FEATURES_WARMUP"


def test_a_tabular_and_a_legacy_model_vote_together_on_their_own_features(tmp_path) -> None:
    registry, m01 = _model(tmp_path)
    m02 = _xgb_model(tmp_path, registry)
    names = ("ema_fast", "ema_slow", "atr_14", *FEATURES, *LEGACY_FEATURES)
    plan = _plan_with(tuple(dict.fromkeys(names)))
    params = {
        "mode": "soft_vote", "inputs": [m01.id, m02.id],
        "weights": {m01.id: 0.5, m02.id: 0.5}, "threshold": 0.01,
    }
    runtime = CandidateRuntime.load_plan(
        plan, pipeline=_pipeline([m01, m02], params, ensemble=True),
        strategy_resolver=_always_buy_strategy, models=registry,
    )
    assert runtime.required_window == LEGACY_WINDOW
    bars = _series(LEGACY_WINDOW + 10)
    _, audit = runtime.evaluate_with_audit(
        _event(len(bars) - 1, bars[-1]), _state(plan, bars[:-1], window=LEGACY_WINDOW)
    )
    assert audit[0].passed
    members = {model_id: p for model_id, _version, p in audit[0].models}
    assert set(members) == {m01.id, m02.id}
    assert audit[0].probability == pytest.approx(sum(members.values()) / 2)


def test_an_unsupported_feature_set_is_listed_as_not_runnable_and_blocks_loading(tmp_path) -> None:
    registry = ModelRegistry(tmp_path / "models")
    ref = _xgb_model(tmp_path, registry, feature_set="made_up_features_v9", model_id="M02_odd")
    entry = next(e for e in registry.list_models() if e.model_id == "M02_odd")
    assert entry.registered and not entry.runtime_eligible
    assert "FEATURE_SET_UNSUPPORTED" in entry.reason
    with pytest.raises(RuntimeBlockedError, match="FEATURE_SET_UNSUPPORTED"):
        registry.load_verified(ref)


def test_a_model_whose_features_the_legacy_set_cannot_make_is_refused_at_load(tmp_path) -> None:
    registry = ModelRegistry(tmp_path / "models")
    rng = np.random.default_rng(1)
    names = ["not_a_legacy_feature", "log_ret_1"]
    x = rng.normal(size=(200, 2))
    booster = xgb.train(
        {"objective": "binary:logistic", "nthread": 1},
        xgb.DMatrix(x.astype(np.float32), label=(x[:, 0] > 0).astype(int)),
        num_boost_round=5,
    )
    data = build_xgboost_bundle(
        model_id="M02_bad_names", version="1.0.0", feature_names=names, feature_set=LEGACY,
        ubj_bytes=bytes(booster.save_raw(raw_format="ubj")),
        feature_means={n: 0.0 for n in names}, feature_stds={n: 1.0 for n in names},
        calibration={"method": "platt", "a": 1.0, "b": 0.0}, parity_rows=x[:3].tolist(),
        provenance={},
    )
    ref = registry.put_bytes(data, kind="model", artifact_id="M02_bad_names_bundle", version="1.0.0")
    mref = registry.register(
        ModelManifest(
            model_id="M02_bad_names", architecture="m02_xgboost", version="1.0.0",
            artifact_refs=(ref,), ordered_feature_schema=tuple(names), universe=(PAIR,),
            runtime_requirements={"xgboost": "2", "feature_set": LEGACY},
        )
    )
    plan = _plan_with(("ema_fast", "ema_slow", "atr_14", *names))
    with pytest.raises(CandidateRuntimeError, match="RUNTIME_MODEL_FEATURE_UNAVAILABLE"):
        CandidateRuntime.load_plan(
            plan, pipeline=_pipeline([mref], {"veto_threshold": 0.5}),
            strategy_resolver=_always_buy_strategy, models=registry,
        )
    assert OrderSide.BUY  # keep the import used


def test_a_quantile_risk_model_is_refused_as_a_veto_input_and_an_anomaly_gate_is_accepted(tmp_path) -> None:
    from sklearn.ensemble import GradientBoostingRegressor, IsolationForest

    from indodax_lab.models.tree_export import export_gbr_quantile, export_isolation_forest

    registry = ModelRegistry(tmp_path / "models")
    rng = np.random.default_rng(6)
    names = list(FEATURES)
    x = rng.normal(size=(300, len(names)))
    y = x[:, 0] * 0.01 + rng.normal(scale=0.01, size=300)
    lo = GradientBoostingRegressor(loss="quantile", alpha=0.1, n_estimators=10, max_depth=2, random_state=1).fit(x, y)
    hi = GradientBoostingRegressor(loss="quantile", alpha=0.9, n_estimators=10, max_depth=2, random_state=1).fit(x, y)
    forest = IsolationForest(n_estimators=20, random_state=2).fit(x)
    threshold = float(np.percentile(-forest.score_samples(x), 99.9))
    bundles = {
        ("M04_gate", "m04_quantile_risk"): export_gbr_quantile(
            lo, hi, model_id="M04_gate", version="1.0.0", feature_names=names,
            feature_set="tabular_bar_v1", parity_rows=x[:4].tolist(), provenance={},
        ),
        ("M06_gate", "m06_anomaly_gate"): export_isolation_forest(
            forest, threshold=threshold, model_id="M06_gate", version="1.0.0", feature_names=names,
            feature_set="tabular_bar_v1", parity_rows=x[:4].tolist(), provenance={},
        ),
    }
    refs = {}
    for (model_id, arch), data in bundles.items():
        bundle_ref = registry.put_bytes(data, kind="model", artifact_id=f"{model_id}_bundle", version="1.0.0")
        refs[model_id] = registry.register(
            ModelManifest(
                model_id=model_id, architecture=arch, version="1.0.0", artifact_refs=(bundle_ref,),
                ordered_feature_schema=tuple(names), universe=(PAIR,),
                runtime_requirements={"feature_set": "tabular_bar_v1"},
            )
        )
    plan = _plan()
    with pytest.raises(CandidateRuntimeError, match="RUNTIME_MODEL_NOT_A_VETO_INPUT"):
        CandidateRuntime.load_plan(
            plan, pipeline=_pipeline([refs["M04_gate"]], {"veto_threshold": 0.5}),
            strategy_resolver=_always_buy_strategy, models=registry,
        )
    runtime = CandidateRuntime.load_plan(
        plan, pipeline=_pipeline([refs["M06_gate"]], {"veto_threshold": 0.5}),
        strategy_resolver=_always_buy_strategy, models=registry,
    )
    bars = _series(420)
    intents, audit = runtime.evaluate_with_audit(_event(len(bars) - 1, bars[-1]), _state(plan, bars[:-1]))
    assert audit[0].probability in (0.0, 1.0) and audit[0].passed == (audit[0].probability == 1.0)
    assert len(_entries(intents)) == int(audit[0].passed)


def _onnx_model(registry: ModelRegistry, *, sequence: int, model_id: str = "D03_gate"):
    torch = pytest.importorskip("torch")
    pytest.importorskip("onnx")
    pytest.importorskip("onnxruntime")
    from indodax_lab.models.dl.d03_resnet_lstm import ResNetLSTMConfig, ResNetLSTMModel
    from indodax_lab.models.onnx_export import export_torch_module

    torch.manual_seed(2)
    names = list(FEATURES)
    module = ResNetLSTMModel(ResNetLSTMConfig(input_dim=len(names), conv_channels=(6, 6), lstm_hidden_dim=6))
    rng = np.random.default_rng(5)
    windows = rng.normal(size=(6, sequence, len(names)))
    data = export_torch_module(
        module, model_id=model_id, version="1.0.0", architecture="d03_resnet_lstm", feature_names=names,
        feature_set="tabular_bar_v1", sequence_length=sequence,
        feature_means={n: 0.0 for n in names}, feature_stds={n: 1.0 for n in names},
        calibration={"a": 1.0, "b": 0.0}, parity_windows=windows, source_sha256="ef" * 32,
    )
    ref = registry.put_bytes(data, kind="model", artifact_id=f"{model_id}_bundle", version="1.0.0")
    return registry.register(
        ModelManifest(
            model_id=model_id, architecture="d03_resnet_lstm", version="1.0.0", artifact_refs=(ref,),
            ordered_feature_schema=tuple(names), universe=(PAIR,),
            runtime_requirements={"onnxruntime": "1", "feature_set": "tabular_bar_v1"},
        )
    )


def test_a_sequence_model_reads_the_last_rows_of_its_feature_history(tmp_path) -> None:
    from indodax_lab.features.builder import build_feature_frame
    from indodax_lab.runtime.feature_providers import _ohlcv
    from indodax_lab.runtime.model_gate import default_feature_registry

    registry = ModelRegistry(tmp_path / "models")
    ref = _onnx_model(registry, sequence=8)
    plan = _plan_with(("ema_fast", "ema_slow", "atr_14", *FEATURES))
    runtime = CandidateRuntime.load_plan(
        plan, pipeline=_pipeline([ref], {"veto_threshold": 0.01}),
        strategy_resolver=_always_buy_strategy, models=registry,
    )
    bars = _series(430)
    intents, audit = runtime.evaluate_with_audit(_event(len(bars) - 1, bars[-1]), _state(plan, bars[:-1]))
    assert len(_entries(intents)) == int(audit[0].passed)

    frame = build_feature_frame(_ohlcv(bars), registry=default_feature_registry(), dataset_snapshot_id="x")
    window = frame[list(FEATURES)].iloc[-8:].to_numpy(dtype=float)
    expected = registry.load_verified(ref)._bundle.predict_windows(window[np.newaxis])[0]  # noqa: SLF001
    assert audit[0].probability == pytest.approx(expected, abs=1e-6)

    # Too little history for eight valid rows: a named warmup, no entry.
    short = _series(55)
    _, audit = runtime.evaluate_with_audit(_event(len(short) - 1, short[-1]), _state(plan, short[:-1]))
    assert audit[0].reason == "MODEL_FEATURES_WARMUP"


def test_a_model_slower_than_the_inference_budget_is_refused(tmp_path, monkeypatch) -> None:
    from indodax_lab.runtime import model_gate

    registry = ModelRegistry(tmp_path / "models")
    ref = _onnx_model(registry, sequence=4, model_id="D03_slow")
    monkeypatch.setattr(model_gate, "INFERENCE_BUDGET_MS", 1e-9)
    plan = _plan_with(("ema_fast", "ema_slow", "atr_14", *FEATURES))
    with pytest.raises(CandidateRuntimeError, match="RUNTIME_MODEL_OVER_BUDGET"):
        CandidateRuntime.load_plan(
            plan, pipeline=_pipeline([ref], {"veto_threshold": 0.01}),
            strategy_resolver=_always_buy_strategy, models=registry,
        )
