from datetime import UTC, datetime, timedelta
from decimal import Decimal

from indodax_lab.backtest.events import MarketBar
from indodax_lab.runtime.context_features import build_mtf_context
from indodax_lab.runtime.live_context import CausalContextHistory
from indodax_lab.runtime.regime_source import regimes_for_intraday_bars

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _bar(i: int, pair: str = "btc_idr") -> MarketBar:
    price = Decimal(100 + i)
    return MarketBar(
        pair=pair,
        open_time=T0 + timedelta(hours=i),
        close_time=T0 + timedelta(hours=i + 1),
        open=price,
        high=price + 1,
        low=price - 1,
        close=price,
        base_volume=Decimal("1"),
        quote_volume=Decimal("100"),
    )


def test_live_context_equals_the_replay_context_of_the_same_closed_bars() -> None:
    bars = [_bar(i) for i in range(24 * 3 + 5)]
    history = CausalContextHistory()
    for bar in bars:
        history.add(bar)
    history.add(bars[10])  # a re-fetched bar is not counted twice

    context = history.context("btc_idr")
    assert context["regimes"] == regimes_for_intraday_bars(bars)
    replay_mtf = build_mtf_context(bars)["btc_idr"]
    assert set(context["mtf_context"]) == set(replay_mtf)
    for name, table in replay_mtf.items():
        assert context["mtf_context"][name].equals(table)
    assert context["listing_first_seen"] == T0
    assert history.context("eth_idr") == {}  # nothing seen: no context, never a default


def test_live_context_window_is_bounded_and_keeps_the_earliest_first_seen() -> None:
    history = CausalContextHistory(max_bars=24)
    for i in range(48):
        history.add(_bar(i))
    context = history.context("btc_idr")
    assert context["listing_first_seen"] == T0  # trimming the window never moves it later
    assert [r.as_of for r in context["regimes"]] == [T0 + timedelta(days=2)]
