"""Unit tests for APP-11: Causal regime contract and C07 runtime feature resolution."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pandas as pd
import pytest
from pydantic import ValidationError

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.events import MarketBar
from indodax_lab.backtest.feature_replay import (
    C07_FEATURE_COLUMNS,
    build_c07_feature_rows,
)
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
    CandidateRuntimeError,
    CanonicalMarketEvent,
    FeatureState,
    RuntimeState,
    feature_state_digest,
)
from indodax_lab.runtime.regime import (
    CausalRegimeObservation,
    RegimeContractError,
    RegimeState,
)
from indodax_lab.strategies.base import create_decision_frame
from indodax_lab.strategies.c07 import c07_decide, load_c07_specification
from indodax_lab.strategies.registry import StrategyRegistry

_PAIR = "btc_idr"
_HERE = datetime(2021, 1, 1, 0, 0, tzinfo=UTC)
_INTERVAL = timedelta(hours=1)


def _bar(
    index: int,
    close: float,
    *,
    low: float | None = None,
    high: float | None = None,
) -> MarketBar:
    t = _HERE + _INTERVAL * index
    c = Decimal(str(close))
    return MarketBar(
        pair=_PAIR,
        open_time=t,
        close_time=t + _INTERVAL,
        open=c,
        high=Decimal(str(high if high is not None else close * 1.002)),
        low=Decimal(str(low if low is not None else close * 0.998)),
        close=c,
        base_volume=Decimal("1.5"),
        quote_volume=Decimal("150000"),
    )


def test_regime_contract_validates_utc_and_temporal_order() -> None:
    now = datetime.now(UTC)
    obs = CausalRegimeObservation(
        observation_id="reg_01",
        pair="btc_idr",
        regime=RegimeState.SIDEWAYS,
        source="model.m03",
        policy_or_model_id="M03:1.0.0",
        as_of=now,
        available_at=now + timedelta(seconds=5),
        freshness="FRESH",
    )
    assert obs.is_causally_available(now + timedelta(seconds=5))
    assert not obs.is_causally_available(now + timedelta(seconds=4))

    # Reject non-UTC
    naive_dt = datetime(2026, 1, 1, 0, 0)
    with pytest.raises((RegimeContractError, ValidationError), match="UTC"):
        CausalRegimeObservation(
            observation_id="reg_bad_tz",
            pair="btc_idr",
            regime=RegimeState.SIDEWAYS,
            source="model.m03",
            policy_or_model_id="M03:1.0.0",
            as_of=naive_dt,
            available_at=now,
            freshness="FRESH",
        )

    # Reject lookahead available_at < as_of
    with pytest.raises(
        (RegimeContractError, ValidationError),
        match="AVAILABLE_AT_CANNOT_PRECEDE_AS_OF",
    ):
        CausalRegimeObservation(
            observation_id="reg_bad_causal",
            pair="btc_idr",
            regime=RegimeState.SIDEWAYS,
            source="model.m03",
            policy_or_model_id="M03:1.0.0",
            as_of=now,
            available_at=now - timedelta(seconds=1),
            freshness="FRESH",
        )


def test_build_c07_feature_rows_with_regime() -> None:
    bars = [
        _bar(i, 100.0 + (i % 2) * 0.5, low=99.0 + (i % 2) * 0.5, high=101.0 + (i % 2) * 0.5)
        for i in range(50)
    ]
    # Add a dip at the end
    bars.append(_bar(50, 80.0, low=79.0, high=81.0))

    close_time = bars[-1].close_time
    regimes = [
        CausalRegimeObservation(
            observation_id="reg_01",
            pair=_PAIR,
            regime=RegimeState.SIDEWAYS,
            source="model.m03",
            policy_or_model_id="M03:1.0.0",
            as_of=close_time,
            available_at=close_time,
            freshness="FRESH",
        )
    ]

    df = build_c07_feature_rows(bars, regimes=regimes)
    assert "regime" in df.columns
    assert "bb_width" in df.columns
    assert "rsi_14" in df.columns
    assert "adx_14" in df.columns
    assert "di_spread_14" in df.columns
    last_row = df.iloc[-1]
    assert last_row["regime"] == "sideways"


def test_c07_abstains_when_regime_is_missing() -> None:
    bars = [
        _bar(i, 100.0 + (i % 2) * 0.5, low=99.0 + (i % 2) * 0.5, high=101.0 + (i % 2) * 0.5)
        for i in range(50)
    ]
    bars.append(_bar(50, 80.0, low=79.0, high=81.0))

    # No regimes supplied -> regime column should be None / pd.NA
    df = build_c07_feature_rows(bars, regimes=[])
    last_row = df.iloc[-1]
    is_missing = (
        last_row["regime"] is None
        or pd.isna(last_row["regime"])
        or last_row["regime"] == "unknown"
    )
    assert is_missing

    # Evaluate with C07 decide
    spec = load_c07_specification()
    as_of = bars[-1].close_time
    frame = create_decision_frame(features=df, as_of=as_of)
    intents = c07_decide(frame, spec)
    # Must abstain because regime is missing (never default to sideways)
    assert len(intents) == 0


def test_c07_abstains_when_regime_is_future_or_stale() -> None:
    bars = [
        _bar(i, 100.0 + (i % 2) * 0.5, low=99.0 + (i % 2) * 0.5, high=101.0 + (i % 2) * 0.5)
        for i in range(50)
    ]
    bars.append(_bar(50, 80.0, low=79.0, high=81.0))
    close_time = bars[-1].close_time

    # Regime available in the future relative to bar close
    future_regime = CausalRegimeObservation(
        observation_id="reg_future",
        pair=_PAIR,
        regime=RegimeState.SIDEWAYS,
        source="model.m03",
        policy_or_model_id="M03:1.0.0",
        as_of=close_time,
        available_at=close_time + timedelta(seconds=1),
        freshness="FRESH",
    )
    df = build_c07_feature_rows(bars, regimes=[future_regime])
    last_row = df.iloc[-1]
    assert pd.isna(last_row["regime"]) or last_row["regime"] is None

    spec = load_c07_specification()
    frame = create_decision_frame(features=df, as_of=close_time)
    intents = c07_decide(frame, spec)
    assert len(intents) == 0


def test_c07_produces_intent_when_regime_is_valid_sideways() -> None:
    bars = [
        _bar(i, 100.0 + (i % 2) * 0.5, low=99.0 + (i % 2) * 0.5, high=101.0 + (i % 2) * 0.5)
        for i in range(50)
    ]
    bars.append(_bar(50, 80.0, low=79.0, high=81.0))
    close_time = bars[-1].close_time

    valid_regime = CausalRegimeObservation(
        observation_id="reg_valid",
        pair=_PAIR,
        regime=RegimeState.SIDEWAYS,
        source="model.m03",
        policy_or_model_id="M03:1.0.0",
        as_of=close_time,
        available_at=close_time,
        freshness="FRESH",
    )
    df = build_c07_feature_rows(bars, regimes=[valid_regime])
    spec = load_c07_specification()
    frame = create_decision_frame(features=df, as_of=close_time)
    intents = c07_decide(frame, spec)
    assert len(intents) == 1
    intent = intents[0]
    assert intent.side == OrderSide.BUY
    assert intent.pair == _PAIR


# ---------------------------------------------------------------------------
# CandidateRuntime + C07 Integration Tests
# ---------------------------------------------------------------------------


def _policy_ref(kind: str) -> ArtifactRef:
    return ArtifactRef(kind=kind, id=f"{kind}_v1", version="1.0.0", sha256="0" * 64)


def _c07_strategy_resolver(ref: ArtifactRef):
    if ref.id == "C07":
        spec = load_c07_specification()
        return StrategyRegistry().register_builtin(spec)
    raise KeyError(f"unknown strategy ref {ref}")


def _c07_pipeline(strategy_ref: ArtifactRef) -> PipelineManifest:
    nodes = (
        PipelineNode(node_id="ds_1", kind="dataset_input", output_port="MarketObservation"),
        PipelineNode(node_id="C07", kind="ta", output_port="DecisionProposal"),
        PipelineNode(node_id="gate", kind="gate_veto", output_port="SignalIntent"),
        PipelineNode(node_id="sizing", kind="sizing", output_port="SignalIntent"),
        PipelineNode(node_id="exits", kind="exits", output_port="SignalIntent"),
    )
    edges = (
        PipelineEdge(
            source_node="ds_1",
            source_port="MarketObservation",
            target_node="C07",
            target_port="MarketObservation",
        ),
        PipelineEdge(
            source_node="C07",
            source_port="DecisionProposal",
            target_node="gate",
            target_port="DecisionProposal",
        ),
        PipelineEdge(
            source_node="gate",
            source_port="SignalIntent",
            target_node="sizing",
            target_port="SignalIntent",
        ),
        PipelineEdge(
            source_node="sizing",
            source_port="SignalIntent",
            target_node="exits",
            target_port="SignalIntent",
        ),
    )
    return PipelineManifest(
        pipeline_id="pipe_c07",
        version="1.0.0",
        nodes=nodes,
        edges=edges,
        component_refs=(strategy_ref,),
        dataset_timeframe_constraints={_PAIR: ("1h",)},
        ensemble_parameters={},
        sizing_policy_ref=_policy_ref("sizing_policy"),
        exit_policy_ref=_policy_ref("exit_policy"),
        risk_policy_ref=_policy_ref("risk_policy"),
        cost_policy_ref=_policy_ref("cost_policy"),
        execution_policy_ref=_policy_ref("execution_policy"),
    )


def _c07_runtime_plan(*, ordered_features=C07_FEATURE_COLUMNS):
    return RuntimePlan(
        plan_id="plan_c07",
        version="1.0.0",
        universe=(_PAIR,),
        timeframe="1h",
        dataset_refs=(),
        pipeline_ref=ArtifactRef(
            kind="pipeline", id="pipe_c07", version="1.0.0", sha256="0" * 64
        ),
        feature_schema_hash="0" * 64,
        ordered_feature_names=tuple(ordered_features),
        sizing_policy_ref=_policy_ref("sizing_policy"),
        exit_policy_ref=_policy_ref("exit_policy"),
        risk_policy_ref=_policy_ref("risk_policy"),
        cost_policy_ref=_policy_ref("cost_policy"),
        execution_policy_ref=_policy_ref("execution_policy"),
        git_sha="0" * 40,
        environment_digest="env",
        seed=42,
    )


def _c07_event(sequence: int, bar: MarketBar) -> CanonicalMarketEvent:
    return CanonicalMarketEvent(
        event_id=f"evt_c07_{sequence}",
        feed_id="feed_btc_idr",
        sequence=sequence,
        pair=bar.pair,
        event_time=bar.close_time,
        available_at=bar.close_time,
        observation=bar,
    )


def test_candidate_runtime_c07_evaluates_with_valid_regime() -> None:
    strat_ref = ArtifactRef(kind="strategy_manifest", id="C07", version="1.0.0", sha256="0" * 64)
    plan = verify_runtime_plan(_c07_runtime_plan())
    pipe = _c07_pipeline(strat_ref)

    bars = [
        _bar(i, 100.0 + (i % 2) * 0.5, low=99.0 + (i % 2) * 0.5, high=101.0 + (i % 2) * 0.5)
        for i in range(50)
    ]
    bars.append(_bar(50, 80.0, low=79.0, high=81.0))
    close_time = bars[-1].close_time

    valid_regime = CausalRegimeObservation(
        observation_id="reg_c07_valid",
        pair=_PAIR,
        regime=RegimeState.SIDEWAYS,
        source="model.m03",
        policy_or_model_id="M03:1.0.0",
        as_of=close_time,
        available_at=close_time,
        freshness="FRESH",
    )

    runtime = CandidateRuntime.load_plan(
        plan,
        pipeline=pipe,
        strategy_resolver=_c07_strategy_resolver,
        regimes=[valid_regime],
    )

    state = RuntimeState(
        runtime_plan_digest=plan.plan_digest,
        feature_state=FeatureState(bars=tuple(bars[:-1]), digest=feature_state_digest(bars[:-1])),
    )
    event = _c07_event(len(bars), bars[-1])
    intents = runtime.evaluate(event, state)

    assert len(intents) == 1
    intent = intents[0]
    assert intent.side == OrderSide.BUY
    assert intent.pair == _PAIR
    assert intent.strategy_id == "C07"


def test_candidate_runtime_c07_abstains_when_regime_is_missing() -> None:
    strat_ref = ArtifactRef(kind="strategy_manifest", id="C07", version="1.0.0", sha256="0" * 64)
    plan = verify_runtime_plan(_c07_runtime_plan())
    pipe = _c07_pipeline(strat_ref)

    bars = [
        _bar(i, 100.0 + (i % 2) * 0.5, low=99.0 + (i % 2) * 0.5, high=101.0 + (i % 2) * 0.5)
        for i in range(50)
    ]
    bars.append(_bar(50, 80.0, low=79.0, high=81.0))

    # No regimes supplied -> must abstain
    runtime = CandidateRuntime.load_plan(
        plan,
        pipeline=pipe,
        strategy_resolver=_c07_strategy_resolver,
        regimes=[],
    )

    state = RuntimeState(
        runtime_plan_digest=plan.plan_digest,
        feature_state=FeatureState(bars=tuple(bars[:-1]), digest=feature_state_digest(bars[:-1])),
    )
    event = _c07_event(len(bars), bars[-1])
    intents = runtime.evaluate(event, state)

    assert intents == ()


def test_candidate_runtime_c07_rejects_on_downtrend_regime() -> None:
    strat_ref = ArtifactRef(kind="strategy_manifest", id="C07", version="1.0.0", sha256="0" * 64)
    plan = verify_runtime_plan(_c07_runtime_plan())
    pipe = _c07_pipeline(strat_ref)

    bars = [
        _bar(i, 100.0 + (i % 2) * 0.5, low=99.0 + (i % 2) * 0.5, high=101.0 + (i % 2) * 0.5)
        for i in range(50)
    ]
    bars.append(_bar(50, 80.0, low=79.0, high=81.0))
    close_time = bars[-1].close_time

    # Downtrend regime -> strictly rejects knife-catching
    downtrend_regime = CausalRegimeObservation(
        observation_id="reg_c07_downtrend",
        pair=_PAIR,
        regime=RegimeState.DOWNTREND,
        source="model.m03",
        policy_or_model_id="M03:1.0.0",
        as_of=close_time,
        available_at=close_time,
        freshness="FRESH",
    )

    runtime = CandidateRuntime.load_plan(
        plan,
        pipeline=pipe,
        strategy_resolver=_c07_strategy_resolver,
        regimes=[downtrend_regime],
    )

    state = RuntimeState(
        runtime_plan_digest=plan.plan_digest,
        feature_state=FeatureState(bars=tuple(bars[:-1]), digest=feature_state_digest(bars[:-1])),
    )
    event = _c07_event(len(bars), bars[-1])
    intents = runtime.evaluate(event, state)

    assert intents == ()


def test_candidate_runtime_c07_feature_schema_mismatch() -> None:
    strat_ref = ArtifactRef(kind="strategy_manifest", id="C07", version="1.0.0", sha256="0" * 64)
    # Plan declares insufficient features for C07
    bad_plan = verify_runtime_plan(_c07_runtime_plan(ordered_features=("close", "bb_width")))
    pipe = _c07_pipeline(strat_ref)

    bars = [_bar(i, 100.0) for i in range(30)]

    runtime = CandidateRuntime.load_plan(
        bad_plan,
        pipeline=pipe,
        strategy_resolver=_c07_strategy_resolver,
    )

    state = RuntimeState(
        runtime_plan_digest=bad_plan.plan_digest,
        feature_state=FeatureState(bars=tuple(bars[:-1]), digest=feature_state_digest(bars[:-1])),
    )
    event = _c07_event(len(bars), bars[-1])

    with pytest.raises(CandidateRuntimeError, match="RUNTIME_FEATURE_SCHEMA_MISMATCH"):
        runtime.evaluate(event, state)


def test_candidate_runtime_c07_reads_regimes_from_a_live_context_provider() -> None:
    """Forward shadow: context grows with closed bars, so it is read per event, not frozen."""
    strat_ref = ArtifactRef(kind="strategy_manifest", id="C07", version="1.0.0", sha256="0" * 64)
    plan = verify_runtime_plan(_c07_runtime_plan())
    pipe = _c07_pipeline(strat_ref)
    bars = [
        _bar(i, 100.0 + (i % 2) * 0.5, low=99.0 + (i % 2) * 0.5, high=101.0 + (i % 2) * 0.5)
        for i in range(50)
    ]
    bars.append(_bar(50, 80.0, low=79.0, high=81.0))
    close_time = bars[-1].close_time
    regime = CausalRegimeObservation(
        observation_id="reg_live",
        pair=_PAIR,
        regime=RegimeState.SIDEWAYS,
        source="daily_adx_ema200",
        policy_or_model_id="regime-daily-adx-ema200-v1",
        as_of=close_time,
        available_at=close_time,
        freshness="FRESH",
    )
    known: list = []
    asked: list[str] = []

    def provider(pair: str) -> dict:
        asked.append(pair)
        return {"regimes": list(known)}

    runtime = CandidateRuntime.load_plan(
        plan, pipeline=pipe, strategy_resolver=_c07_strategy_resolver, context_provider=provider
    )
    state = RuntimeState(
        runtime_plan_digest=plan.plan_digest,
        feature_state=FeatureState(bars=tuple(bars[:-1]), digest=feature_state_digest(bars[:-1])),
    )
    event = _c07_event(len(bars), bars[-1])
    assert runtime.evaluate(event, state) == ()  # nothing known yet: abstain
    known.append(regime)
    intents = runtime.evaluate(event, state)
    assert len(intents) == 1 and intents[0].side == OrderSide.BUY
    assert asked == [_PAIR, _PAIR]
