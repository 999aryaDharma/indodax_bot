"""S06 / C08 / C10 through the candidate runtime with explicit E1 context (owner 2026-10-07).

Each strategy is built from its governed manifest path, compiled into a runtime plan and driven
event by event over a trailing 50-bar window, exactly like the replay kernel. Context (listing
first-seen, closed daily/4h EMA tables, daily regimes) is derived from the same bars with the
production helpers; absent or later-available context must never produce an entry.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import numpy as np
import pytest

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.events import MarketBar
from indodax_lab.backtest.feature_replay import STRATEGY_FEATURE_COLUMNS
from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.contracts.workbench import (
    PipelineEdge,
    PipelineManifest,
    PipelineNode,
    RuntimePlan,
    verify_runtime_plan,
)
from indodax_lab.evaluation.plan_compiler import FEATURES_BY_COMPONENT
from indodax_lab.runtime import (
    CandidateRuntime,
    CanonicalMarketEvent,
    FeatureState,
    RuntimeState,
    feature_state_digest,
)
from indodax_lab.runtime.context_features import build_mtf_context, first_seen_by_pair
from indodax_lab.runtime.exits import ExitState
from indodax_lab.runtime.regime_source import regimes_for_intraday_bars
from indodax_lab.strategies.registry import StrategyRegistry
from indodax_lab.strategies.store import RUNNABLE_COMPONENTS, StrategyService

PAIR = "btc_idr"
START = datetime(2024, 1, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)
WINDOW = 50


def _bar(i: int, close: float, *, spread: float = 0.004, volume: float = 10.0) -> MarketBar:
    open_time = START + HOUR * i
    c = Decimal(repr(round(close, 4)))
    return MarketBar(
        pair=PAIR,
        open_time=open_time,
        close_time=open_time + HOUR,
        open=c,
        high=c * Decimal(repr(1 + spread)),
        low=c * Decimal(repr(1 - spread)),
        close=c,
        base_volume=Decimal(repr(round(volume, 4))),
        quote_volume=Decimal("1000"),
    )


def _uptrend(n: int, drift: float, seed: int = 5, spread: float = 0.004) -> list[MarketBar]:
    rng = np.random.default_rng(seed)
    close, bars = 1000.0, []
    for i in range(n):
        close *= float(np.exp(drift + rng.normal(0, 0.0004)))
        bars.append(_bar(i, close, spread=spread, volume=10.0 + i * 0.002))
    return bars


def _policy(kind: str) -> ArtifactRef:
    return ArtifactRef(kind=kind, id=f"{kind}_v1", version="1.0.0", sha256="0" * 64)


def _edge(a: str, ap: str, b: str, bp: str) -> PipelineEdge:
    return PipelineEdge(source_node=a, source_port=ap, target_node=b, target_port=bp)


def _runtime(component: str, **context):
    spec = StrategyRegistry().load_specification_from_yaml(
        f"configs/strategies/{component}_v1.yaml"
    )
    registered = StrategyRegistry().register_builtin(spec)
    ref = ArtifactRef(kind="strategy_manifest", id=component, version="1.0.0", sha256="0" * 64)
    pipeline = PipelineManifest(
        pipeline_id=f"pipe_{component.lower()}",
        version="1.0.0",
        nodes=(
            PipelineNode(node_id="ds_1", kind="dataset_input", output_port="MarketObservation"),
            PipelineNode(node_id=component, kind="ta", output_port="DecisionProposal"),
            PipelineNode(node_id="gate", kind="gate_veto", output_port="SignalIntent"),
            PipelineNode(node_id="sizing", kind="sizing", output_port="SignalIntent"),
            PipelineNode(node_id="exits", kind="exits", output_port="SignalIntent"),
        ),
        edges=(
            _edge("ds_1", "MarketObservation", component, "MarketObservation"),
            _edge(component, "DecisionProposal", "gate", "DecisionProposal"),
            _edge("gate", "SignalIntent", "sizing", "SignalIntent"),
            _edge("sizing", "SignalIntent", "exits", "SignalIntent"),
        ),
        component_refs=(ref,),
        dataset_timeframe_constraints={PAIR: ("1h",)},
        ensemble_parameters={},
        sizing_policy_ref=_policy("sizing_policy"),
        exit_policy_ref=_policy("exit_policy"),
        risk_policy_ref=_policy("risk_policy"),
        cost_policy_ref=_policy("cost_policy"),
        execution_policy_ref=_policy("execution_policy"),
    )
    plan = verify_runtime_plan(
        RuntimePlan(
            plan_id=f"plan_{component.lower()}",
            version="1.0.0",
            universe=(PAIR,),
            timeframe="1h",
            dataset_refs=(),
            pipeline_ref=ArtifactRef(
                kind="pipeline", id=pipeline.pipeline_id, version="1.0.0", sha256="0" * 64
            ),
            feature_schema_hash="0" * 64,
            ordered_feature_names=FEATURES_BY_COMPONENT[component],
            sizing_policy_ref=_policy("sizing_policy"),
            exit_policy_ref=_policy("exit_policy"),
            risk_policy_ref=_policy("risk_policy"),
            cost_policy_ref=_policy("cost_policy"),
            execution_policy_ref=_policy("execution_policy"),
            git_sha="0" * 40,
            environment_digest="env",
            seed=1,
        )
    )
    runtime = CandidateRuntime.load_plan(
        plan, pipeline=pipeline, strategy_resolver=lambda _ref: registered, **context
    )
    return runtime, plan


def _decide(runtime, plan, bars: list[MarketBar], index: int):
    window = bars[max(0, index - WINDOW) : index]
    state = RuntimeState(
        runtime_plan_digest=plan.plan_digest,
        feature_state=FeatureState(bars=tuple(window), digest=feature_state_digest(window)),
        exit_state=ExitState(),
    )
    bar = bars[index]
    event = CanonicalMarketEvent(
        event_id=f"e{index}", feed_id="f", sequence=index + 1, pair=PAIR,
        event_time=bar.close_time, available_at=bar.close_time, observation=bar,
    )
    return tuple(runtime.evaluate(event, state))


def _entries(runtime, plan, bars, indices):
    return [
        (i, d)
        for i in indices
        for d in _decide(runtime, plan, bars, i)
        if d.side == OrderSide.BUY
    ]


# -- registration ----------------------------------------------------------------------------


@pytest.mark.parametrize("component", ["C08", "C10", "S03", "S06"])
def test_component_is_runnable_with_a_governed_manifest(component: str) -> None:
    assert component in RUNNABLE_COMPONENTS
    manifest = StrategyService.builtin_manifest(f"BTC-{component}", pair=PAIR)
    assert manifest.timeframe_constraints == ("1h",)
    assert manifest.family


def test_c08_manifest_pins_the_owner_ema_periods_in_version_1_1_0() -> None:
    spec = StrategyRegistry().load_specification_from_yaml("configs/strategies/C08_v1.yaml")
    assert spec.version == "1.1.0"
    assert spec.parameters["ema_fast_period"] == 20
    assert spec.parameters["ema_slow_period"] == 50
    assert set(STRATEGY_FEATURE_COLUMNS["C08"]) >= {"daily_ema_fast", "four_hour_ema_slow"}


# -- S06 -------------------------------------------------------------------------------------


def test_s06_enters_only_after_listing_age_and_with_context() -> None:
    bars = _uptrend(120, 0.0008)
    indices = range(60, 120)
    old = _runtime("S06", listing_first_seen={PAIR: START - timedelta(days=400)})
    assert _entries(*old, bars, indices), "mature listing with clean history should enter"

    young = _runtime("S06", listing_first_seen={PAIR: START})
    assert _entries(*young, bars, indices) == []  # first candle = listing: age 5 days < 180

    unknown = _runtime("S06")
    assert _entries(*unknown, bars, indices) == []  # no listing context: abstain, never default


def test_s06_abstains_when_recent_history_has_holes() -> None:
    bars = _uptrend(120, 0.0008)
    holey = [b for i, b in enumerate(bars) if i not in (95, 100, 105)]
    runtime = _runtime("S06", listing_first_seen={PAIR: START - timedelta(days=400)})
    last = len(holey) - 1
    assert _decide(*runtime, holey, last) == ()  # 21/24 hourly slots present < 0.95


# -- S03 -------------------------------------------------------------------------------------


def test_s03_is_blocked_inside_the_pump_cooldown() -> None:
    bars = _uptrend(160, 0.0006)
    spike = 100
    bars[spike] = _bar(spike, float(bars[spike - 1].close) * 1.10, volume=900.0)
    for i in range(spike + 1, 160):
        bars[i] = _bar(i, float(bars[i - 1].close) * 1.0006, volume=10.0 + i * 0.002)
    runtime = _runtime("S03")
    for i in range(spike, spike + 25):
        assert _decide(*runtime, bars, i) == ()


# -- C08 -------------------------------------------------------------------------------------


def _c08_series() -> list[MarketBar]:
    # Drift beats the 0.05% bar spread, so closes keep breaking the previous 20-bar high.
    return _uptrend(24 * 70, 0.0015, spread=0.0005)


def test_c08_enters_when_daily_and_4h_trends_confirm_the_breakout() -> None:
    bars = _c08_series()
    ctx = build_mtf_context(bars)
    runtime = _runtime("C08", mtf_context=ctx)
    entries = _entries(*runtime, bars, range(len(bars) - 120, len(bars)))
    assert entries
    assert all(d.stop_loss is not None and d.stop_loss < d.limit_price for _, d in entries)


def test_c08_abstains_without_context_and_during_ema_warmup() -> None:
    bars = _c08_series()
    none = _runtime("C08")
    assert _entries(*none, bars, range(len(bars) - 60, len(bars))) == []
    runtime = _runtime("C08", mtf_context=build_mtf_context(bars))
    assert _entries(*runtime, bars, range(60, 24 * 40)) == []  # fewer than 50 closed days


def test_c08_future_bars_never_change_an_earlier_decision() -> None:
    bars = _c08_series()
    cut = len(bars) - 100
    changed = list(bars)
    for i in range(cut, len(changed)):
        changed[i] = _bar(i, 5.0 + i, spread=0.2, volume=1e6)
    base = _runtime("C08", mtf_context=build_mtf_context(bars))
    after = _runtime("C08", mtf_context=build_mtf_context(changed))
    for i in range(cut - 80, cut):
        assert _decide(*base, bars, i) == _decide(*after, changed, i)


# -- C10 -------------------------------------------------------------------------------------


def test_c10_routes_to_the_trend_member_in_a_bull_regime() -> None:
    bars = _uptrend(24 * 240, 0.0015, spread=0.0005)
    regimes = regimes_for_intraday_bars(bars)
    runtime = _runtime("C10", regimes=regimes)
    entries = _entries(*runtime, bars, range(len(bars) - 200, len(bars)))
    assert entries, "bull regime must hand the bar to the C01 trend member"
    assert all(d.strategy_id == "C10" for _, d in entries)


def test_c10_is_cash_without_a_regime_source() -> None:
    bars = _uptrend(24 * 240, 0.0015, spread=0.0005)
    runtime = _runtime("C10")
    assert _entries(*runtime, bars, range(len(bars) - 200, len(bars))) == []


def test_first_seen_helper_matches_replay_bars() -> None:
    assert first_seen_by_pair(_uptrend(5, 0.001)) == {PAIR: START}
