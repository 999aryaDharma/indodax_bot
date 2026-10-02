"""Train and register the first governed model (M01 logistic) from the real local candles.

Per pair (BTC/IDR and ETH/IDR, 1h):
  * features: the versioned `tabular_bar_v1` registry, built causally from closed bars;
  * label: 1 when the next-24h close beats the entry by more than a taker round trip (fees from the
    evidence-verified current Indodax schedule), else 0 -- the label alone looks forward;
  * split: train 2021-2023, holdout/calibration 2024 (inside the training job), and 2025 is NEVER
    shown to the trainer; it is scored afterwards and written to the report as sealed OOS evidence;
  * output: a `portable_bundle_json_v2` model registered in the Research ModelRegistry;
  * also registered: an M06 anomaly gate per pair (`tree_ensemble_json_v1`, unsupervised, same
    training window) and the converted M02 v2 XGBoost artifacts (`xgboost_ubj_v1`).

    python scripts/train_first_models.py --state-root .local-app/research
"""

from __future__ import annotations

import argparse
import json
import sys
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
PAIR_ROOTS = {"btc_idr": "lab-data-fetch2", "eth_idr": "lab-data-fetch2"}
TRAIN_END = pd.Timestamp("2024-01-01", tz="UTC")
HOLDOUT_END = pd.Timestamp("2025-01-01", tz="UTC")


def load_bars(pair: str) -> pd.DataFrame:
    base = (
        ROOT
        / PAIR_ROOTS[pair]
        / "bronze"
        / "dataset=candles"
        / "schema=v1"
        / "interval=1h"
        / f"pair={pair}"
    )
    frames = [pd.read_parquet(path) for path in sorted(base.rglob("*.parquet"))]
    bars = (
        pd.concat(frames, ignore_index=True).drop_duplicates("open_time").sort_values("open_time")
    )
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


def register_legacy_xgboost(state_root: Path) -> dict:
    """M02 v2: the trained XGBoost artifacts, converted (not retrained) and parity-checked."""
    from indodax_lab.models.legacy_import import register_m02
    from indodax_lab.runtime.feature_providers import LEGACY_FEATURES, compute_legacy_features

    registry = ModelRegistry(state_root / "models")
    out: dict = {}
    for pair in ("btc_idr", "eth_idr", "sol_idr"):
        try:
            real_rows = None
            if pair in PAIR_ROOTS:
                bars = load_bars(pair)
                frame = compute_legacy_features(bars.iloc[-400:].copy())
                real_rows = frame[list(LEGACY_FEATURES)].iloc[-16:].to_numpy(dtype=float).tolist()
            ref = register_m02(registry, ROOT / "models" / "artifacts", pair, real_rows=real_rows)
            out[pair] = f"{ref.id} {ref.version} {ref.sha256[:12]}"
        except Exception as exc:  # report the reason, keep going: one pair must not hide the others
            out[pair] = f"NOT_REGISTERED: {type(exc).__name__}: {exc}"
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--state-root", type=Path, default=ROOT / ".local-app" / "research")
    args = parser.parse_args(argv)
    fees = resolve_fee_rates(ROOT / "configs" / "costs" / "indodax_idr_v1.yaml")
    if "blocked" in fees:
        raise SystemExit(f"cost schedule unusable: {fees['blocked']}")
    cost = float(fees["buy_rate"]) + float(fees["sell_rate"])
    print(f"round-trip taker cost used for the label: {cost:.5f} ({fees['schedule_id']})")
    for pair in PAIR_ROOTS:
        print(json.dumps(train_pair(pair, args.state_root, cost), indent=1))
        print(json.dumps(train_anomaly_gate(pair, args.state_root, cost), indent=1))
    print(json.dumps(register_legacy_xgboost(args.state_root), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
