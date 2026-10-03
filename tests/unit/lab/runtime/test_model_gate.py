"""ADR-015: a registered model vetoes technical entries; it never adds entries or touches exits.

Real M01 bundle (portable_bundle_json_v2) trained on synthetic rows over the real registry feature
names, registered in a temporary ModelRegistry. No network, no live state.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.events import MarketBar
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.contracts.workbench import (
    ModelManifest,
    PipelineEdge,
    PipelineManifest,
    PipelineNode,
    RuntimePlan,
    verify_runtime_plan,
)
from indodax_lab.features.builder import build_feature_frame
from indodax_lab.models.artifacts import PortableBundle
from indodax_lab.models.m01_logistic import M01Config, M01LogisticTrainer
from indodax_lab.models.registry import FeatureFrame, ModelRegistry
from indodax_lab.runtime import (
    CandidateRuntime,
    CandidateRuntimeError,
    CanonicalMarketEvent,
    FeatureState,
    RuntimeState,
    feature_state_digest,
)
from indodax_lab.runtime.exits import ExitState, open_position
from indodax_lab.runtime.model_gate import GATE_WINDOW_BARS, default_feature_registry

PAIR = "btc_idr"
START = datetime(2024, 1, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)
FEATURES = (
    "log_ret_1_1h",
    "log_ret_6_1h",
    "log_ret_24_1h",
    "atr_pct_14_1h",
    "ema_ratio_20_50_1h",
    "bb_z_20_1h",
    "bb_width_20_1h",
    "rsi_centered_14_1h",
    "adx_14_1h",
    "volume_z_20_1h",
)


def _bar(index: int, close: float) -> MarketBar:
    open_time = START + HOUR * index
    c = Decimal(repr(round(close, 4)))
    return MarketBar(
        pair=PAIR,
        open_time=open_time,
        close_time=open_time + HOUR,
        open=c,
        high=c * Decimal("1.004"),
        low=c * Decimal("0.996"),
        close=c,
        base_volume=Decimal(str(10 + (index * 7) % 13)),
        quote_volume=Decimal("1000"),
    )


def _series(length: int, seed: int = 3) -> list[MarketBar]:
    rng = np.random.default_rng(seed)
    closes = 1000 * np.exp(np.cumsum(rng.normal(0, 0.01, length)))
    return [_bar(i, float(c)) for i, c in enumerate(closes)]


def _edge(source: str, sp: str, target: str, tp: str) -> PipelineEdge:
    return PipelineEdge(source_node=source, source_port=sp, target_node=target, target_port=tp)


def _policy(kind: str) -> ArtifactRef:
    return ArtifactRef(kind=kind, id=f"{kind}_v1", version="1.0.0", sha256="0" * 64)


def _model(tmp_path, *, features=FEATURES, model_id="M01_gate"):
    registry = ModelRegistry(tmp_path / "models")
    rng = np.random.default_rng(11)
    names = list(features)
    x = pd.DataFrame(rng.standard_normal((300, len(names))), columns=names)
    y = pd.Series([i % 2 for i in range(300)])
    trainer = M01LogisticTrainer(config=M01Config(model_id=model_id, version="1.0.0", max_iter=50, seed=5))
    fitted = trainer.train_and_calibrate(
        X_train=x.iloc[:240], y_train=y.iloc[:240], X_val=x.iloc[240:], y_val=y.iloc[240:],
        feature_names=names,
    )
    payload = PortableBundle.from_m01(bundle=fitted, trainer=trainer).to_bytes()
    bundle_ref = registry.put_bytes(payload, kind="model", artifact_id=f"{model_id}_bundle", version="1.0.0")
    manifest = ModelManifest(
        model_id=model_id, architecture="m01_logistic", version="1.0.0",
        artifact_refs=(bundle_ref,), ordered_feature_schema=tuple(names), universe=(PAIR,),
    )
    return registry, registry.register(manifest)


def _pipeline(model_ref: ArtifactRef, *, threshold: float | None, with_gate: bool = True) -> PipelineManifest:
    nodes = [
        PipelineNode(node_id="ds_1", kind="dataset_input", output_port="MarketObservation"),
        PipelineNode(node_id="feats", kind="indicators_features", output_port="FeatureFrame"),
        PipelineNode(node_id="C02", kind="ta", output_port="DecisionProposal"),
        PipelineNode(node_id=model_ref.id, kind="ml", output_port="ProbabilityVector"),
        PipelineNode(node_id="sizing", kind="sizing", output_port="SignalIntent"),
        PipelineNode(node_id="exits", kind="exits", output_port="SignalIntent"),
    ]
    edges = [
        _edge("ds_1", "MarketObservation", "feats", "MarketObservation"),
        _edge("ds_1", "MarketObservation", "C02", "MarketObservation"),
        _edge("feats", "FeatureFrame", model_ref.id, "FeatureFrame"),
        _edge("sizing", "SignalIntent", "exits", "SignalIntent"),
    ]
    if with_gate:
        nodes.append(PipelineNode(node_id="gate", kind="gate_veto", output_port="SignalIntent"))
        edges += [
            _edge("C02", "DecisionProposal", "gate", "DecisionProposal"),
            _edge(model_ref.id, "ProbabilityVector", "gate", "ProbabilityVector"),
            _edge("gate", "SignalIntent", "sizing", "SignalIntent"),
        ]
    else:
        edges.append(_edge("C02", "DecisionProposal", "sizing", "DecisionProposal"))
    strategy_ref = ArtifactRef(kind="strategy_manifest", id="C02", version="1.0.0", sha256="0" * 64)
    params = {} if threshold is None else {"veto_threshold": threshold}
    return PipelineManifest(
        pipeline_id="pipe_gate", version="1.0.0", nodes=tuple(nodes), edges=tuple(edges),
        component_refs=(strategy_ref, model_ref),
        dataset_timeframe_constraints={PAIR: ("1h",)}, ensemble_parameters=params,
        sizing_policy_ref=_policy("sizing_policy"), exit_policy_ref=_policy("exit_policy"),
        risk_policy_ref=_policy("risk_policy"), cost_policy_ref=_policy("cost_policy"),
        execution_policy_ref=_policy("execution_policy"),
    )


def _always_buy_strategy(_ref):
    def decide(frame):
        bar_close = frame.features.iloc[-1]["close"] if hasattr(frame, "features") else None
        return (
            SignalIntent(
                intent_id="raw0", decision_ts=frame.as_of, pair=PAIR, side=OrderSide.BUY,
                desired_qty=Decimal("0.01"), limit_price=Decimal("1000"),
                stop_loss=None, take_profit=None,
            ),
        )

    return SimpleNamespace(decide=decide, specification=SimpleNamespace(strategy_id="C02"))


def _plan() -> object:
    return verify_runtime_plan(
        RuntimePlan(
            plan_id="plan_gate", version="1.0.0", universe=(PAIR,), timeframe="1h", dataset_refs=(),
            pipeline_ref=ArtifactRef(kind="pipeline", id="pipe_gate", version="1.0.0", sha256="0" * 64),
            feature_schema_hash="0" * 64,
            ordered_feature_names=("ema_fast", "ema_slow", "atr_14", *FEATURES),
            sizing_policy_ref=_policy("sizing_policy"), exit_policy_ref=_policy("exit_policy"),
            risk_policy_ref=_policy("risk_policy"), cost_policy_ref=_policy("cost_policy"),
            execution_policy_ref=_policy("execution_policy"), git_sha="0" * 40,
            environment_digest="env", seed=1,
        )
    )


def _runtime(tmp_path, *, threshold: float | None = 0.01, with_gate: bool = True, features=FEATURES):
    registry, model_ref = _model(tmp_path, features=features)
    plan = _plan()
    runtime = CandidateRuntime.load_plan(
        plan, pipeline=_pipeline(model_ref, threshold=threshold, with_gate=with_gate),
        strategy_resolver=_always_buy_strategy, models=registry,
    )
    return runtime, registry, model_ref, plan


def _event(index: int, bar: MarketBar) -> CanonicalMarketEvent:
    return CanonicalMarketEvent(
        event_id=f"e{index}", feed_id="f", sequence=index + 1, pair=PAIR,
        event_time=bar.close_time, available_at=bar.close_time, observation=bar,
    )


def _state(plan, bars, exit_state=None, window: int = GATE_WINDOW_BARS) -> RuntimeState:
    window = bars[-window:]
    return RuntimeState(
        runtime_plan_digest=plan.plan_digest,
        feature_state=FeatureState(bars=tuple(window), digest=feature_state_digest(window)),
        exit_state=exit_state or ExitState(),
    )


def _evaluate(runtime, plan, bars, upto):
    """Evaluate bar ``upto`` with every earlier bar as feature state."""
    return runtime.evaluate_with_audit(_event(upto, bars[upto]), _state(plan, bars[:upto]))


def _entries(intents):
    return [i for i in intents if i.side == OrderSide.BUY]


def test_a_probability_above_the_threshold_lets_the_technical_entry_through(tmp_path):
    runtime, _, _, plan = _runtime(tmp_path, threshold=0.01)
    bars = _series(GATE_WINDOW_BARS + 20)
    intents, audit = _evaluate(runtime, plan, bars, len(bars) - 1)
    assert len(_entries(intents)) == 1
    assert audit[0].passed is True and audit[0].reason is None
    assert 0.0 < audit[0].probability < 1.0


def test_a_probability_below_the_threshold_vetoes_the_entry_with_its_audit(tmp_path):
    runtime, _, _, plan = _runtime(tmp_path, threshold=0.99)
    bars = _series(GATE_WINDOW_BARS + 20)
    intents, audit = _evaluate(runtime, plan, bars, len(bars) - 1)
    assert _entries(intents) == []
    assert audit[0].passed is False and audit[0].reason == "VETOED"
    assert audit[0].threshold == 0.99 and audit[0].probability is not None


def test_runtime_probability_matches_the_offline_prediction_on_the_same_rows(tmp_path):
    runtime, registry, model_ref, plan = _runtime(tmp_path)
    bars = _series(GATE_WINDOW_BARS + 30)
    frame = pd.DataFrame(
        {
            "pair": PAIR,
            "open_time": [b.open_time for b in bars],
            "close_time": [b.close_time for b in bars],
            "open": [float(b.open) for b in bars],
            "high": [float(b.high) for b in bars],
            "low": [float(b.low) for b in bars],
            "close": [float(b.close) for b in bars],
            "base_volume": [float(b.base_volume) for b in bars],
            "quote_volume": [float(b.quote_volume) for b in bars],
            "is_closed": True,
            "available_at": [b.close_time for b in bars],
        }
    )
    full = build_feature_frame(frame, registry=default_feature_registry(), dataset_snapshot_id="parity")
    predictor = registry.load_verified(model_ref)
    for upto in (len(bars) - 1, len(bars) - 10):
        row = full.iloc[upto]
        offline = predictor.predict_proba(
            FeatureFrame(feature_names=FEATURES, rows=(tuple(float(row[n]) for n in FEATURES),))
        ).probabilities[0]
        _, audit = _evaluate(runtime, plan, bars, upto)
        assert math.isclose(audit[0].probability, offline, abs_tol=1e-6)


def test_a_bar_inside_the_warmup_produces_no_entry_and_names_the_reason(tmp_path):
    runtime, _, _, plan = _runtime(tmp_path, threshold=0.01)
    bars = _series(30)
    intents, audit = _evaluate(runtime, plan, bars, len(bars) - 1)
    assert _entries(intents) == []
    assert audit[0].passed is False and audit[0].reason == "MODEL_FEATURES_WARMUP"
    assert audit[0].probability is None


def test_a_failing_predictor_blocks_the_entry_instead_of_falling_back_to_ta_only(tmp_path, monkeypatch):
    runtime, _, _, plan = _runtime(tmp_path, threshold=0.01)
    predictor = next(iter(runtime._gate.predictors.values()))  # noqa: SLF001 - fault injection
    monkeypatch.setattr(type(predictor), "predict_proba", lambda self, frame: (_ for _ in ()).throw(RuntimeError("boom")))
    bars = _series(GATE_WINDOW_BARS + 5)
    intents, audit = _evaluate(runtime, plan, bars, len(bars) - 1)
    assert _entries(intents) == []
    assert audit[0].reason.startswith("MODEL_GATE_BLOCKED")


def test_exits_are_never_gated(tmp_path):
    runtime, _, _, plan = _runtime(tmp_path, threshold=0.99)
    bars = _series(GATE_WINDOW_BARS + 5)
    held = open_position(
        ExitState(), pair=PAIR, strategy_id="C02", entry_price=Decimal("1000"),
        entry_atr=Decimal("5"), stop_loss=Decimal("999999"), qty=Decimal("0.01"),
    )
    intents, audit = runtime.evaluate_with_audit(
        _event(len(bars) - 1, bars[-1]), _state(plan, bars[:-1], exit_state=held)
    )
    assert audit[0].passed is False
    assert [i.side for i in intents] == [OrderSide.SELL]


def test_a_future_bar_cannot_change_an_earlier_decision(tmp_path):
    runtime, _, _, plan = _runtime(tmp_path)
    bars = _series(GATE_WINDOW_BARS + 40)
    perturbed = list(bars)
    for i in range(GATE_WINDOW_BARS + 25, len(perturbed)):
        perturbed[i] = _bar(i, 5.0)
    upto = GATE_WINDOW_BARS + 20
    a = _evaluate(runtime, plan, bars, upto)[1][0].probability
    b = _evaluate(runtime, plan, perturbed, upto)[1][0].probability
    assert a == b


def test_a_model_feature_the_registry_cannot_produce_is_refused_at_load(tmp_path):
    with pytest.raises(CandidateRuntimeError, match="RUNTIME_MODEL_FEATURE_UNAVAILABLE"):
        _runtime(tmp_path, features=("not_a_registry_feature", "log_ret_1_1h"))


def test_a_model_without_a_gate_node_is_refused_not_ignored(tmp_path):
    with pytest.raises(CandidateRuntimeError, match="RUNTIME_MODEL_GATE_MISSING"):
        _runtime(tmp_path, with_gate=False)


def test_a_gate_without_a_threshold_is_refused(tmp_path):
    with pytest.raises(CandidateRuntimeError, match="RUNTIME_VETO_THRESHOLD_REQUIRED"):
        _runtime(tmp_path, threshold=None)


def test_a_pipeline_without_models_has_no_gate_and_keeps_its_window(tmp_path):
    plan = _plan()
    strategy_ref = ArtifactRef(kind="strategy_manifest", id="C02", version="1.0.0", sha256="0" * 64)
    nodes = (
        PipelineNode(node_id="ds_1", kind="dataset_input", output_port="MarketObservation"),
        PipelineNode(node_id="C02", kind="ta", output_port="DecisionProposal"),
        PipelineNode(node_id="gate", kind="gate_veto", output_port="SignalIntent"),
    )
    manifest = PipelineManifest(
        pipeline_id="pipe_ta", version="1.0.0", nodes=nodes,
        edges=(_edge("ds_1", "MarketObservation", "C02", "MarketObservation"),
               _edge("C02", "DecisionProposal", "gate", "DecisionProposal")),
        component_refs=(strategy_ref,), dataset_timeframe_constraints={PAIR: ("1h",)},
        ensemble_parameters={}, sizing_policy_ref=_policy("sizing_policy"),
        exit_policy_ref=_policy("exit_policy"), risk_policy_ref=_policy("risk_policy"),
        cost_policy_ref=_policy("cost_policy"), execution_policy_ref=_policy("execution_policy"),
    )
    runtime = CandidateRuntime.load_plan(plan, pipeline=manifest, strategy_resolver=_always_buy_strategy)
    assert runtime.required_window is None


# -- review fixes: convergence warmup, context features, gaps, entries only -------------------


def test_a_tabular_model_abstains_until_its_features_have_converged(tmp_path):
    runtime, _, _, plan = _runtime(tmp_path, threshold=0.01)
    bars = _series(120)  # past the 50-bar indicator warmup, short of convergence
    intents, audit = _evaluate(runtime, plan, bars, len(bars) - 1)
    assert _entries(intents) == [] and audit[0].reason == "MODEL_FEATURES_WARMUP"


def test_a_model_on_context_features_is_refused_not_labelled_warmup(tmp_path):
    names = ("log_ret_1_1h", "beta_btc_168_1h")
    with pytest.raises(CandidateRuntimeError, match="RUNTIME_MODEL_FEATURE_UNAVAILABLE"):
        _runtime(tmp_path, features=names)


def test_a_hole_in_the_bars_abstains_with_a_named_gap(tmp_path):
    runtime, _, _, plan = _runtime(tmp_path, threshold=0.01)
    bars = _series(GATE_WINDOW_BARS + 20)
    holed = [b for i, b in enumerate(bars) if i != len(bars) - 5]
    intents, audit = runtime.evaluate_with_audit(
        _event(len(holed), holed[-1]), _state(plan, holed[:-1])
    )
    assert _entries(intents) == [] and audit[0].reason == "MODEL_FEATURES_GAP"


def test_only_entries_are_vetoed_other_sides_pass_through(tmp_path):
    runtime, registry, model_ref, plan = _runtime(tmp_path, threshold=0.99)

    def mixed(_ref):
        def decide(frame):
            def raw(side, tag):
                return SignalIntent(
                    intent_id=tag, decision_ts=frame.as_of, pair=PAIR, side=side,
                    desired_qty=Decimal("0.01"), limit_price=Decimal("1000"),
                    stop_loss=None, take_profit=None,
                )

            return [raw(OrderSide.BUY, "b"), raw(OrderSide.SELL, "s")]

        return SimpleNamespace(decide=decide, specification=SimpleNamespace(strategy_id="C02"))

    runtime = CandidateRuntime.load_plan(
        plan, pipeline=_pipeline(model_ref, threshold=0.99), strategy_resolver=mixed, models=registry
    )
    bars = _series(GATE_WINDOW_BARS + 20)
    intents, audit = _evaluate(runtime, plan, bars, len(bars) - 1)
    assert audit[0].passed is False
    assert [i.side for i in intents] == [OrderSide.SELL]


def _stream_probabilities(runtime, plan, bars):
    """Feed every bar in order with the rolling causal window a kernel keeps."""
    seen: list[MarketBar] = []
    trace = []
    for index, bar in enumerate(bars):
        if len(seen) >= 60:  # the technical strategy's own minimum history
            _, audit = runtime.evaluate_with_audit(_event(index, bar), _state(plan, seen))
            trace.append(audit[0].probability if audit else None)
        else:
            trace.append(None)
        seen.append(bar)
    return trace


def test_streaming_decisions_before_a_perturbed_bar_are_identical_and_after_it_differ(tmp_path):
    runtime, _, _, plan = _runtime(tmp_path)
    bars = _series(GATE_WINDOW_BARS + 60)
    cut = GATE_WINDOW_BARS + 30
    perturbed = list(bars)
    for i in range(cut, len(perturbed)):
        perturbed[i] = _bar(i, 5.0 + i)
    base = _stream_probabilities(runtime, plan, bars)
    changed = _stream_probabilities(runtime, plan, perturbed)
    assert base[:cut] == changed[:cut]
    assert any(p is not None for p in base[GATE_WINDOW_BARS - 1 : cut])  # the test is not vacuous
    assert base[cut + 1 :] != changed[cut + 1 :]


def _isolated_runtime(tmp_path, policy, shared=None):
    registry, model_ref = shared or _model(tmp_path)
    plan = _plan()
    runtime = CandidateRuntime.load_plan(
        plan, pipeline=_pipeline(model_ref, threshold=0.01), strategy_resolver=_always_buy_strategy,
        models=registry, model_isolation=policy,
    )
    return runtime, plan


def test_an_isolated_model_gives_the_same_probability_as_the_in_process_one(tmp_path):
    from indodax_lab.runtime.model_sandbox import IsolationPolicy

    plain, registry, model_ref, plan = _runtime(tmp_path)
    isolated, _ = _isolated_runtime(
        tmp_path, IsolationPolicy(deadline_ms=5000, memory_mb=1500), shared=(registry, model_ref)
    )
    try:
        bars = _series(GATE_WINDOW_BARS + 10)
        upto = GATE_WINDOW_BARS + 5
        a = _evaluate(plain, plan, bars, upto)[1][0].probability
        b = _evaluate(isolated, plan, bars, upto)[1][0].probability
        assert a == pytest.approx(b, abs=1e-12)
        report = isolated.isolation_report()
        assert report[0]["calls"] == 1 and report[0]["deadline_ms"] == 5000
    finally:
        isolated.close()


def test_a_model_that_misses_the_deadline_blocks_the_entry_with_a_named_reason(tmp_path):
    from indodax_lab.runtime.model_sandbox import IsolationPolicy

    isolated, plan = _isolated_runtime(tmp_path, IsolationPolicy(deadline_ms=0.001, memory_mb=1500))
    try:
        bars = _series(GATE_WINDOW_BARS + 10)
        intents, audit = _evaluate(isolated, plan, bars, GATE_WINDOW_BARS + 5)
        assert _entries(intents) == [], (audit, isolated.isolation_report())
        assert audit[0].passed is False and audit[0].reason == "MODEL_GATE_BLOCKED:ModelDeadlineError"
    finally:
        isolated.close()


def test_a_sandbox_worker_is_closed_when_the_gate_refuses_its_model(tmp_path, monkeypatch):
    import indodax_lab.runtime.model_sandbox as sandbox
    from indodax_lab.runtime.model_gate import ModelGate, ModelGateError
    from indodax_lab.runtime.model_sandbox import IsolationPolicy

    closed: list[str] = []

    class Slow:
        latency_ms = 1e6  # over the inference budget

        def close(self):
            closed.append("closed")

    monkeypatch.setattr(sandbox, "isolate", lambda models, ref, policy: Slow())
    registry, ref = _model(tmp_path)
    with pytest.raises(ModelGateError, match="RUNTIME_MODEL_OVER_BUDGET"):
        ModelGate.build(_pipeline(ref, threshold=0.4), registry, [ref], isolation=IsolationPolicy())
    assert closed == ["closed"]  # the worker that was started for it does not outlive the refusal
