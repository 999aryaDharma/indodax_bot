"""Shared candidate runtime evaluator (RP-02).

One verified evaluator independent of venue, training and ambient clock.
``CandidateRuntime`` consumes a verified ``RuntimePlan`` (historical
bootstrap) or ``VerifiedCandidate`` (forward shadow/production) and
evaluates canonical market events into deterministic ``SignalIntent``
tuples.

Guarantees (CONTRACTS.md / ADR-002):
- Same candidate/event/state gives identical intent bytes (content-derived
  intent IDs; no ambient clock, no dict-order dependence).
- Future rows cannot alter past decisions (causal availability; no bfill).
- Feature/model mismatch rejects before any decision is emitted.
- Missing declared model artifacts BLOCK; the evaluator never degrades to a
  TA-only intent.
- Candidate stop and exit state share identical semantics before
  environment-specific venue effects.

Clock, data and model inference are injected through declared ports; the
evaluator never submits an order and never reads a wall clock.
"""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from collections.abc import Callable, Mapping, Sequence
from datetime import timedelta
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.contracts.identity import ArtifactRef, canonical_bytes, manifest_digest
from indodax_lab.contracts.workbench import (
    PipelineManifest,
    VerifiedCandidate,
    VerifiedRuntimePlan,
)
from indodax_lab.models.registry import ModelRegistry, ModelRegistryError
from indodax_lab.runtime.exits import (
    ExitDecision,
    ExitState,
    exit_decisions,
)
from indodax_lab.runtime.model_gate import (
    TA_WINDOW_BARS,
    GateAudit,
    ModelGate,
    ModelGateError,
)
from indodax_lab.strategies.base import RegisteredStrategy, create_decision_frame

# ---------------------------------------------------------------------------
# Errors — fail-closed, ``<CODE>: <detail>`` messages
# ---------------------------------------------------------------------------


class CandidateRuntimeError(Exception):
    """Base error for candidate runtime rejections."""

    code: str = "CANDIDATE_RUNTIME_ERROR"

    def __init__(self, detail: str) -> None:
        super().__init__(f"{self.code}: {detail}")


# ---------------------------------------------------------------------------
# Canonical market event (fields fixed in CONTRACTS.md)
# ---------------------------------------------------------------------------


def _ensure_utc(dt: object, field_name: str) -> object:
    if not hasattr(dt, "tzinfo") or dt.tzinfo is None or dt.utcoffset() != timedelta(0):
        raise ValueError(f"UTC_TIMEZONE_AWARE_REQUIRED:{field_name}")
    return dt


class CanonicalMarketEvent(BaseModel):
    """Immutable canonical market event with content-derived identity.

    ``available_at`` may not exceed ``event_time`` (UTC availability cannot
    exceed evaluation time). ``sequence`` is the durable local feed position.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: str
    feed_id: str
    sequence: int
    pair: str
    event_time: object
    available_at: object
    observation: Any
    quality_ref: str | None = None

    @field_validator("event_time", "available_at")
    @classmethod
    def _utc(cls, value: object, info: Any) -> object:
        return _ensure_utc(value, str(info.field_name))

    @field_validator("sequence")
    @classmethod
    def _positive_sequence(cls, value: int) -> int:
        if value < 1:
            raise ValueError("EVENT_SEQUENCE_MUST_BE_POSITIVE")
        return value


# ---------------------------------------------------------------------------
# Runtime state (fields fixed in CONTRACTS.md)
# ---------------------------------------------------------------------------


class PositionSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    pair: str
    qty: Decimal


class PortfolioSnapshot(BaseModel):
    """Minimal portfolio snapshot carried by the runtime state."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    cash: Decimal
    positions: tuple[PositionSnapshot, ...] = ()
    revision: int = 0


class MarketCursor(BaseModel):
    """Durable local feed cursor."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    feed_id: str
    last_event_id: str
    last_sequence: int


class FeatureState(BaseModel):
    """Bounded causal closed-bar window backing feature evaluation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bars: tuple[Any, ...] = ()
    regimes: tuple[Any, ...] = ()
    digest: str = ""


class RuntimeState(BaseModel):
    """Immutable runtime state consumed by ``CandidateRuntime.evaluate``.

    Contains runtime-plan digest, optional candidate digest (required in
    forward shadow/production), portfolio snapshot/revision, feature/exit
    state, risk snapshot/revision, market cursor and runtime policy digests.
    It carries no API credentials and no concrete live client.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    runtime_plan_digest: str
    candidate_digest: str | None = None
    portfolio: PortfolioSnapshot | None = None
    feature_state: FeatureState | None = None
    exit_state: ExitState | None = None
    risk_snapshot_digest: str | None = None
    risk_revision: int = 0
    market_cursor: MarketCursor | None = None
    runtime_policy_digests: dict[str, str] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Content-derived identity
# ---------------------------------------------------------------------------


def intent_id(plan_digest: str, event_id: str, output_node: str, ordinal: int) -> str:
    """Deterministic intent ID: runtime-plan digest + event ID + output node + ordinal.

    The candidate digest is deliberately NOT part of intent identity, so
    packaging completed evidence cannot change decision identity.
    """
    payload = {
        "plan_digest": plan_digest,
        "event_id": event_id,
        "output_node": output_node,
        "ordinal": ordinal,
    }
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


_BAR_BYTES_LIMIT = 8192
_bar_bytes_cache: OrderedDict[int, tuple[Any, bytes]] = OrderedDict()


def _bar_bytes(bar: Any) -> bytes:
    """Canonical bytes of one bar, cached by identity (the entry keeps the bar alive, so an
    identity can never be reused by another object while it is cached)."""
    key = id(bar)
    hit = _bar_bytes_cache.get(key)
    if hit is not None and hit[0] is bar:
        return hit[1]
    data = canonical_bytes(bar)
    _bar_bytes_cache[key] = (bar, data)
    if len(_bar_bytes_cache) > _BAR_BYTES_LIMIT:
        _bar_bytes_cache.popitem(last=False)
    return data


def feature_state_digest(bars: Sequence[Any]) -> str:
    """Content digest of the causal closed-bar feature window.

    Defined as ``sha256(canonical_bytes(tuple(bars)))``. The canonical encoding of a sequence of
    models is the JSON array of their own canonical encodings, so it is assembled from per-bar
    bytes that are computed once per bar instead of once per window.
    """
    items = tuple(bars)
    if all(isinstance(item, BaseModel) for item in items):
        return hashlib.sha256(b"[" + b",".join(_bar_bytes(item) for item in items) + b"]").hexdigest()
    return hashlib.sha256(canonical_bytes(items)).hexdigest()


# C02 and C07 feature columns produced by the feature replay extension.
# Strategies whose rows come from the C07 family builder, which carries the causal daily regime.
_REGIME_COMPONENTS = ("C07", "C10", "C13")
_C02_FEATURE_COLUMNS = ("ema_fast", "ema_slow", "atr_14")
_C07_FEATURE_COLUMNS = (
    "close",
    "bb_width",
    "bb_z",
    "rsi_14",
    "adx_14",
    "di_spread_14",
    "regime",
    "atr_14",
)


# ---------------------------------------------------------------------------
# Candidate runtime
# ---------------------------------------------------------------------------


class CandidateRuntime:
    """Verified evaluator bound to one runtime plan (and optional candidate).

    Immutable and stateless: ``evaluate`` is a pure function of ``(event,
    state)``. Strategy and model inference are injected through declared
    ports at construction time.
    """

    def __init__(
        self,
        *,
        plan: VerifiedRuntimePlan,
        candidate: VerifiedCandidate | None = None,
        pipeline: PipelineManifest | None = None,
        strategy_resolver: Callable[[ArtifactRef], RegisteredStrategy] | None = None,
        models: ModelRegistry | None = None,
        regimes: Sequence[Any] | None = None,
        listing_first_seen: Mapping[str, Any] | None = None,
        mtf_context: Mapping[str, Mapping[str, Any]] | None = None,
        feature_registry: Any | None = None,
        model_isolation: Any | None = None,
        context_provider: Callable[[str], Mapping[str, Any]] | None = None,
    ) -> None:
        self._plan = plan
        self._candidate = candidate
        self._pipeline = pipeline
        self._models = models
        self._regimes = tuple(regimes) if regimes is not None else ()
        # E1 context the bar window cannot supply: first-candle time per pair (S06 listing age)
        # and closed daily / 4h EMA tables per pair (C08). Absent context -> rows ineligible.
        self._listing_first_seen = dict(listing_first_seen or {})
        self._mtf_context = {pair: dict(tables) for pair, tables in (mtf_context or {}).items()}
        # Forward shadow: the same context, rebuilt from the closed bars seen so far and read per
        # event (keys `regimes`, `listing_first_seen`, `mtf_context` for that pair). It adds to the
        # static context above; the feature builders still drop anything not yet available.
        self._context_provider = context_provider

        # Verify candidate/package linkage before any evaluation.
        if candidate is not None:
            if candidate.candidate_digest != manifest_digest(candidate.candidate):
                raise CandidateRuntimeError(
                    "CANDIDATE_DIGEST_MISMATCH: candidate wrapper digest does not match "
                    "candidate manifest bytes"
                )
            ref = candidate.candidate.runtime_plan_ref
            if (
                ref.sha256 != plan.plan_digest
                or ref.id != plan.plan.plan_id
                or ref.version != plan.plan.version
            ):
                raise CandidateRuntimeError(
                    "CANDIDATE_PLAN_LINKAGE_MISMATCH: candidate runtime_plan_ref does not "
                    "bind the verified runtime plan"
                )

        # Resolve registered pipeline nodes once by digest (strategy + models).
        self._strategy = self._resolve_strategy(pipeline, strategy_resolver)
        self._model_refs = self._verify_models(pipeline, models)
        try:
            self._gate = ModelGate.build(
                pipeline, models, self._model_refs, feature_registry=feature_registry,
                isolation=model_isolation,
            )
        except ModelGateError as exc:
            raise CandidateRuntimeError(str(exc)) from exc
        if self._gate is not None:
            absent = [
                name
                for name in self._gate.required_features
                if name not in self._plan.plan.ordered_feature_names
            ]
            if absent:
                self._gate.close()  # sandbox workers must not outlive a runtime that never loaded
                raise CandidateRuntimeError(
                    f"RUNTIME_FEATURE_SCHEMA_MISMATCH: plan ordered feature schema lacks the "
                    f"model features {absent}"
                )

    # -- loading ------------------------------------------------------------

    @classmethod
    def load_plan(
        cls,
        plan: VerifiedRuntimePlan,
        **dependencies: Any,
    ) -> CandidateRuntime:
        """Historical bootstrap entry: evaluate from a verified RuntimePlan."""
        return cls(plan=plan, candidate=None, **dependencies)

    @classmethod
    def load(
        cls,
        candidate: VerifiedCandidate,
        *,
        plan: VerifiedRuntimePlan | None = None,
        plan_resolver: Callable[[ArtifactRef], VerifiedRuntimePlan] | None = None,
        **dependencies: Any,
    ) -> CandidateRuntime:
        """Forward/production entry: verify the candidate wrapper, then delegate.

        The candidate's ``runtime_plan_ref`` must resolve to the same verified
        runtime plan; linkage is verified before the evaluator is constructed.
        """
        if candidate.candidate_digest != manifest_digest(candidate.candidate):
            raise CandidateRuntimeError(
                "CANDIDATE_DIGEST_MISMATCH: candidate wrapper digest does not match "
                "candidate manifest bytes"
            )
        ref = candidate.candidate.runtime_plan_ref
        resolved = plan
        if resolved is None and plan_resolver is not None:
            resolved = plan_resolver(ref)
        if resolved is None:
            raise CandidateRuntimeError(
                "CANDIDATE_PLAN_UNRESOLVED: candidate runtime_plan_ref cannot be resolved "
                "to a verified runtime plan"
            )
        if (
            resolved.plan_digest != ref.sha256
            or resolved.plan.plan_id != ref.id
            or resolved.plan.version != ref.version
        ):
            raise CandidateRuntimeError(
                "CANDIDATE_PLAN_LINKAGE_MISMATCH: resolved plan does not match the "
                "candidate runtime_plan_ref"
            )
        return cls(plan=resolved, candidate=candidate, **dependencies)

    # -- component resolution -------------------------------------------------

    def _resolve_strategy(
        self,
        pipeline: PipelineManifest | None,
        strategy_resolver: Callable[[ArtifactRef], RegisteredStrategy] | None,
    ) -> RegisteredStrategy | None:
        if pipeline is None:
            return None
        for node in pipeline.nodes:
            if node.kind != "ta":
                continue
            ref = self._component_ref(pipeline, node.node_id, "strategy_manifest")
            if ref is None:
                raise CandidateRuntimeError(
                    f"PIPELINE_STRATEGY_REF_MISSING: no strategy_manifest reference for ta "
                    f"node {node.node_id!r}"
                )
            if strategy_resolver is None:
                raise CandidateRuntimeError(
                    "PIPELINE_STRATEGY_UNRESOLVED: no strategy resolver was provided"
                )
            try:
                return strategy_resolver(ref)
            except Exception as exc:
                raise CandidateRuntimeError(
                    f"PIPELINE_STRATEGY_UNRESOLVED: strategy {ref.id}:{ref.version} does not "
                    f"resolve ({exc})"
                ) from exc
        return None

    def _verify_models(
        self,
        pipeline: PipelineManifest | None,
        models: ModelRegistry | None,
    ) -> tuple[ArtifactRef, ...]:
        """Verify every declared model artifact; missing artifacts BLOCK.

        A declared M02/D04 (or any model) artifact that does not resolve in
        the model registry blocks the evaluator at load time — the runtime
        never silently degrades to a TA-only intent.
        """
        if pipeline is None:
            return ()
        refs = tuple(
            self._component_ref(pipeline, node.node_id, "model")
            for node in pipeline.nodes
            if node.kind in ("ml", "dl")
        )
        refs = tuple(ref for ref in refs if ref is not None)
        for ref in refs:
            if models is None:
                raise CandidateRuntimeError(
                    f"RUNTIME_MODEL_ARTIFACT_MISSING: no model registry was provided to "
                    f"resolve declared model {ref.id}:{ref.version}"
                )
            try:
                models.load_verified(ref)
            except (ModelRegistryError, KeyError, ValueError) as exc:
                raise CandidateRuntimeError(
                    f"RUNTIME_MODEL_ARTIFACT_MISSING: declared model artifact "
                    f"{ref.id}:{ref.version} is unavailable ({exc})"
                ) from exc
        return refs

    @staticmethod
    def _component_ref(
        pipeline: PipelineManifest, node_id: str, kind: str
    ) -> ArtifactRef | None:
        for ref in pipeline.component_refs:
            if ref.id == node_id and ref.kind == kind:
                return ref
        return None

    # -- evaluation -------------------------------------------------------------

    def evaluate(
        self, event: CanonicalMarketEvent, state: RuntimeState
    ) -> tuple[SignalIntent, ...]:
        """Evaluate one canonical event into a deterministic intent tuple.

        Verifies candidate and feature identity before evaluation; rejects
        with a specific reason code on any mismatch. Never submits an order.
        """
        return self.evaluate_with_audit(event, state)[0]

    def evaluate_with_audit(
        self, event: CanonicalMarketEvent, state: RuntimeState
    ) -> tuple[tuple[SignalIntent, ...], tuple[GateAudit, ...]]:
        """``evaluate`` plus the model-gate decisions taken for this event (ADR-015)."""
        self._verify_state(state)
        self._verify_availability(event)

        observation = event.observation
        if not hasattr(observation, "close_time") or not hasattr(observation, "pair"):
            raise CandidateRuntimeError(
                "RUNTIME_OBSERVATION_INVALID: event observation is not a closed-bar market "
                "observation"
            )

        # Causal availability: state bars and the event observation must not
        # exceed the event time (no future rows, no bfill).
        self._verify_causal_window(event, state)

        # Build the causal feature frame and verify feature identity.
        feature_frame = self._build_feature_frame(event, state)
        self._verify_feature_identity(feature_frame)

        intents: list[SignalIntent] = []
        audit: list[GateAudit] = []

        # Entry decisions from the registered strategy (TA path). A declared model can only veto
        # them (ADR-015): it never adds an entry, and an unanswerable model blocks, not passes.
        if self._strategy is not None and feature_frame is not None:
            frame = create_decision_frame(
                features=feature_frame,
                as_of=observation.close_time,
            )
            raw_entries = tuple(self._strategy.decide(frame))
            # Ineligible rows are dropped from the frame, so a strategy reading its "latest" row
            # would decide on an older bar: an event bar without a usable row produces no entry.
            # (C02 and C07 check the row's timestamp themselves; the generic components do not all.)
            if self._strategy_component() is not None and (
                not len(feature_frame) or not bool(feature_frame["eligible"].iloc[-1])
            ):
                raw_entries = ()
            # Only entries are vetoed: any other side a strategy emits passes through untouched.
            passthrough = tuple(r for r in raw_entries if r.side != OrderSide.BUY)
            raw_entries = tuple(r for r in raw_entries if r.side == OrderSide.BUY)
            output_node = None
            if self._gate is not None:
                output_node = f"gate_veto:{self._gate.node_id}"
                if raw_entries:
                    window = list(state.feature_state.bars) if state.feature_state else []
                    decision = self._gate.evaluate([*window, observation])
                    audit.append(decision)
                    if not decision.passed:
                        raw_entries = ()
            for ordinal, raw in enumerate(raw_entries):
                intents.append(self._assemble_entry_intent(event, raw, ordinal, output_node))
            for offset, raw in enumerate(passthrough, start=len(raw_entries)):
                intents.append(self._assemble_entry_intent(event, raw, offset, output_node))

        # Exit decisions from the persistible exit state (stop-first).
        exit_state = state.exit_state or ExitState()
        for decision in exit_decisions(exit_state, observation):
            intents.append(self._assemble_exit_intent(event, decision, len(intents)))

        return tuple(intents), tuple(audit)

    # -- verification helpers ---------------------------------------------------

    def _verify_state(self, state: RuntimeState) -> None:
        if state.runtime_plan_digest != self._plan.plan_digest:
            raise CandidateRuntimeError(
                "RUNTIME_PLAN_DIGEST_MISMATCH: state does not bind the verified runtime plan"
            )
        expected = self._candidate.candidate_digest if self._candidate is not None else None
        if state.candidate_digest != expected:
            raise CandidateRuntimeError(
                "RUNTIME_CANDIDATE_DIGEST_MISMATCH: state candidate digest does not match "
                "the candidate binding"
            )

    @staticmethod
    def _verify_availability(event: CanonicalMarketEvent) -> None:
        if event.available_at > event.event_time:
            raise CandidateRuntimeError(
                "RUNTIME_AVAILABILITY_VIOLATION: available_at exceeds event_time"
            )

    @staticmethod
    def _verify_causal_window(event: CanonicalMarketEvent, state: RuntimeState) -> None:
        observation = event.observation
        if observation.close_time > event.event_time:
            raise CandidateRuntimeError(
                "RUNTIME_FUTURE_EVIDENCE: event observation closes after event_time"
            )
        feature_state = state.feature_state
        if feature_state is not None:
            for bar in feature_state.bars:
                if bar.close_time > observation.close_time:
                    raise CandidateRuntimeError(
                        "RUNTIME_FUTURE_EVIDENCE: feature state contains a bar closing "
                        "after the event observation"
                    )

    def _strategy_component(self) -> str | None:
        """The built-in generic-feature component this runtime's strategy belongs to, if any."""
        from indodax_lab.backtest.feature_replay import STRATEGY_FEATURE_COLUMNS

        strategy_id = getattr(getattr(self._strategy, "specification", None), "strategy_id", "")
        component = str(strategy_id).rsplit("-", 1)[-1]
        return component if component in STRATEGY_FEATURE_COLUMNS else None

    def _component_id(self) -> str:
        strategy_id = getattr(getattr(self._strategy, "specification", None), "strategy_id", "")
        return str(strategy_id).rsplit("-", 1)[-1]

    def _is_c07(self, expected: tuple[str, ...]) -> bool:
        """Which technical feature family the plan asks for.

        With a model gate the plan's names also carry the models' features, some of which share
        a name with C07 columns (`bb_z`, `rsi_14`...), so only the strategy identity decides.
        """
        strategy_id = getattr(getattr(self._strategy, "specification", None), "strategy_id", "")
        if self._gate is not None:
            return strategy_id.rsplit("-", 1)[-1] in _REGIME_COMPONENTS
        return strategy_id.rsplit("-", 1)[-1] in _REGIME_COMPONENTS or any(
            col in expected
            for col in ("bb_width", "bb_z", "rsi_14", "adx_14", "di_spread_14", "regime")
        )

    def _build_feature_frame(self, event: CanonicalMarketEvent, state: RuntimeState) -> Any:
        from indodax_lab.backtest.feature_replay import (
            build_c02_feature_rows,
            build_c07_feature_rows,
        )

        window = state.feature_state
        bars = list(window.bars) if window is not None else []
        bars.append(event.observation)
        if self._gate is not None:
            # Technical features keep their own window; the models read the long one separately.
            bars = bars[-TA_WINDOW_BARS:]

        expected = tuple(self._plan.plan.ordered_feature_names)
        component = self._strategy_component()
        if component is not None:
            from indodax_lab.backtest.feature_replay import (
                STRATEGY_FEATURE_COLUMNS,
                build_strategy_feature_rows,
            )

            pair = getattr(event.observation, "pair", None)
            live = self._live_context(pair)
            return build_strategy_feature_rows(
                bars,
                STRATEGY_FEATURE_COLUMNS[component],
                listing_first_seen=live.get(
                    "listing_first_seen", self._listing_first_seen.get(pair)
                ),
                mtf_context=live.get("mtf_context", self._mtf_context.get(pair)),
            )
        is_c07 = self._is_c07(expected)

        if is_c07:
            all_regimes = list(self._regimes)
            all_regimes.extend(
                self._live_context(getattr(event.observation, "pair", None)).get("regimes", ())
            )
            if window is not None and getattr(window, "regimes", None):
                all_regimes.extend(window.regimes)
            if hasattr(event.observation, "regime") and event.observation.regime is not None:
                all_regimes.append(event.observation.regime)
            from indodax_lab.runtime.regime_source import REGIME_MAX_AGE

            # A daily regime older than 36 h is stale: the row carries no
            # regime and C07 abstains rather than trading on an old label.
            rows = build_c07_feature_rows(
                bars, regimes=all_regimes, max_regime_age=REGIME_MAX_AGE
            )
            if self._component_id() == "C10":
                # C10 routes to C01 (breakout) or C07 (reversion): C01 also reads volume.
                rows["base_volume"] = [float(bar.base_volume) for bar in bars]
            return rows

        return build_c02_feature_rows(bars)

    def _live_context(self, pair: str | None) -> Mapping[str, Any]:
        if self._context_provider is None or pair is None:
            return {}
        return self._context_provider(pair)

    def _verify_feature_identity(self, feature_frame: Any) -> None:
        expected = tuple(self._plan.plan.ordered_feature_names)
        component = self._strategy_component()
        if component is not None:
            from indodax_lab.backtest.feature_replay import STRATEGY_FEATURE_COLUMNS

            feature_family = STRATEGY_FEATURE_COLUMNS[component]
        else:
            is_c07 = self._is_c07(expected)
            feature_family = _C07_FEATURE_COLUMNS if is_c07 else _C02_FEATURE_COLUMNS
        if self._gate is not None:
            expected = tuple(name for name in expected if name in feature_family)
        computed = tuple(
            column for column in feature_frame.columns if column in feature_family
        )
        if computed != expected:
            raise CandidateRuntimeError(
                f"RUNTIME_FEATURE_SCHEMA_MISMATCH: computed feature schema {computed} does "
                f"not match plan ordered feature schema {expected}"
            )

    # -- intent assembly ---------------------------------------------------------

    def _assemble_entry_intent(
        self,
        event: CanonicalMarketEvent,
        raw: SignalIntent,
        ordinal: int,
        output_node: str | None = None,
    ) -> SignalIntent:
        output_node = output_node or f"sizing:{self._plan.plan.sizing_policy_ref.id}"
        return SignalIntent(
            intent_id=intent_id(self._plan.plan_digest, event.event_id, output_node, ordinal),
            decision_ts=event.event_time,
            pair=raw.pair,
            side=raw.side,
            desired_qty=raw.desired_qty,
            limit_price=raw.limit_price,
            stop_loss=raw.stop_loss,
            take_profit=raw.take_profit,
            role_preference=raw.role_preference,
            strategy_id=raw.strategy_id,
            time_in_force=raw.time_in_force,
        )

    def _assemble_exit_intent(
        self, event: CanonicalMarketEvent, decision: ExitDecision, ordinal: int
    ) -> SignalIntent:
        output_node = f"exits:{self._plan.plan.exit_policy_ref.id}"
        return SignalIntent(
            intent_id=intent_id(self._plan.plan_digest, event.event_id, output_node, ordinal),
            decision_ts=event.event_time,
            pair=decision.pair,
            side=OrderSide.SELL,
            desired_qty=decision.qty,
            limit_price=decision.price,
            strategy_id=decision.strategy_id,
        )

    # -- properties -----------------------------------------------------------------

    def close(self) -> None:
        """Release what the runtime holds outside this process (sandboxed model workers)."""
        if self._gate is not None:
            self._gate.close()

    def isolation_report(self) -> list[dict[str, Any]]:
        return self._gate.isolation_report() if self._gate is not None else []

    @property
    def required_window(self) -> int | None:
        """Closed bars the evaluator needs in its feature state; ``None`` keeps the kernel default."""
        return self._gate.window if self._gate is not None else None

    @property
    def plan_digest(self) -> str:
        return self._plan.plan_digest

    @property
    def candidate_digest(self) -> str | None:
        return self._candidate.candidate_digest if self._candidate is not None else None


__all__ = [
    "CandidateRuntime",
    "CandidateRuntimeError",
    "CanonicalMarketEvent",
    "FeatureState",
    "MarketCursor",
    "PortfolioSnapshot",
    "PositionSnapshot",
    "RuntimeState",
    "feature_state_digest",
    "intent_id",
]
