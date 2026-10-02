"""First-launch bootstrap registers what exists locally, idempotently, from real partitions."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

import scripts.bootstrap_first_launch as bootstrap_module

REPO = Path(__file__).resolve().parents[3]
pytestmark = pytest.mark.skipif(
    not (REPO / "lab-data-fetch2").is_dir(), reason="local candle partitions are not present"
)


def test_bootstrap_registers_strategies_datasets_and_pipelines_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        bootstrap_module,
        "WINDOWS",
        {"1h": (datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 8, tzinfo=UTC))},
    )
    monkeypatch.setattr(
        bootstrap_module, "DATA_ROOTS", {("btc_idr", "1h"): "lab-data-fetch2"}
    )
    first = bootstrap_module.bootstrap(tmp_path / "research")
    assert first["strategies"] == ["BTC-C02", "BTC-C07", "ETH-C02", "ETH-C07", "SOL-C02", "SOL-C07"]
    assert len(first["datasets"]) == 1 and not first["skipped"]
    assert len(first["pipelines"]) == 6

    second = bootstrap_module.bootstrap(tmp_path / "research")
    assert second["pipelines"] == []
    assert second["strategies"] == first["strategies"]
