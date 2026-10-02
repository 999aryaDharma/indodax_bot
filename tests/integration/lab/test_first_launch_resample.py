"""SOL has no stored 1h candles: first launch derives them from the 5m partitions, as a new dataset."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

import scripts.bootstrap_first_launch as first_launch
from scripts.bootstrap_first_launch import DERIVED_INTERVALS, bootstrap

START = datetime(2025, 10, 1, tzinfo=UTC)
END = datetime(2026, 1, 1, tzinfo=UTC)


def _write_5m(repo: Path) -> None:
    rows = []
    cursor = START
    index = 0
    while cursor < END:
        price = 2_000_000 + index
        rows.append(
            {
                "schema_version": "1.0.0", "pair": "sol_idr", "venue_symbol": "SOLIDR", "interval": "5m",
                "open_time": cursor, "close_time": cursor + timedelta(minutes=5),
                "open": f"{price}.0", "high": f"{price + 5}.0", "low": f"{price - 5}.0", "close": f"{price + 1}.0",
                "base_volume": "1.5", "quote_volume": None, "trade_count": None, "is_closed": True,
                "available_at": cursor + timedelta(minutes=5), "source": "indodax-history-v2",
                "ingested_at": cursor + timedelta(minutes=5), "quality_status": "PASS", "quality_flags": [],
            }
        )
        cursor += timedelta(minutes=5)
        index += 1
    frame = pd.DataFrame(rows)
    frame["month"] = frame["open_time"].dt.month
    frame["year"] = frame["open_time"].dt.year
    for (year, month), part in frame.groupby(["year", "month"]):
        folder = (
            repo / "lab-data-5m-sol" / "bronze" / "dataset=candles" / "schema=v1" / "interval=5m"
            / "pair=sol_idr" / f"year={year}" / f"month={month}"
        )
        folder.mkdir(parents=True)
        part.drop(columns=["month", "year"]).to_parquet(folder / "part-0.parquet")


def test_sol_1h_is_derived_from_5m_and_registered_as_its_own_dataset(tmp_path: Path, monkeypatch) -> None:
    # Only the derived dataset here: other pairs have no data in this temp repo.
    monkeypatch.setattr(first_launch, "DATA_ROOTS", {("sol_idr", "1h"): "lab-data-5m-sol"})
    repo = tmp_path / "repo"
    _write_5m(repo)
    assert ("sol_idr", "1h") in DERIVED_INTERVALS
    report = bootstrap(tmp_path / "research", repo_root=repo)

    derived = [line for line in report["datasets"] if line.startswith("sol_idr/1h")]
    assert derived, (report["datasets"], report["skipped"])
    assert "resampled from lab-data-5m-sol (5m)" in derived[0]

    from indodax_lab.data.dataset_candles import read_dataset_candles
    from indodax_lab.data.dataset_registry import DatasetRegistry

    registry = DatasetRegistry(tmp_path / "research" / "datasets")
    ref = next(r for r in registry.list_datasets() if "sol_idr_1h" in r.id)
    candles = read_dataset_candles(registry, ref)
    opens = [c.candle.open_time for c in candles]
    days = (END - START).days
    assert len(candles) == days * 24  # every complete hour of the window
    assert opens == sorted(opens)
    first = candles[0].candle
    assert first.open_time == START and first.close_time == START + timedelta(hours=1)
