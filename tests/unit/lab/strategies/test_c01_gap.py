"""C01 never enters across a data hole (GAP D5)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd

from indodax_lab.strategies.base import create_decision_frame
from indodax_lab.strategies.c01 import C01_DATA_GAP_SKIP_REASON, c01_decide, load_c01_specification


def _bars() -> pd.DataFrame:
    start = datetime(2024, 6, 1, 0, 0, tzinfo=UTC)
    rows = []
    for i in range(25):
        bar_dt = start + timedelta(hours=i)
        last = i == 24
        rows.append(
            {
                "pair": "btc_idr",
                "decision_ts": bar_dt,
                "row_ready_at": bar_dt,
                "close": 103000000.0 if last else 100000000.0,
                "high": 104000000.0 if last else 101000000.0,
                "low": 99000000.0,
                "base_volume": 200.0 if last else 100.0,
                "atr_14": 1500000.0,
                "eligible": True,
            }
        )
    df = pd.DataFrame(rows)
    df["decision_ts"] = pd.to_datetime(df["decision_ts"], utc=True)
    df["row_ready_at"] = pd.to_datetime(df["row_ready_at"], utc=True)
    return df


def test_c01_skip_reason_is_named() -> None:
    assert C01_DATA_GAP_SKIP_REASON == "C01_DATA_GAP_IN_LOOKBACK"


def test_c01_version_bump_records_the_gap_gate() -> None:
    assert load_c01_specification().version == "1.1.0"


def test_c01_contiguous_breakout_still_enters() -> None:
    df = _bars()
    frame = create_decision_frame(df, as_of=df["decision_ts"].max())
    assert len(c01_decide(frame, load_c01_specification())) == 1


def test_c01_hole_inside_the_lookback_window_skips() -> None:
    df = _bars()
    df.loc[df.index[12:], ["decision_ts", "row_ready_at"]] += timedelta(hours=5)
    frame = create_decision_frame(df, as_of=df["decision_ts"].max())
    assert c01_decide(frame, load_c01_specification()) == []
