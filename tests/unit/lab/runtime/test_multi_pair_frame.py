"""I2 slice 1: causal cross-pair DecisionFrame for C04 / C11 / C12.

The frame at ``as_of`` holds a pair only when its latest closed bar closes exactly at ``as_of``
(a lagging pair is excluded with a named reason, never carried forward), never holds a bar that
closes later, and passes ``available_cash_idr`` through untouched (``None`` stays unavailable).
The strategies stay pure: they receive the frame and return intents, nothing more.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import numpy as np

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.events import MarketBar
from indodax_lab.runtime.multi_pair import (
    MULTI_PAIR_FEATURES,
    build_multi_pair_frame,
    replay_multi_pair,
)
from indodax_lab.strategies.c04 import c04_decide
from indodax_lab.strategies.c11 import c11_decide
from indodax_lab.strategies.c12 import c12_decide

START = datetime(2024, 1, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)
PAIRS = ("btc_idr", "eth_idr", "sol_idr")


def _bars(pair: str, n: int, drift: float, seed: int, *, skip: set[int] | None = None):
    rng = np.random.default_rng(seed)
    close, out = 1000.0, []
    for i in range(n):
        close *= float(np.exp(drift + rng.normal(0, 0.003)))
        if skip and i in skip:
            continue
        c = Decimal(repr(round(close, 4)))
        out.append(
            MarketBar(
                pair=pair,
                open_time=START + HOUR * i,
                close_time=START + HOUR * (i + 1),
                open=c,
                high=c * Decimal("1.004"),
                low=c * Decimal("0.996"),
                close=c,
                base_volume=Decimal("500"),
                quote_volume=c * 500,
            )
        )
    return out


def _market(n: int = 80):
    return {
        "btc_idr": _bars("btc_idr", n, 0.0010, 1),
        "eth_idr": _bars("eth_idr", n, 0.0004, 2),
        "sol_idr": _bars("sol_idr", n, -0.0003, 3),
    }


AS_OF = START + HOUR * 80


def test_frame_holds_every_aligned_pair_and_nothing_later() -> None:
    built = build_multi_pair_frame(_market(), AS_OF, listing_first_seen={p: START for p in PAIRS})
    assert built.frame.eligible_pairs == PAIRS and built.excluded == {}
    ts = built.frame.features["decision_ts"]
    assert ts.max() == AS_OF
    row = built.frame.latest_row("btc_idr")
    assert row["listed_at"] == START and set(MULTI_PAIR_FEATURES) <= set(row.index)


def test_a_lagging_pair_is_excluded_with_a_reason_not_carried_forward() -> None:
    market = _market()
    market["sol_idr"] = market["sol_idr"][:-3]
    built = build_multi_pair_frame(market, AS_OF)
    assert built.frame.eligible_pairs == ("btc_idr", "eth_idr")
    assert built.excluded["sol_idr"].startswith("PAIR_NOT_ALIGNED:")
    assert build_multi_pair_frame({"btc_idr": []}, AS_OF).excluded == {"btc_idr": "NO_BARS"}


def test_future_bars_cannot_change_the_frame_at_as_of() -> None:
    full = _market(120)
    cut = {pair: [b for b in bars if b.close_time <= AS_OF] for pair, bars in full.items()}
    a = build_multi_pair_frame(full, AS_OF).frame.features.reset_index(drop=True)
    b = build_multi_pair_frame(cut, AS_OF).frame.features.reset_index(drop=True)
    assert a.equals(b)


def test_cash_is_passed_through_and_none_stays_unavailable() -> None:
    assert build_multi_pair_frame(_market(), AS_OF).frame.available_cash_idr is None
    cash = Decimal("1000000")
    built = build_multi_pair_frame(_market(), AS_OF, available_cash_idr=cash)
    assert built.frame.available_cash_idr == cash


def test_c04_ranks_the_strongest_momentum_pairs_first() -> None:
    frame = build_multi_pair_frame(_market(), AS_OF, available_cash_idr=Decimal("5000000")).frame
    intents = c04_decide(frame)
    assert intents and all(i.side == OrderSide.BUY for i in intents)
    assert intents[0].pair == "btc_idr"  # highest drift ranks first
    assert "sol_idr" not in {i.pair for i in intents}  # negative momentum never qualifies
    assert [i.pair for i in c04_decide(frame)] == [i.pair for i in intents]  # deterministic


def test_c11_allocates_by_inverse_volatility_only_with_cash_and_two_pairs() -> None:
    market = _market()
    with_cash = build_multi_pair_frame(market, AS_OF, available_cash_idr=Decimal("10000000")).frame
    intents = c11_decide(with_cash)
    assert len(intents) >= 2
    spent = sum(i.desired_qty * i.limit_price for i in intents)
    assert spent <= Decimal("10000000") * Decimal("0.5")
    assert c11_decide(build_multi_pair_frame(market, AS_OF).frame) == []  # cash unknown: abstain
    solo = build_multi_pair_frame(
        {"btc_idr": market["btc_idr"]}, AS_OF, available_cash_idr=Decimal("10000000")
    ).frame
    assert c11_decide(solo) == []  # fewer than the minimum valid pairs


def test_c12_ranks_relative_strength_across_the_aligned_pairs() -> None:
    frame = build_multi_pair_frame(
        _market(), AS_OF, listing_first_seen={p: START - timedelta(days=400) for p in PAIRS}
    ).frame
    intents = c12_decide(frame)
    assert all(i.side == OrderSide.BUY for i in intents)
    assert {i.pair for i in intents} <= {"btc_idr", "eth_idr"}


def test_replay_decides_only_at_timestamps_and_ignores_the_future() -> None:
    market = _market(120)
    cash = Decimal("10000000")
    full = dict(replay_multi_pair(c04_decide, market, available_cash_idr=cash, start=AS_OF))
    horizon = AS_OF + HOUR * 10
    cut_market = {p: [b for b in bars if b.close_time <= horizon] for p, bars in market.items()}
    cut = dict(replay_multi_pair(c04_decide, cut_market, available_cash_idr=cash, start=AS_OF))
    assert AS_OF in full and set(cut) <= set(full)
    for moment, intents in cut.items():
        assert [(i.pair, i.limit_price) for i in intents] == [
            (i.pair, i.limit_price) for i in full[moment]
        ]
