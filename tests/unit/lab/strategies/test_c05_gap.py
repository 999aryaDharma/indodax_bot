"""C05 never enters across a data hole (GAP D5)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd

from indodax_lab.strategies.base import create_decision_frame
from indodax_lab.strategies.c05 import C05_DATA_GAP_SKIP_REASON, c05_decide, load_c05_specification


def _rows() -> pd.DataFrame:
    start = datetime(2024, 6, 1, tzinfo=UTC)
    rows = []
    for index in range(26):
        if index < 20:
            low, high = 100.0, 110.0
        elif index < 25:
            low, high = 100.0, 104.0
        else:
            low, high = 100.0, 112.0
        rows.append(
            {
                "pair": "btc_idr",
                "decision_ts": start + timedelta(hours=index),
                "row_ready_at": start + timedelta(hours=index),
                "high": high,
                "low": low,
                "close": 111.0 if index == 25 else 103.0,
                "atr_14": 2.5,
                "eligible": True,
            }
        )
    return pd.DataFrame(rows)


def test_c05_skip_reason_is_named() -> None:
    assert C05_DATA_GAP_SKIP_REASON == "C05_DATA_GAP_IN_LOOKBACK"


def test_c05_version_bump_records_the_gap_gate() -> None:
    assert load_c05_specification().version == "1.1.0"


def test_c05_contiguous_expansion_still_enters() -> None:
    df = _rows()
    frame = create_decision_frame(df, as_of=df["decision_ts"].max())
    assert len(c05_decide(frame, load_c05_specification())) == 1


def test_c05_hole_inside_the_baseline_window_skips() -> None:
    df = _rows()
    df.loc[df.index[10:], ["decision_ts", "row_ready_at"]] += timedelta(hours=5)
    frame = create_decision_frame(df, as_of=df["decision_ts"].max())
    assert c05_decide(frame, load_c05_specification()) == []
