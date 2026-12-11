"""GAP C2: the M05 meta-label trainer uses the wall-clock horizon (labels 1.1.0)."""

from __future__ import annotations

import importlib.util
from datetime import timedelta
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "train_first_models.py"


def test_m05_samples_use_a_time_horizon(monkeypatch, tmp_path) -> None:
    spec = importlib.util.spec_from_file_location("train_first_models", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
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
