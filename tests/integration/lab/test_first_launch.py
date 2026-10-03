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
    components = ["C01", "C02", "C03", "C05", "C06", "C07", "C09", "S02"]
    assert first["strategies"] == sorted(
        f"{pair}-{component}" for pair in ("BTC", "ETH", "SOL") for component in components
    )
    assert len(first["datasets"]) == 1 and not first["skipped"]
    assert len(first["pipelines"]) == 24

    second = bootstrap_module.bootstrap(tmp_path / "research")
    assert second["pipelines"] == []
    assert second["strategies"] == first["strategies"]
