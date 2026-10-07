"""Built-in strategies beyond C02/C07 run through the same candidate runtime (Phase 5).

Each component is built from its governed manifest, compiled into a runtime plan and streamed bar
by bar. What the runtime emits must equal what the strategy itself decides on the same rows, entries
must carry a protective stop, and a future bar must never change an earlier decision.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import numpy as np
import pytest

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.events import MarketBar
from indodax_lab.backtest.feature_replay import (
    CONTEXT_COMPONENTS,
    STRATEGY_FEATURE_COLUMNS,
    build_strategy_feature_rows,
)
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.contracts.workbench import (
    PipelineEdge,
    PipelineManifest,
    PipelineNode,
    RuntimePlan,
    verify_runtime_plan,
)
from indodax_lab.runtime import (
    CandidateRuntime,
    CanonicalMarketEvent,
    FeatureState,
    RuntimeState,
    feature_state_digest,
)
from indodax_lab.runtime.exits import ExitState
from indodax_lab.strategies.registry import StrategyRegistry, component_id_for_strategy
from indodax_lab.strategies.store import StrategyService

PAIR = "btc_idr"
START = datetime(2024, 1, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)
# Context-bound components (listing age, higher-timeframe EMAs) are driven in test_context_strategies.
COMPONENTS = tuple(sorted(set(STRATEGY_FEATURE_COLUMNS) - CONTEXT_COMPONENTS))
WINDOW = 50


def _bar(index: int, close: float, spread: float = 0.004, volume: float = 10.0) -> MarketBar:
    open_time = START + HOUR * index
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


def _series(length: int, seed: int) -> list[MarketBar]:
    """Calm drift, squeezes, volume bursts and dips, so every family sees its own setup.

    Every 120 bars a deterministic setup is laid down: wide bars on a flat close, five narrow bars
    (range contraction), then one wide breakout bar on heavy volume.
    """
    rng = np.random.default_rng(seed)
    close = 1000.0
    bars = []
    for i in range(length):
        slot = i % 120
        if 90 <= slot <= 114:
            narrow = slot >= 110
            close *= float(np.exp(rng.normal(0, 0.0004)))
            bars.append(_bar(i, close, spread=0.002 if narrow else 0.012, volume=10.0))
            continue
        if slot == 115:
            close *= 1.015
            bars.append(_bar(i, close, spread=0.012, volume=90.0))
            continue
        phase = (i // 60) % 4
        vol = (0.002, 0.012, 0.004, 0.02)[phase]
        drift = (0.0004, 0.0008, -0.0002, -0.0005)[phase]
        close *= float(np.exp(rng.normal(drift, vol)))
        burst = 6.0 if rng.random() < 0.08 else 1.0
        bars.append(_bar(i, close, spread=vol * 0.6, volume=10.0 * burst * float(rng.uniform(0.6, 1.4))))
    return bars


def _policy(kind: str) -> ArtifactRef:
    return ArtifactRef(kind=kind, id=f"{kind}_v1", version="1.0.0", sha256="0" * 64)


def _edge(a: str, ap: str, b: str, bp: str) -> PipelineEdge:
    return PipelineEdge(source_node=a, source_port=ap, target_node=b, target_port=bp)


def _runtime(component: str):
    spec = StrategyRegistry().load_specification_from_yaml(f"configs/strategies/{component}_v1.yaml")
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
            ordered_feature_names=STRATEGY_FEATURE_COLUMNS[component],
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
        plan, pipeline=pipeline, strategy_resolver=lambda _ref: registered
    )
    return runtime, plan, registered


def _event(index: int, bar: MarketBar) -> CanonicalMarketEvent:
    return CanonicalMarketEvent(
        event_id=f"e{index}", feed_id="f", sequence=index + 1, pair=PAIR,
        event_time=bar.close_time, available_at=bar.close_time, observation=bar,
    )


def _stream(runtime, plan, bars):
    seen: list[MarketBar] = []
    out = []
    for index, bar in enumerate(bars):
        window = seen[-WINDOW:]
        state = RuntimeState(
            runtime_plan_digest=plan.plan_digest,
            feature_state=FeatureState(bars=tuple(window), digest=feature_state_digest(window)),
            exit_state=ExitState(),
        )
        out.append(tuple(runtime.evaluate(_event(index, bar), state)))
        seen.append(bar)
    return out


@pytest.mark.parametrize("component", COMPONENTS)
def test_the_component_is_allowlisted_and_has_a_governed_manifest(component: str) -> None:
    assert component_id_for_strategy(f"BTC-{component}") == component
    manifest = StrategyService.builtin_manifest(f"BTC-{component}", pair=PAIR)
    assert manifest.timeframe_constraints == ("1h",)
    assert manifest.family


@pytest.mark.parametrize("component", COMPONENTS)
def test_the_runtime_emits_what_the_strategy_decides_and_every_entry_has_a_stop(component: str) -> None:
    runtime, plan, registered = _runtime(component)
    bars = _series(700, seed=7)
    decisions = _stream(runtime, plan, bars)
    entries = [(i, d) for i, row in enumerate(decisions) for d in row if d.side == OrderSide.BUY]
    assert entries, f"{component} never entered on a series built to trigger every family"
    assert all(d.stop_loss is not None and d.stop_loss < d.limit_price for _, d in entries)
    # Same decision straight from the strategy on the rows the runtime builds for that bar.
    index, intent = entries[0]
    window = bars[max(0, index - WINDOW) : index + 1]  # the kernel's window plus the event bar
    frame_rows = build_strategy_feature_rows(window, STRATEGY_FEATURE_COLUMNS[component])
    from indodax_lab.strategies.base import create_decision_frame

    direct = registered.decide(create_decision_frame(frame_rows, bars[index].close_time))
    assert [(d.side, d.desired_qty, d.limit_price, d.stop_loss) for d in direct] == [
        (intent.side, intent.desired_qty, intent.limit_price, intent.stop_loss)
    ]


@pytest.mark.parametrize("component", COMPONENTS)
def test_a_future_bar_never_changes_an_earlier_decision(component: str) -> None:
    runtime, plan, _ = _runtime(component)
    bars = _series(400, seed=3)
    cut = 300
    changed = list(bars)
    for i in range(cut, len(changed)):
        changed[i] = _bar(i, 3.0 + i, spread=0.2, volume=1e6)
    base = _stream(runtime, plan, bars)
    after = _stream(runtime, plan, changed)
    assert base[:cut] == after[:cut]


@pytest.mark.parametrize("component", ["C05", "C06", "C09"])
def test_an_ineligible_event_bar_never_lets_an_older_row_decide(component: str, monkeypatch) -> None:
    """Strategies that read the latest *eligible* row would otherwise replay an old signal."""
    import indodax_lab.backtest.feature_replay as replay

    runtime, plan, registered = _runtime(component)
    bars = _series(300, seed=7)
    real = replay.build_strategy_feature_rows

    def last_row_ineligible(window, features, **context):
        frame = real(window, features, **context)
        frame.loc[frame.index[-1], "eligible"] = False
        return frame

    stale = SimpleNamespace(
        decide=lambda frame: [
            SignalIntent(
                intent_id="stale", decision_ts=frame.as_of, pair=PAIR, side=OrderSide.BUY,
                desired_qty=Decimal("0.1"), limit_price=Decimal("1"), stop_loss=Decimal("0.5"),
            )
        ],
        specification=registered.specification,
    )
    monkeypatch.setattr(runtime, "_strategy", stale)
    monkeypatch.setattr(replay, "build_strategy_feature_rows", last_row_ineligible)
    decisions = _stream(runtime, plan, bars[:120])
    assert all(not row for row in decisions)
