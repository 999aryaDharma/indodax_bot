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


def test_live_context_exposes_the_regime_warmup_state() -> None:
    from indodax_lab.runtime.regime_source import REGIME_POLICY_V1, REGIME_POLICY_V2

    released = CausalContextHistory()  # the default stays the released v1 rule
    history = CausalContextHistory(regime_policy=REGIME_POLICY_V2)
    for i in range(24 * 3):
        if i != 30:  # one hour lost on day 1: kept, degraded under v2; dropped under v1
            history.add(_bar(i))
            released.add(_bar(i))
    v1 = released.context("btc_idr")
    assert [r.as_of for r in v1["regimes"]] == [T0 + timedelta(days=1), T0 + timedelta(days=3)]
    assert v1["regime_status"]["policy"] == REGIME_POLICY_V1
    assert v1["regime_status"]["warmup_until"] is None  # v1 lineage has no warmup fields
    status = history.context("btc_idr")["regime_status"]
    assert status["degraded_days"] == 1 and status["bridged_gap_days"] == 0
    assert status["regime"] == "unknown"  # three days: still warming up
    assert status["warmup_until"] == (T0 + timedelta(days=200)).isoformat()


# -- C14: anchored daily table, live == replay ------------------------------------------------

C14_T0 = datetime(2021, 1, 1, tzinfo=UTC)


def _c14_bar(i: int, pair: str = "btc_idr") -> MarketBar:
    import math

    price = Decimal(str(round(1000 + 200 * math.sin(i / 24 / 9) + i / 24, 4)))
    return MarketBar(
        pair=pair, open_time=C14_T0 + timedelta(hours=i),
        close_time=C14_T0 + timedelta(hours=i + 1), open=price, high=price * Decimal("1.01"),
        low=price * Decimal("0.99"), close=price, base_volume=Decimal("1"),
        quote_volume=Decimal("1"),
    )


def test_live_c14_table_equals_the_replay_table_after_the_hourly_window_trims() -> None:
    from indodax_lab.runtime.context_features import C14_HISTORY_ANCHORS, build_c14_context
    from indodax_lab.runtime.live_context import replay_context

    bars = [_c14_bar(i) for i in range(24 * 130)]
    replay = build_c14_context(bars, anchors=C14_HISTORY_ANCHORS)["btc_idr"]
    assert replay["target"].notna().sum() > 0  # warm after 80 days: real targets to compare
    history = CausalContextHistory(max_bars=24 * 20, with_c14=True)  # far shorter than 130 days
    for bar in bars:
        history.add(bar)
    live = history.context("btc_idr")["mtf_context"]["c14"]
    assert live.equals(replay)
    via_plan = replay_context(("atr_14", "c14_strength", "c14_target"), bars)
    assert via_plan["mtf_context"]["btc_idr"]["c14"].equals(replay)
    # A plan without C14 features never builds it, and the default history does not either.
    assert "mtf_context" not in replay_context(("atr_14",), bars)
    plain = CausalContextHistory()
    plain.add(bars[0])
    assert "c14" not in plain.context("btc_idr")["mtf_context"]


def test_c14_table_is_refused_when_history_does_not_start_at_its_anchor() -> None:
    from indodax_lab.runtime.context_features import C14_HISTORY_ANCHORS, build_c14_context

    late = [_c14_bar(i) for i in range(24, 24 * 90)]  # starts one day after the anchor
    table = build_c14_context(late, anchors=C14_HISTORY_ANCHORS)["btc_idr"]
    assert table.empty
    assert table.attrs["reason"] == "C14_HISTORY_DOES_NOT_REACH_ANCHOR:btc_idr:2021-01-01"
    other = build_c14_context([_c14_bar(i, "doge_idr") for i in range(48)],
                              anchors=C14_HISTORY_ANCHORS)["doge_idr"]
    assert other.empty and other.attrs["reason"] == "C14_NO_HISTORY_ANCHOR:doge_idr"
    # Earlier history is ignored, so the anchored table equals the study's from the anchor.
    early = [
        b.model_copy(update={"open_time": b.open_time - timedelta(days=30),
                             "close_time": b.close_time - timedelta(days=30)})
        for b in (_c14_bar(i) for i in range(24 * 30))
    ]
    anchored = [_c14_bar(i) for i in range(24 * 100)]
    with_early = build_c14_context(early + anchored, anchors=C14_HISTORY_ANCHORS)["btc_idr"]
    assert with_early.equals(build_c14_context(anchored)["btc_idr"])
