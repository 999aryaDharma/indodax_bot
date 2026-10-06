"""C09 never enters across a data hole (GAP D5)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd

from indodax_lab.strategies.base import create_decision_frame
from indodax_lab.strategies.c09 import C09_DATA_GAP_SKIP_REASON, c09_decide, load_c09_specification

AS_OF = datetime(2024, 6, 1, 12, 0, tzinfo=UTC)


def _row(ts: datetime) -> dict:
    return {
        "pair": "btc_idr",
        "decision_ts": ts,
        "row_ready_at": ts,
        "close": 100.0,
        "atr_14": 2.0,
        "base_volume": 100.0,
        "vwap_dev_24_1h": -0.03,
        "ema20_slope_5_1h": 0.1,
        "adx_14_1h": 0.2,
        "eligible": True,
    }


def _frame(first_ts: datetime) -> object:
    return create_decision_frame(pd.DataFrame([_row(first_ts), _row(AS_OF)]), as_of=AS_OF)


def test_c09_skip_reason_is_named() -> None:
    assert C09_DATA_GAP_SKIP_REASON == "C09_DATA_GAP_IN_LOOKBACK"


def test_c09_version_bump_records_the_gap_gate() -> None:
    assert load_c09_specification().version == "1.2.0"


def test_c09_contiguous_entry_bar_still_enters() -> None:
    assert len(c09_decide(_frame(AS_OF - timedelta(hours=1)), load_c09_specification())) == 1


def test_c09_hole_before_the_entry_bar_skips() -> None:
    assert c09_decide(_frame(AS_OF - timedelta(hours=5)), load_c09_specification()) == []


def _long_frame(drop_offset_hours: int | None, bars: int = 10) -> object:
    """`bars` hourly rows ending at AS_OF, minus one bar when drop is set."""
    rows = []
    for back in range(bars - 1, -1, -1):
        if drop_offset_hours is not None and back == drop_offset_hours:
            continue
        rows.append(_row(AS_OF - timedelta(hours=back)))
    return create_decision_frame(pd.DataFrame(rows), as_of=AS_OF)


def test_c09_hole_five_bars_back_skips_despite_contiguous_tail() -> None:
    """Review (d): indicators read up to 51 trailing bars; mid-window hole skips."""
    assert c09_decide(_long_frame(5), load_c09_specification()) == []


def test_c09_hole_thirty_bars_back_skips() -> None:
    """Deep hole inside the 51-bar indicator window skips as well."""
    assert c09_decide(_long_frame(30, bars=60), load_c09_specification()) == []


def test_c09_contiguous_window_still_enters() -> None:
    assert len(c09_decide(_long_frame(None), load_c09_specification())) == 1
