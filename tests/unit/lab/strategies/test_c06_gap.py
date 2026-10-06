"""C06 never enters across a data hole (GAP D5)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd

from indodax_lab.strategies.base import create_decision_frame
from indodax_lab.strategies.c06 import C06_DATA_GAP_SKIP_REASON, c06_decide, load_c06_specification

AS_OF = datetime(2024, 6, 1, 12, 0, tzinfo=UTC)


def _frame(first_ts: datetime) -> object:
    rows = [
        {
            "pair": "btc_idr",
            "decision_ts": first_ts,
            "row_ready_at": first_ts,
            "close": 100.0,
            "atr_14": 2.5,
            "adx_14": 0.4,
            "di_spread_14": 0.2,
            "eligible": True,
        },
        {
            "pair": "btc_idr",
            "decision_ts": AS_OF,
            "row_ready_at": AS_OF,
            "close": 100.0,
            "atr_14": 2.5,
            "adx_14": 0.4,
            "di_spread_14": 0.2,
            "eligible": True,
        },
    ]
    return create_decision_frame(pd.DataFrame(rows), as_of=AS_OF)


def test_c06_skip_reason_is_named() -> None:
    assert C06_DATA_GAP_SKIP_REASON == "C06_DATA_GAP_IN_LOOKBACK"


def test_c06_version_bump_records_the_gap_gate() -> None:
    assert load_c06_specification().version == "1.2.0"


def test_c06_contiguous_entry_bar_still_enters() -> None:
    assert len(c06_decide(_frame(AS_OF - timedelta(hours=1)), load_c06_specification())) == 1


def test_c06_hole_before_the_entry_bar_skips() -> None:
    assert c06_decide(_frame(AS_OF - timedelta(hours=5)), load_c06_specification()) == []


def _long_frame(drop_offset_hours: int | None, bars: int = 10) -> object:
    """`bars` hourly rows ending at AS_OF, minus one bar when drop is set."""
    rows = []
    for back in range(bars - 1, -1, -1):
        if drop_offset_hours is not None and back == drop_offset_hours:
            continue
        ts = AS_OF - timedelta(hours=back)
        rows.append(
            {
                "pair": "btc_idr",
                "decision_ts": ts,
                "row_ready_at": ts,
                "close": 100.0,
                "atr_14": 2.5,
                "adx_14": 0.4,
                "di_spread_14": 0.2,
                "eligible": True,
            }
        )
    return create_decision_frame(pd.DataFrame(rows), as_of=AS_OF)


def test_c06_hole_five_bars_back_skips_despite_contiguous_tail() -> None:
    """Review (d): indicators read 51 trailing bars; a mid-window hole skips."""
    assert c06_decide(_long_frame(5), load_c06_specification()) == []


def test_c06_hole_thirty_bars_back_skips() -> None:
    """Deep hole inside the 51-bar indicator window skips as well."""
    assert c06_decide(_long_frame(30, bars=60), load_c06_specification()) == []


def test_c06_contiguous_window_still_enters() -> None:
    assert len(c06_decide(_long_frame(None), load_c06_specification())) == 1
