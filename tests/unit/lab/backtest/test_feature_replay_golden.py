"""The replay feature builders are on the hot path of every backtest; speedups must not change a bit.

The hashes below were recorded from the implementation before it was optimized (numpy arrays instead
of per-row `.iloc`); any change in values, types or order changes the CSV text and fails here.
LF line endings so the hashes are the same on Windows and Linux.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import numpy as np
import pytest

from indodax_lab.backtest.events import MarketBar
from indodax_lab.backtest.feature_replay import build_c02_feature_rows, build_c07_feature_rows


def _series(n: int, seed: int = 11) -> list[MarketBar]:
    rng = np.random.default_rng(seed)
    closes = 1000 * np.exp(np.cumsum(rng.normal(0, 0.012, n)))
    out = []
    for i, price in enumerate(closes):
        opened = datetime(2024, 1, 1, tzinfo=UTC) + timedelta(hours=i)
        d = Decimal(repr(round(float(price), 4)))
        out.append(
            MarketBar(
                pair="btc_idr", open_time=opened, close_time=opened + timedelta(hours=1), open=d,
                high=d * Decimal("1.006"), low=d * Decimal("0.994"), close=d,
                base_volume=Decimal("3"), quote_volume=Decimal("1000"),
            )
        )
    return out


def _digest(frame) -> str:
    return hashlib.sha256(frame.to_csv(index=False, lineterminator="\n").encode()).hexdigest()[:16]


C02 = {1: "f7ae587d2804b36f", 5: "56741ee9c664d284", 30: "8a37d088dd08e2c1", 50: "dbdf818c278530d8", 200: "2131be630771a659"}
C07 = {1: "6f9729891c00d523", 5: "aaa1e0b58bcf2e33", 30: "8b7b582db7ee9f62", 50: "f6051d4b73e7dfb5", 200: "99259afb47b43aa1"}


@pytest.mark.parametrize("window", sorted(C02))
def test_c02_feature_rows_are_unchanged(window: int) -> None:
    assert _digest(build_c02_feature_rows(_series(200)[-window:])) == C02[window]


@pytest.mark.parametrize("window", sorted(C07))
def test_c07_feature_rows_are_unchanged(window: int) -> None:
    assert _digest(build_c07_feature_rows(_series(200)[-window:], regimes=[])) == C07[window]
