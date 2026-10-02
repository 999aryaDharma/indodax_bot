"""The replay feature builders are on the hot path of every backtest; speedups must not change a bit.

The hashes below were recorded from the implementation before it was optimized (numpy arrays instead
of per-row `.iloc`); any change in values, types or order changes the CSV text and fails here.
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
    return hashlib.sha256(frame.to_csv(index=False).encode()).hexdigest()[:16]


C02 = {1: "9dbb3ddc2d597c4d", 5: "3e359f7d810598c7", 30: "ea6aa34ca28831f7", 50: "51749b87a8b5d9dc", 200: "55d78bcb205addc7"}
C07 = {1: "5944721de740f158", 5: "680ab57f0138e020", 30: "b62aaae11e5958ad", 50: "d7a1db8dcf6f1a0f", 200: "f6b8679ed981a09c"}


@pytest.mark.parametrize("window", sorted(C02))
def test_c02_feature_rows_are_unchanged(window: int) -> None:
    assert _digest(build_c02_feature_rows(_series(200)[-window:])) == C02[window]


@pytest.mark.parametrize("window", sorted(C07))
def test_c07_feature_rows_are_unchanged(window: int) -> None:
    assert _digest(build_c07_feature_rows(_series(200)[-window:], regimes=[])) == C07[window]
