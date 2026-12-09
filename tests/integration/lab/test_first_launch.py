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
    components = ["C01", "C02", "C03", "C05", "C06", "C07", "C09", "C13", "S02"]
    assert first["strategies"] == sorted(
        f"{pair}-{component}" for pair in ("BTC", "ETH", "SOL") for component in components
    )
    assert len(first["datasets"]) == 1 and not first["skipped"]
    assert len(first["pipelines"]) == 27

    second = bootstrap_module.bootstrap(tmp_path / "research")
    assert second["pipelines"] == []
    assert second["strategies"] == first["strategies"]


def test_every_first_launch_strategy_pair_has_a_pipeline_that_accepts_its_dataset() -> None:
    """SOL pipelines used to refuse sol_idr/1h, so the owner's SOL-C02 could never be planned."""
    from indodax_lab.contracts.identity import ArtifactRef
    from scripts.bootstrap_first_launch import STRATEGY_PAIRS
    from scripts.seed_local_research import _build_ta_pipeline

    ref = ArtifactRef(kind="strategy_manifest", id="SOL-C02", version="1.0.0", sha256="0" * 64)
    constraints = _build_ta_pipeline(ref, "pipe_sol_c02").dataset_timeframe_constraints
    for pair in STRATEGY_PAIRS:
        assert "1h" in constraints.get(pair, ()), pair
