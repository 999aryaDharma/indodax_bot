"""Train and register the first governed model (M01 logistic) from the real local candles.

Per pair (BTC/IDR, ETH/IDR and SOL/IDR, 1h; SOL is resampled from its 5m candles, which start in
November 2021, so its training window is shorter):
  * features: the versioned `tabular_bar_v1` registry, built causally from closed bars;
  * label: 1 when the next-24h close beats the entry by more than a taker round trip (fees from the
    evidence-verified current Indodax schedule), else 0 -- the label alone looks forward;
  * split: train 2021-2023, holdout/calibration 2024 (inside the training job), and 2025 is NEVER
    shown to the trainer; it is scored afterwards and written to the report as sealed OOS evidence;
  * output: a `portable_bundle_json_v2` model registered in the Research ModelRegistry;
  * also registered: an M06 anomaly gate per pair (`tree_ensemble_json_v1`, unsupervised, same
    training window), an M03 regime gate (random forest on a stated forward-return regime label), an M05 meta-label filter for C02 entries (`tree_ensemble_json_v1`, trained on
    C02's own trade outcomes) and the converted M02 v2 XGBoost artifacts (`xgboost_ubj_v1`).

    python scripts/train_first_models.py --state-root .local-app/research [--pairs sol_idr] [--dl]
"""

from __future__ import annotations

import argparse
import functools
import json
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from indodax_lab.data.checksums import sha256_bytes  # noqa: E402,F401
from indodax_lab.features.builder import build_feature_frame  # noqa: E402
from indodax_lab.features.registry import load_feature_registry  # noqa: E402
from indodax_lab.models.m01_logistic import M01Config  # noqa: E402
from indodax_lab.models.registry import FeatureFrame, ModelRegistry  # noqa: E402
from indodax_lab.models.training_service import TrainingConfig, TrainingService  # noqa: E402
from indodax_lab.orchestration.queue import SqliteJobQueue  # noqa: E402
from indodax_lab.web.fee_rates import resolve_fee_rates  # noqa: E402

HORIZON_BARS = 24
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
PAIR_ROOTS = {
    "btc_idr": "lab-data-fetch2", "eth_idr": "lab-data-fetch2", "sol_idr": "lab-data-5m-sol",
}
RESAMPLED_FROM_5M = ("sol_idr",)  # no stored 1h candles
TRAIN_END = pd.Timestamp("2024-01-01", tz="UTC")
HOLDOUT_END = pd.Timestamp("2025-01-01", tz="UTC")


@functools.cache
def _stored_bars(pair: str) -> pd.DataFrame:
    stored = "5m" if pair in RESAMPLED_FROM_5M else "1h"
    base = (
        ROOT
        / PAIR_ROOTS[pair]
        / "bronze"
        / "dataset=candles"
        / "schema=v1"
        / f"interval={stored}"
        / f"pair={pair}"
    )
    frames = [pd.read_parquet(path) for path in sorted(base.rglob("*.parquet"))]
    bars = (
        pd.concat(frames, ignore_index=True).drop_duplicates("open_time").sort_values("open_time")
    )
    if stored == "1h":
        return bars
    from indodax_lab.data.resample import resample_candles

    # Closed 5m bars only, and only complete hours come back: every derived hour is closed too.
    hourly = resample_candles(bars[bars["is_closed"]], "1h").frame
    return hourly.assign(pair=pair, interval="1h", is_closed=True)


def load_bars(pair: str) -> pd.DataFrame:
    bars = _stored_bars(pair).copy()
    for column in ("open", "high", "low", "close", "base_volume"):
        bars[column] = bars[column].astype(float)
    return bars.reset_index(drop=True)


def build_dataset(pair: str, round_trip_cost: float) -> tuple[pd.DataFrame, np.ndarray, pd.Series]:
    bars = load_bars(pair)
    registry = load_feature_registry(ROOT / "configs" / "features" / "tabular_bar_v1.yaml")
    frame = build_feature_frame(bars, registry=registry, dataset_snapshot_id=f"local-{pair}-1h")
    frame = frame.sort_values(
        "decision_ts" if "decision_ts" in frame else frame.columns[0]
    ).reset_index(drop=True)
    stamp = pd.to_datetime(frame["decision_ts"], utc=True) if "decision_ts" in frame else None
    if stamp is None:
        raise SystemExit("feature frame carries no decision_ts column")
    close = bars.set_index(pd.to_datetime(bars["close_time"], utc=True))["close"]
    entry = close.reindex(stamp).to_numpy()
    future = close.shift(-HORIZON_BARS).reindex(stamp).to_numpy()
    label = np.where(np.isfinite(future) & ((future / entry - 1.0) > round_trip_cost), 1, 0)
    valid = np.isfinite(future) & frame[list(FEATURES)].notna().all(axis=1).to_numpy()
    return (
        frame.loc[valid].reset_index(drop=True),
        label[valid],
        stamp[valid].reset_index(drop=True),
    )


def train_pair(pair: str, state_root: Path, round_trip_cost: float) -> dict:
    features, labels, stamp = build_dataset(pair, round_trip_cost)
    train_mask = (stamp < TRAIN_END).to_numpy()
    hold_mask = ((stamp >= TRAIN_END) & (stamp < HOLDOUT_END)).to_numpy()
    sealed_mask = (stamp >= HOLDOUT_END).to_numpy()
    matrix = features[list(FEATURES)].to_numpy(dtype=float)
    rows = matrix[train_mask | hold_mask]
    document = {
        "schema_version": "v1",
        "feature_names": list(FEATURES),
        "rows": rows.tolist(),
        "labels": [int(value) for value in labels[train_mask | hold_mask]],
        "train_end": int(train_mask.sum()),
    }
    registry = ModelRegistry(state_root / "models")
    dataset_ref = registry.put_bytes(
        json.dumps(document, separators=(",", ":")).encode(),
        kind="dataset",
        artifact_id=f"train_{pair}_1h",
        version="1",
    )
    queue = SqliteJobQueue(state_root / "train_queue.sqlite")
    service = TrainingService(registry, queue, worker_id="first-launch-trainer")
    config = TrainingConfig(
        model_id=f"M01_{pair}",
        version="1.0.0",
        ordered_feature_schema=FEATURES,
        universe=(pair,),
        trainer=M01Config(seed=42, max_iter=1000),
    )
    job = service.create(config, (dataset_ref,))
    model_ref = service.run(job.job_id)
    predictor = registry.load_verified(model_ref)
    sealed = FeatureFrame(
        feature_names=FEATURES, rows=tuple(tuple(row) for row in matrix[sealed_mask])
    )
    probabilities = np.array(predictor.predict_proba(sealed).probabilities, dtype=float)
    sealed_labels = labels[sealed_mask]
    order = np.argsort(-probabilities)
    pos = sealed_labels.sum()
    ranks = np.empty(len(order))
    ranks[order[::-1]] = np.arange(1, len(order) + 1)
    auc = (
        float(
            (ranks[sealed_labels == 1].sum() - pos * (pos + 1) / 2)
            / (pos * (len(sealed_labels) - pos))
        )
        if 0 < pos < len(sealed_labels)
        else None
    )
    return {
        "pair": pair,
        "model": f"{model_ref.id} {model_ref.version}",
        "model_sha256": model_ref.sha256,
        "train_rows": int(train_mask.sum()),
        "holdout_rows": int(hold_mask.sum()),
        "sealed_2025_rows": int(sealed_mask.sum()),
        "sealed_2025_positive_rate": float(sealed_labels.mean()),
        "sealed_2025_auc": auc,
    }


ANOMALY_FEATURES = ("atr_pct_14_1h", "bb_width_20_1h", "volume_z_20_1h", "log_ret_1_1h")


def train_anomaly_gate(pair: str, state_root: Path, round_trip_cost: float) -> dict:
    """M06: unsupervised isolation forest on volatility/volume features, 2021-2023 only.

    It carries no direction and no label; as a veto it removes entries taken in unusual conditions.
    The 2025 share it flags is reported as information, not as evidence of value.
    """
    from indodax_lab.contracts.workbench import ModelManifest
    from indodax_lab.models.m06_anomaly_gate import M06AnomalyGate, M06Config

    features, _labels, stamp = build_dataset(pair, round_trip_cost)
    train_mask = (stamp < TRAIN_END).to_numpy()
    sealed_mask = (stamp >= HOLDOUT_END).to_numpy()
    matrix = features[list(ANOMALY_FEATURES)]
    gate = M06AnomalyGate(M06Config(model_id=f"M06_{pair}", version="1.0.0", n_estimators=100, seed=42))
    gate.train(matrix[train_mask].reset_index(drop=True), list(ANOMALY_FEATURES))
    parity = matrix[sealed_mask].iloc[:16].to_numpy(dtype=float).tolist()
    data = gate.export_portable(
        feature_set="tabular_bar_v1",
        parity_rows=parity,
        provenance={"train_window": "2021-01-01/2024-01-01", "pair": pair, "unsupervised": True},
    )
    registry = ModelRegistry(state_root / "models")
    bundle_ref = registry.put_bytes(
        data, kind="model", artifact_id=f"M06_{pair}_bundle", version="1.0.0"
    )
    ref = registry.register(
        ModelManifest(
            model_id=f"M06_{pair}",
            architecture="m06_anomaly_gate",
            version="1.0.0",
            artifact_refs=(bundle_ref,),
            ordered_feature_schema=ANOMALY_FEATURES,
            universe=(pair,),
            runtime_requirements={"feature_set": "tabular_bar_v1"},
        )
    )
    flagged = float(np.mean(gate.score(matrix[sealed_mask]) > gate.threshold))
    return {
        "pair": pair,
        "model": f"{ref.id} {ref.version}",
        "model_sha256": ref.sha256,
        "train_rows": int(train_mask.sum()),
        "sealed_2025_flagged_share": flagged,
    }


def train_regime_gate(pair: str, state_root: Path, round_trip_cost: float) -> dict:
    """M03: random-forest regime gate; the veto score is P(BULL) of a forward-return regime label.

    The label definition is `labels/forward_regime.py` (the repo has no governed regime label, so
    that definition is stated and recorded in the bundle). Train 2021-2023, 2025 scored once and
    never shown to the trainer.
    """
    from indodax_lab.contracts.workbench import ModelManifest
    from indodax_lab.labels.forward_regime import BULL, forward_regime_labels
    from indodax_lab.models.m03_rf_regime import M03Config, M03RFRegimeTrainer

    features, _binary, stamp = build_dataset(pair, round_trip_cost)
    bars = load_bars(pair)
    close = bars.set_index(pd.to_datetime(bars["close_time"], utc=True))["close"]
    full = forward_regime_labels(close.to_numpy(), horizon=HORIZON_BARS, band=round_trip_cost)
    labels = pd.Series(full, index=close.index).reindex(stamp).to_numpy()
    keep = labels >= 0
    features = features.loc[keep].reset_index(drop=True)
    stamp = stamp[keep].reset_index(drop=True)
    labels = labels[keep]
    # Purge: a training row's label reads closes up to HORIZON_BARS later, so none may cross into 2024.
    train_mask = (stamp < TRAIN_END - pd.Timedelta(hours=HORIZON_BARS)).to_numpy()
    sealed_mask = (stamp >= HOLDOUT_END).to_numpy()
    matrix = features[list(FEATURES)]
    trainer = M03RFRegimeTrainer(
        M03Config(
            model_id=f"M03_{pair}", version="1.0.0", n_estimators=100, max_depth=6,
            min_samples_leaf=20, seed=42,
        )
    )
    trainer.train(matrix[train_mask].reset_index(drop=True), pd.Series(labels[train_mask]), list(FEATURES))
    parity = matrix[sealed_mask].iloc[:16].to_numpy(dtype=float).tolist()
    data = trainer.export_portable(
        feature_set="tabular_bar_v1",
        positive_classes=[BULL],
        parity_rows=parity,
        provenance={
            "label": (
                f"forward {HORIZON_BARS}-bar return vs the round-trip cost band "
                f"({round_trip_cost:.5f}): 2 bull, 0 bear, 1 sideways"
            ),
            "train_window": "2021-01-01/2024-01-01",
            "pair": pair,
        },
    )
    registry = ModelRegistry(state_root / "models")
    bundle_ref = registry.put_bytes(data, kind="model", artifact_id=f"M03_{pair}_bundle", version="1.0.0")
    ref = registry.register(
        ModelManifest(
            model_id=f"M03_{pair}", architecture="m03_rf_regime", version="1.0.0",
            artifact_refs=(bundle_ref,), ordered_feature_schema=tuple(FEATURES), universe=(pair,),
            runtime_requirements={"feature_set": "tabular_bar_v1"},
        )
    )
    proba = trainer.predict_regime_proba(matrix[sealed_mask])
    p_bull = proba[:, list(trainer.bundle.classes_).index(BULL)]
    is_bull = (labels[sealed_mask] == BULL).astype(int)
    order = np.argsort(-p_bull)
    ranks = np.empty(len(order))
    ranks[order[::-1]] = np.arange(1, len(order) + 1)
    pos = is_bull.sum()
    auc = (
        float((ranks[is_bull == 1].sum() - pos * (pos + 1) / 2) / (pos * (len(is_bull) - pos)))
        if 0 < pos < len(is_bull)
        else None
    )
    return {
        "pair": pair, "model": f"{ref.id} {ref.version}", "model_sha256": ref.sha256,
        "train_rows": int(train_mask.sum()), "sealed_2025_rows": int(sealed_mask.sum()),
        "sealed_2025_bull_rate": float(is_bull.mean()), "sealed_2025_bull_auc": auc,
    }


def train_meta_label(pair: str, state_root: Path, round_trip_cost: float) -> dict:
    """M05: TAKE/SKIP filter for C02 entries, trained on what C02's own trades did (2021-2023).

    The trades come from `labels/base_trades.py` (C02's rule, its ATR stop, a 24 h wall-clock
    horizon: label semantics C02_META_LABEL_VERSION 1.1.0, trades across a data hole excluded,
    net of cost). 2024 is the holdout, 2025 is scored once afterwards and never shown to the
    trainer. The report compares the base and the filtered trades on the identical sealed candidates.
    """
    from indodax_lab.contracts.workbench import ModelManifest
    from indodax_lab.labels.base_trades import C02_META_LABEL_VERSION, c02_meta_samples
    from indodax_lab.models.m05_meta_label import M05Config, M05MetaLabelTrainer
    from indodax_lab.strategies.c02 import load_c02_specification

    bars = load_bars(pair)
    registry_yaml = load_feature_registry(ROOT / "configs" / "features" / "tabular_bar_v1.yaml")
    frame = build_feature_frame(bars, registry=registry_yaml, dataset_snapshot_id=f"local-{pair}-1h")
    atr_multiplier = float(load_c02_specification(ROOT / "configs" / "strategies" / "C02_v1.yaml").parameters.get("atr_multiplier", 1.5))
    samples = c02_meta_samples(
        # GAP C2: a wall-clock horizon (1.1.0), never a bar count that drifts across holes.
        bars, frame, list(FEATURES), atr_multiplier=atr_multiplier,
        horizon=timedelta(hours=HORIZON_BARS),
        round_trip_cost=round_trip_cost,
    )
    # Train on trades that were fully resolved before 2024; hold out 2024; seal 2025.
    train = [s for s in samples if s.exit_time < TRAIN_END.to_pydatetime()]
    hold = [s for s in samples if TRAIN_END.to_pydatetime() <= s.entry_time < HOLDOUT_END.to_pydatetime()]
    sealed = [s for s in samples if s.entry_time >= HOLDOUT_END.to_pydatetime()]
    if len(train) < 100 or not sealed:
        return {"pair": pair, "skipped": f"too few trades (train {len(train)}, sealed {len(sealed)})"}
    trainer = M05MetaLabelTrainer(
        M05Config(model_id=f"M05_{pair}", version="1.1.0", take_threshold=0.5, n_estimators=100, max_depth=4, seed=42)
    )
    trainer.train(train)
    names = trainer.bundle.feature_names  # the trainer sorts them; the manifest must match
    parity = [[s.features[n] for n in names] for s in sealed[:16]]
    data = trainer.export_portable(
        feature_set="tabular_bar_v1",
        parity_rows=parity,
        provenance={
            "base_strategy": "C02", "train_trades": len(train), "horizon_hours": HORIZON_BARS,
            "label_version": C02_META_LABEL_VERSION,
            "label": "net return of the C02 trade (ATR stop, 24 h horizon) > 0",
            "train_window": "exit before 2024-01-01",
        },
    )
    registry = ModelRegistry(state_root / "models")
    bundle_ref = registry.put_bytes(data, kind="model", artifact_id=f"M05_{pair}_bundle", version="1.1.0")
    ref = registry.register(
        ModelManifest(
            model_id=f"M05_{pair}", architecture="m05_meta_label", version="1.1.0",
            artifact_refs=(bundle_ref,), ordered_feature_schema=tuple(names), universe=(pair,),
            runtime_requirements={"feature_set": "tabular_bar_v1", "base_strategy": "C02"},
        )
    )
    probabilities = trainer.predict_take_proba(sealed)
    labels = np.array([s.label for s in sealed])
    order = np.argsort(-probabilities)
    ranks = np.empty(len(order))
    ranks[order[::-1]] = np.arange(1, len(order) + 1)
    pos = labels.sum()
    auc = (
        float((ranks[labels == 1].sum() - pos * (pos + 1) / 2) / (pos * (len(labels) - pos)))
        if 0 < pos < len(labels)
        else None
    )
    report = trainer.compare_base_vs_filtered(sealed)
    return {
        "pair": pair, "model": f"{ref.id} {ref.version}", "model_sha256": ref.sha256,
        "train_trades": len(train), "holdout_trades": len(hold), "sealed_2025_trades": len(sealed),
        "sealed_2025_auc": auc, "sealed_2025_base_vs_filtered": report.model_dump(),
    }


DL_SEQUENCE = 24
DL_FEATURES = FEATURES


def train_deep_model(pair: str, state_root: Path, round_trip_cost: float) -> dict:
    """D03 ResNet-LSTM trained with the repo's own trainer, converted to ONNX and registered.

    Train 2021-2023 (early stopping and Platt calibration on 2024), 2025 sealed. Windows of 24
    contiguous hourly rows; scaling from the training rows only. Opt-in (`--dl`): it takes minutes.
    """
    from indodax_lab.contracts.workbench import ModelManifest
    from indodax_lab.models.calibration import HeldOutCalibrator
    from indodax_lab.models.dl.d03_resnet_lstm import ResNetLSTMConfig, ResNetLSTMTrainer
    from indodax_lab.models.onnx_export import export_torch_module, state_dict_sha256

    features, labels, stamp = build_dataset(pair, round_trip_cost)
    matrix = features[list(DL_FEATURES)].to_numpy(dtype=float)
    hours = ((stamp - stamp.iloc[0]).dt.total_seconds() // 3600).to_numpy()
    index = [
        i
        for i in range(DL_SEQUENCE - 1, len(matrix))
        if hours[i] - hours[i - DL_SEQUENCE + 1] == DL_SEQUENCE - 1  # no gap inside the window
    ]
    windows = np.stack([matrix[i - DL_SEQUENCE + 1 : i + 1] for i in index])
    y = labels[index].astype(float)
    when = stamp.iloc[index].reset_index(drop=True)
    train = (when < TRAIN_END).to_numpy()
    hold = ((when >= TRAIN_END) & (when < HOLDOUT_END)).to_numpy()
    sealed = (when >= HOLDOUT_END).to_numpy()
    mean = windows[train].reshape(-1, len(DL_FEATURES)).mean(axis=0)
    std = windows[train].reshape(-1, len(DL_FEATURES)).std(axis=0)
    std = np.where(std > 0, std, 1.0)

    def scaled(rows: np.ndarray) -> np.ndarray:
        return ((rows - mean) / std).astype(np.float32)

    trainer = ResNetLSTMTrainer(
        ResNetLSTMConfig(
            model_id=f"D03_{pair}", input_dim=len(DL_FEATURES), conv_channels=(16, 16),
            lstm_hidden_dim=16, batch_size=128, max_epochs=30, patience=5, seed=42,
        )
    )
    ones = lambda rows: np.ones(rows.shape[:2], dtype=bool)  # noqa: E731
    trainer.fit(
        scaled(windows[train]), ones(windows[train]), y[train],
        scaled(windows[hold]), ones(windows[hold]), y[hold],
    )
    import torch

    module = trainer._model.eval()  # noqa: SLF001
    with torch.no_grad():
        hold_logits = module(torch.from_numpy(scaled(windows[hold]))).numpy().astype(float)
    cal = HeldOutCalibrator().fit(
        heldout_scores=hold_logits, heldout_labels=y[hold].astype(int), segment_type="inner_heldout"
    )
    names = list(DL_FEATURES)
    data = export_torch_module(
        module,
        model_id=f"D03_{pair}", version="1.0.0", architecture="d03_resnet_lstm",
        feature_names=names, feature_set="tabular_bar_v1", sequence_length=DL_SEQUENCE,
        feature_means=dict(zip(names, map(float, mean), strict=True)),
        feature_stds=dict(zip(names, map(float, std), strict=True)),
        calibration={"a": float(cal.a), "b": float(cal.b)},
        parity_windows=windows[sealed][:12], source_sha256=state_dict_sha256(module),
    )
    registry = ModelRegistry(state_root / "models")
    bundle_ref = registry.put_bytes(data, kind="model", artifact_id=f"D03_{pair}_bundle", version="1.0.0")
    ref = registry.register(
        ModelManifest(
            model_id=f"D03_{pair}", architecture="d03_resnet_lstm", version="1.0.0",
            artifact_refs=(bundle_ref,), ordered_feature_schema=tuple(names), universe=(pair,),
            runtime_requirements={"onnxruntime": "1", "feature_set": "tabular_bar_v1"},
        )
    )
    predictor = registry.load_verified(ref)
    probabilities = predictor._bundle.predict_windows(windows[sealed])  # noqa: SLF001
    sealed_y = y[sealed]
    order = np.argsort(-probabilities)
    ranks = np.empty(len(order))
    ranks[order[::-1]] = np.arange(1, len(order) + 1)
    pos = sealed_y.sum()
    auc = float((ranks[sealed_y == 1].sum() - pos * (pos + 1) / 2) / (pos * (len(sealed_y) - pos)))
    return {
        "pair": pair, "model": f"{ref.id} {ref.version}", "model_sha256": ref.sha256,
        "train_windows": int(train.sum()), "sealed_2025_windows": int(sealed.sum()),
        "sealed_2025_auc": auc, "onnx_latency_ms": predictor.latency_ms,
    }


def register_legacy_xgboost(state_root: Path) -> dict:
    """M02 v2: the trained XGBoost artifacts, converted (not retrained) and parity-checked."""
    from indodax_lab.models.legacy_import import register_m02
    from indodax_lab.runtime.feature_providers import LEGACY_FEATURES, compute_legacy_features

    registry = ModelRegistry(state_root / "models")
    out: dict = {}
    for pair in ("btc_idr", "eth_idr", "sol_idr"):
        try:
            real_rows = None
            # SOL's M02 is already registered without real rows; adding them would change its hash.
            if pair in PAIR_ROOTS and pair not in RESAMPLED_FROM_5M:
                bars = load_bars(pair)
                frame = compute_legacy_features(bars.iloc[-400:].copy())
                real_rows = frame[list(LEGACY_FEATURES)].iloc[-16:].to_numpy(dtype=float).tolist()
            ref = register_m02(registry, ROOT / "models" / "artifacts", pair, real_rows=real_rows)
            out[pair] = f"{ref.id} {ref.version} {ref.sha256[:12]}"
        except Exception as exc:  # report the reason, keep going: one pair must not hide the others
            out[pair] = f"NOT_REGISTERED: {type(exc).__name__}: {exc}"
    return out


def ensure_extra_models(state_root: Path) -> dict:
    """Idempotent top-up for a root that already has M01: add the M06 gates and converted M02s."""
    fees = resolve_fee_rates(ROOT / "configs" / "costs" / "indodax_idr_v1.yaml")
    if "blocked" in fees:
        return {"blocked": fees["blocked"]}
    cost = float(fees["buy_rate"]) + float(fees["sell_rate"])
    have = {e.model_id for e in ModelRegistry(state_root / "models").list_models() if e.registered}
    out: dict = {}
    for pair in PAIR_ROOTS:
        if f"M06_{pair}" not in have:
            out[f"M06_{pair}"] = train_anomaly_gate(pair, state_root, cost)["model"]
    for pair in PAIR_ROOTS:
        if f"M03_{pair}" not in have:
            out[f"M03_{pair}"] = train_regime_gate(pair, state_root, cost)["model"]
        if f"M05_{pair}" not in have:
            result = train_meta_label(pair, state_root, cost)
            out[f"M05_{pair}"] = result.get("model") or result.get("skipped")
    out.update(register_legacy_xgboost(state_root))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--state-root", type=Path, default=ROOT / ".local-app" / "research")
    parser.add_argument(
        "--dl", action="store_true", help="also train and register a D03 ONNX model per pair (minutes)"
    )
    parser.add_argument(
        "--pairs", nargs="+", choices=sorted(PAIR_ROOTS), default=list(PAIR_ROOTS),
        help="train only these pairs (registered versions are immutable)",
    )
    args = parser.parse_args(argv)
    fees = resolve_fee_rates(ROOT / "configs" / "costs" / "indodax_idr_v1.yaml")
    if "blocked" in fees:
        raise SystemExit(f"cost schedule unusable: {fees['blocked']}")
    cost = float(fees["buy_rate"]) + float(fees["sell_rate"])
    print(f"round-trip taker cost used for the label: {cost:.5f} ({fees['schedule_id']})")
    for pair in args.pairs:
        print(json.dumps(train_pair(pair, args.state_root, cost), indent=1))
        print(json.dumps(train_anomaly_gate(pair, args.state_root, cost), indent=1))
        print(json.dumps(train_regime_gate(pair, args.state_root, cost), indent=1))
        print(json.dumps(train_meta_label(pair, args.state_root, cost), indent=1))
    if args.dl:
        for pair in args.pairs:
            print(json.dumps(train_deep_model(pair, args.state_root, cost), indent=1))
    print(json.dumps(register_legacy_xgboost(args.state_root), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
