"""E1 causal daily regime source (owner decision 2026-10-07).

Closed daily bars only: ADX(14) < 0.20 -> sideways; ADX >= 0.20 and close >
EMA200 -> bull; ADX >= 0.20 and close < EMA200 -> downtrend; ADX >= 0.35 and
close < EMA200 -> strong_downtrend; warmup, gaps, open bars -> unknown.
ADX is normalized (ADX/100) as everywhere else in the feature layer.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from indodax_lab.backtest.events import MarketBar
from indodax_lab.runtime.regime import RegimeState
from indodax_lab.runtime.regime_source import (
    ADX_STRONG,
    ADX_TREND,
    EMA_PERIOD,
    MAX_BRIDGED_GAP_DAYS,
    MAX_MISSING_PER_DAY,
    REGIME_MAX_AGE,
    REGIME_POLICY_ID,
    REGIME_POLICY_V1,
    REGIME_POLICY_V2,
    classify_daily_regimes,
)

T0 = datetime(2024, 1, 1, tzinfo=UTC)
DAY = timedelta(days=1)


def _bars(closes: list[float], *, pair: str = "btc_idr", skip: set[int] | None = None):
    bars = []
    for i, close in enumerate(closes):
        if skip and i in skip:
            continue
        c = Decimal(str(round(close, 2)))
        bars.append(
            MarketBar(
                pair=pair,
                open_time=T0 + i * DAY,
                close_time=T0 + (i + 1) * DAY,
                open=c,
                high=c * Decimal("1.01"),
                low=c * Decimal("0.99"),
                close=c,
                base_volume=Decimal("1"),
                quote_volume=c,
            )
        )
    return bars


def _trend(n: int, start: float, step: float) -> list[float]:
    return [start + step * i for i in range(n)]


def _flat(n: int, level: float = 1000.0) -> list[float]:
    return [level + 5.0 * math.sin(i) for i in range(n)]


def test_policy_constants() -> None:
    assert ADX_TREND == 0.20
    assert ADX_STRONG == 0.35
    assert EMA_PERIOD == 200
    assert REGIME_MAX_AGE == timedelta(hours=36)
    assert REGIME_POLICY_ID == REGIME_POLICY_V1 == "regime-daily-adx-ema200-v1"  # default
    assert REGIME_POLICY_V2 == "regime-daily-adx-ema200-v2"
    assert MAX_MISSING_PER_DAY == timedelta(hours=1)
    assert MAX_BRIDGED_GAP_DAYS == 3


def test_warmup_is_unknown_never_a_default() -> None:
    obs = classify_daily_regimes(_bars(_trend(260, 1000.0, 10.0)))
    assert len(obs) == 260
    assert all(o.regime == RegimeState.UNKNOWN for o in obs[: EMA_PERIOD - 1])
    assert obs[-1].regime != RegimeState.UNKNOWN


def test_uptrend_is_bull() -> None:
    obs = classify_daily_regimes(_bars(_trend(260, 1000.0, 10.0)))
    assert obs[-1].regime == RegimeState.BULL
    assert obs[-1].lineage["adx_14"] >= ADX_TREND


def test_flat_market_is_sideways() -> None:
    obs = classify_daily_regimes(_bars(_flat(260)))
    assert obs[-1].regime == RegimeState.SIDEWAYS


def test_steep_downtrend_after_long_rise_is_strong_downtrend() -> None:
    closes = _trend(230, 1000.0, 10.0) + _trend(40, 3290.0, -40.0)
    obs = classify_daily_regimes(_bars(closes))
    assert obs[-1].regime == RegimeState.STRONG_DOWNTREND


def test_v1_gap_restarts_warmup() -> None:
    """The released rule (default): any missing day restarts the warmup."""
    obs = classify_daily_regimes(_bars(_trend(260, 1000.0, 10.0), skip={250}))
    assert all(o.regime == RegimeState.UNKNOWN for o in obs[-9:])
    assert obs[-9].lineage["reason"] == "INSUFFICIENT_LOOKBACK"
    assert set(obs[-1].lineage) == {"reason", "adx_14", "ema_200", "close"}


def test_v2_a_hole_longer_than_the_bridge_restarts_warmup() -> None:
    skip = set(range(250, 250 + MAX_BRIDGED_GAP_DAYS + 1))
    obs = classify_daily_regimes(
        _bars(_trend(270, 1000.0, 10.0), skip=skip), policy=REGIME_POLICY_V2
    )
    # The bars after the hole form a new, too-short run.
    after = [o for o in obs if o.as_of > T0 + 254 * DAY]
    assert after and all(o.regime == RegimeState.UNKNOWN for o in after)
    assert after[0].lineage["reason"] == "INSUFFICIENT_LOOKBACK"
    assert after[0].lineage["bridged_gap_days"] == 0
    assert after[0].lineage["warmup_until"] == (after[0].as_of + 199 * DAY).isoformat()


def test_v2_a_missing_day_is_bridged_and_counted_not_a_warmup_restart() -> None:
    """I1 (audit 2026-12-10): one lost day used to silence the regime for ~200 days."""
    obs = classify_daily_regimes(
        _bars(_trend(260, 1000.0, 10.0), skip={250}), policy=REGIME_POLICY_V2
    )
    assert all(o.policy_or_model_id == REGIME_POLICY_V2 for o in obs)
    assert obs[0].observation_id.startswith(f"{REGIME_POLICY_V2}:")
    after = [o for o in obs if o.as_of > T0 + 250 * DAY]
    assert after and all(o.regime == RegimeState.BULL for o in after)
    assert all(o.lineage["bridged_gap_days"] == 1 for o in after)
    assert all(o.lineage["bridged_gap_days"] == 0 for o in obs if o.as_of <= T0 + 250 * DAY)
    # Warm since the run's 200th day, which the hole does not move.
    assert after[-1].lineage["warmup_until"] == (T0 + 200 * DAY).isoformat()


def test_observations_are_causal_and_prefix_stable() -> None:
    closes = _trend(230, 1000.0, 10.0) + _trend(40, 3290.0, -40.0)
    full = classify_daily_regimes(_bars(closes))
    prefix = classify_daily_regimes(_bars(closes[:240]))
    assert [o.regime for o in prefix] == [o.regime for o in full[:240]]
    for o in full:
        assert o.available_at == o.as_of
        assert o.policy_or_model_id == REGIME_POLICY_ID


def test_observation_ids_are_deterministic() -> None:
    a = classify_daily_regimes(_bars(_flat(210)))
    b = classify_daily_regimes(_bars(_flat(210)))
    assert [o.observation_id for o in a] == [o.observation_id for o in b]
    assert len({o.observation_id for o in a}) == len(a)


def test_open_bar_is_rejected() -> None:
    bars = _bars(_flat(210))
    bars[-1] = bars[-1].model_copy(update={"is_closed": False})
    obs = classify_daily_regimes(bars)
    assert len(obs) == 209


def _hourly(days: int, *, skip_hours: set[int] | None = None) -> list[MarketBar]:
    bars = []
    for h in range(days * 24):
        if skip_hours and h in skip_hours:
            continue
        c = Decimal(1000 + h)
        bars.append(
            MarketBar(
                pair="eth_idr",
                open_time=T0 + timedelta(hours=h),
                close_time=T0 + timedelta(hours=h + 1),
                open=c,
                high=c + 2,
                low=c - 3,
                close=c + 1,
                base_volume=Decimal("2"),
                quote_volume=c * 2,
            )
        )
    return bars


def test_v1_daily_bars_only_from_complete_utc_days() -> None:
    from indodax_lab.runtime.regime_source import daily_bars_from_intraday

    daily = daily_bars_from_intraday(_hourly(3, skip_hours={30}))
    assert [d.open_time for d in daily] == [T0, T0 + 2 * DAY]  # day 1 incomplete -> dropped


def test_v2_daily_bars_keep_a_day_missing_one_hour_from_the_bars_present() -> None:
    from indodax_lab.runtime.regime_source import daily_bars_from_intraday

    daily = daily_bars_from_intraday(_hourly(3, skip_hours={30, 71}), policy=REGIME_POLICY_V2)
    # Day 1 lacks hour 30 and day 2 its last hour: both kept, nothing filled.
    assert [d.open_time for d in daily] == [T0, T0 + DAY, T0 + 2 * DAY]
    first = daily[0]
    assert first.close_time == T0 + DAY
    assert first.open == Decimal("1000")
    assert first.close == Decimal("1024")
    assert first.high == Decimal("1025")
    assert first.low == Decimal("997")
    assert first.base_volume == Decimal("48")
    assert first.available_at == T0 + DAY
    assert daily[1].base_volume == Decimal("46")  # 23 bars, the hole is not filled
    assert daily[2].close == Decimal("1071")  # the 22:00 bar's close: the 23:00 bar is missing
    assert daily[2].available_at == T0 + 3 * DAY  # still known only at the day close
    # Two missing hours: the day does not exist.
    two_missing = daily_bars_from_intraday(_hourly(2, skip_hours={30, 31}), policy=REGIME_POLICY_V2)
    assert [d.open_time for d in two_missing] == [T0]


def test_v2_one_missing_hour_no_longer_silences_the_regime_for_months() -> None:
    from indodax_lab.runtime.regime_source import (
        regime_warmup_status,
        regimes_for_intraday_bars,
    )

    full = regimes_for_intraday_bars(_hourly(230), policy=REGIME_POLICY_V2)
    holed = regimes_for_intraday_bars(
        _hourly(230, skip_hours={24 * 210 + 5}), policy=REGIME_POLICY_V2
    )
    assert len(holed) == len(full) == 230
    assert [o.regime for o in holed] == [o.regime for o in full]
    assert holed[-1].regime != RegimeState.UNKNOWN
    assert holed[210].lineage["degraded_day"] is True
    assert holed[-1].lineage["degraded_days"] == 1
    status = regime_warmup_status(holed)["eth_idr"]
    assert status["degraded_days"] == 1 and status["bridged_gap_days"] == 0
    assert status["warmup_until"] == (T0 + 200 * DAY).isoformat()
    assert status["policy"] == REGIME_POLICY_V2


def test_regimes_for_intraday_bars_feed_c07_rows() -> None:
    from indodax_lab.backtest.feature_replay import build_c07_feature_rows
    from indodax_lab.runtime.regime_source import regimes_for_intraday_bars

    hourly = _hourly(205)
    regimes = regimes_for_intraday_bars(hourly)
    assert len(regimes) == 205
    rows = build_c07_feature_rows(hourly, regimes=regimes, max_regime_age=REGIME_MAX_AGE)
    # Every hourly row sees the latest completed day's label, never a future one.
    assert rows["regime"].iloc[23] == "unknown"  # day 0 still warming up
    assert rows["regime"].iloc[-1] in {s.value for s in RegimeState}
    assert rows["regime"].isna().sum() == 23  # first 23 hours: no day closed yet


def test_experiment_replay_passes_causal_regimes_to_runtime(monkeypatch) -> None:
    """E1 wiring: the experiment child runtime receives this replay's daily regimes."""
    from types import SimpleNamespace

    from indodax_lab.evaluation import experiment_service as svc

    captured: dict[str, object] = {}

    def fake_load_plan(plan, **deps):
        captured.update(deps)
        return SimpleNamespace()

    monkeypatch.setattr(svc.CandidateRuntime, "load_plan", staticmethod(fake_load_plan))
    service = svc.ExperimentService.__new__(svc.ExperimentService)
    service._candidate_factory = None
    service._runtime_dependencies = None
    events = [SimpleNamespace(observation=bar) for bar in _hourly(3)]
    plan = SimpleNamespace(plan_digest="d" * 64, plan=SimpleNamespace(ordered_feature_names=()))
    service._candidate_for(plan, "eth_idr", events)
    regimes = captured["regimes"]
    assert [r.as_of for r in regimes] == [T0 + DAY, T0 + 2 * DAY, T0 + 3 * DAY]
    assert all(r.regime == RegimeState.UNKNOWN for r in regimes)  # 3 days = warmup


def test_experiment_replay_builds_listing_and_mtf_context_only_when_the_plan_asks(
    monkeypatch,
) -> None:
    from types import SimpleNamespace

    from indodax_lab.evaluation import experiment_service as svc

    seen: list[dict] = []

    def fake_load_plan(plan, **deps):
        seen.append(deps)
        return SimpleNamespace()

    monkeypatch.setattr(svc.CandidateRuntime, "load_plan", staticmethod(fake_load_plan))
    service = svc.ExperimentService.__new__(svc.ExperimentService)
    service._candidate_factory = None
    service._runtime_dependencies = None
    events = [SimpleNamespace(observation=bar) for bar in _hourly(3)]

    def plan(names):
        return SimpleNamespace(
            plan_digest="d" * 64, plan=SimpleNamespace(ordered_feature_names=names)
        )

    service._candidate_for(plan(("atr_14",)), "eth_idr", events)
    service._candidate_for(
        plan(("log_listing_age_days", "daily_ema_fast", "four_hour_ema_fast")), "eth_idr", events
    )
    assert set(seen[0]) == {"regimes"}
    assert set(seen[1]) == {"regimes", "listing_first_seen", "mtf_context"}
    assert seen[1]["listing_first_seen"] == {"eth_idr": T0}
    assert set(seen[1]["mtf_context"]["eth_idr"]) == {"daily", "four_hour"}


def test_composed_runtime_dependencies_still_receive_the_replay_context(monkeypatch) -> None:
    """A composition root that injects pipeline/strategy/models must not lose the E1 context.

    The Research server used to pass a bare `candidate_factory(plan, pair)`, so C07/C08/C10/S06
    abstained on every bar in the app while the default path worked.
    """
    from types import SimpleNamespace

    from indodax_lab.evaluation import experiment_service as svc

    seen: list[dict] = []

    def fake_load_plan(plan, **deps):
        seen.append(deps)
        return SimpleNamespace()

    monkeypatch.setattr(svc.CandidateRuntime, "load_plan", staticmethod(fake_load_plan))
    service = svc.ExperimentService.__new__(svc.ExperimentService)
    service._candidate_factory = None
    service._runtime_dependencies = lambda plan: {"pipeline": "P", "models": "M"}
    events = [SimpleNamespace(observation=bar) for bar in _hourly(3)]
    plan = SimpleNamespace(
        plan_digest="d" * 64, plan=SimpleNamespace(ordered_feature_names=("daily_ema_fast",))
    )
    service._candidate_for(plan, "eth_idr", events)
    assert seen[0]["pipeline"] == "P" and seen[0]["models"] == "M"
    assert {"regimes", "mtf_context"} <= set(seen[0])


def test_c07_rows_only_scan_regimes_that_can_apply_to_the_window(monkeypatch) -> None:
    """Replay cost: each decision used to test every regime of the whole history per row."""
    from indodax_lab.backtest.feature_replay import build_c07_feature_rows
    from indodax_lab.runtime.regime import CausalRegimeObservation
    from indodax_lab.runtime.regime_source import regimes_for_intraday_bars

    hourly = _hourly(205)
    regimes = regimes_for_intraday_bars(hourly)
    window = hourly[-52:]
    relevant = [r for r in regimes if r.as_of >= window[0].close_time - REGIME_MAX_AGE]
    expected = build_c07_feature_rows(window, regimes=relevant, max_regime_age=REGIME_MAX_AGE)

    calls = {"n": 0}
    original = CausalRegimeObservation.is_causally_available

    def counted(self, timestamp):
        calls["n"] += 1
        return original(self, timestamp)

    monkeypatch.setattr(CausalRegimeObservation, "is_causally_available", counted)
    rows = build_c07_feature_rows(window, regimes=regimes, max_regime_age=REGIME_MAX_AGE)
    assert rows.equals(expected)
    assert calls["n"] <= len(window) * 4


def test_unknown_regime_policy_is_refused() -> None:
    import pytest

    with pytest.raises(ValueError, match="REGIME_POLICY_UNKNOWN"):
        classify_daily_regimes(_bars(_flat(5)), policy="regime-guess")


def test_default_v1_output_is_unchanged_on_a_released_c07_shaped_history() -> None:
    """Critical review fix: the released BTC-C07 family must keep v1 regimes and ids by default.

    One missing hour drops that day and restarts the 200-day warmup, exactly as at HEAD
    (verified byte-identical against `git show HEAD:src/indodax_lab/runtime/regime_source.py`).
    """
    from indodax_lab.runtime.regime_source import regimes_for_intraday_bars

    obs = regimes_for_intraday_bars(_hourly(230, skip_hours={24 * 210 + 5}))
    assert len(obs) == 229  # the holed day does not exist under v1
    assert all(o.policy_or_model_id == REGIME_POLICY_V1 for o in obs)
    assert obs[0].observation_id == f"{REGIME_POLICY_V1}:eth_idr:{(T0 + DAY).isoformat()}"
    assert all(set(o.lineage) == {"reason", "adx_14", "ema_200", "close"} for o in obs)
    after = [o for o in obs if o.as_of > T0 + 211 * DAY]
    assert after and all(o.regime == RegimeState.UNKNOWN for o in after)
