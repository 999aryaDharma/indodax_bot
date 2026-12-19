"""First-model trainer: the M05 wall-clock horizon (GAP C2, labels 1.1.0) and SOL's 1h candles."""

from __future__ import annotations

import importlib.util
from datetime import timedelta
from pathlib import Path

import pandas as pd

SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "train_first_models.py"


def _module():  # noqa: ANN202
    spec = importlib.util.spec_from_file_location("train_first_models", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_m05_samples_use_a_time_horizon(monkeypatch, tmp_path) -> None:
    module = _module()
    import indodax_lab.labels.base_trades as base_trades

    seen: dict = {}
    monkeypatch.setattr(module, "load_bars", lambda pair: "bars")
    monkeypatch.setattr(module, "load_feature_registry", lambda path: "registry")
    monkeypatch.setattr(module, "build_feature_frame", lambda *a, **k: "frame")
    monkeypatch.setattr(
        base_trades, "c02_meta_samples", lambda *a, **k: seen.update(k) or []
    )

    result = module.train_meta_label("btc_idr", tmp_path, 0.004)

    assert seen["horizon"] == timedelta(hours=24)
    assert "skipped" in result  # no trades from the stub: nothing is registered


def test_sol_hours_come_only_from_twelve_closed_5m_bars(monkeypatch, tmp_path) -> None:
    module = _module()
    start = pd.Timestamp("2024-01-01", tz="UTC")
    opens = [start + pd.Timedelta(minutes=5 * i) for i in range(36)]
    bars = pd.DataFrame({
        "open_time": opens,
        "close_time": [t + pd.Timedelta(minutes=5) for t in opens],
        "available_at": [t + pd.Timedelta(minutes=5) for t in opens],
        "open": "100", "high": "101", "low": "99", "close": "100", "base_volume": "1",
        "is_closed": [i != 13 for i in range(36)],  # one open bar in the second hour
    })
    target = (
        tmp_path / "lab-data-5m-sol" / "bronze" / "dataset=candles" / "schema=v1"
        / "interval=5m" / "pair=sol_idr"
    )
    target.mkdir(parents=True)
    bars.to_parquet(target / "part.parquet")
    monkeypatch.setattr(module, "ROOT", tmp_path)

    hourly = module.load_bars("sol_idr")

    assert list(hourly["open_time"]) == [start, start + pd.Timedelta(hours=2)]
    assert hourly["is_closed"].all() and hourly["base_volume"].tolist() == [12.0, 12.0]
