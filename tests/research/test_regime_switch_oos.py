"""The pre-registered OOS script gives no verdict on short, late or holed data (amendment 1)."""

from __future__ import annotations

import pandas as pd

from scripts import research_regime_switch_oos as oos


def test_self_check_passes() -> None:
    oos.self_check()


def test_data_ending_2019_is_not_run_not_a_pass_on_three_blocks() -> None:
    short = pd.DataFrame({"close": 1.0},
                         index=pd.date_range("2012-01-01", "2019-12-31", tz="UTC"))
    assert oos.oos_incomplete(short, oos.OOS[0]) == "WINDOW_END:2019-12-31"


def test_a_single_missing_day_blocks_the_verdict() -> None:
    full = pd.DataFrame({"close": 1.0},
                        index=pd.date_range("2012-01-01", "2020-12-31", tz="UTC"))
    assert oos.oos_incomplete(full, oos.OOS[0]) is None
    holed = full.drop(pd.Timestamp("2018-06-01", tz="UTC"))
    assert oos.oos_incomplete(holed, oos.OOS[0]) == "MISSING_DAYS:1"
