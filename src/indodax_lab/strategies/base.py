"""Base strategy contracts, specifications, and decision frames (STRAT-01)."""

from __future__ import annotations

import hashlib
import inspect
import json
import math
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import Enum
from types import CodeType
from typing import Any

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.contracts.identity import canonical_bytes


def _ensure_utc(dt: datetime, field_name: str) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() != timedelta(0):
        raise ValueError(f"UTC_TIMEZONE_AWARE_REQUIRED:{field_name}")
    return dt


def _stable_value(value: Any) -> Any:
    """Canonicalize strategy captures; reject state whose identity cannot be pinned."""
    if inspect.isfunction(value):
        return {
            "type": _type_identity(value),
            "module": value.__module__,
            "qualname": value.__qualname__,
            "code": _code_identity(value.__code__),
            "defaults": _stable_value(value.__defaults__),
            "kwdefaults": _stable_value(value.__kwdefaults__),
            "closure": _stable_value(tuple(cell.cell_contents for cell in value.__closure__ or ())),
        }
    if isinstance(value, BaseModel):
        return {
            "type": _type_identity(value),
            "fields": _stable_value(value.model_dump(mode="python")),
        }
    if isinstance(value, Enum):
        return {"type": _type_identity(value), "value": _stable_value(value.value)}
    if isinstance(value, Decimal):
        return {"type": _type_identity(value), "value": str(value)}
    if isinstance(value, (datetime, date)):
        return {"type": _type_identity(value), "value": value.isoformat()}
    if isinstance(value, bytes):
        return {"type": _type_identity(value), "value": value.hex()}
    if isinstance(value, CodeType):
        return _code_identity(value)
    if value is None:
        return {"type": "NoneType", "value": None}
    if type(value) in (str, int, bool):
        return {"type": _type_identity(value), "value": value}
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("NON_FINITE_STRATEGY_CAPTURE")
        return {"type": _type_identity(value), "value": value.hex()}
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise ValueError("NON_STRING_STRATEGY_CAPTURE_KEY")
        return {
            "type": _type_identity(value),
            "items": [[key, _stable_value(value[key])] for key in sorted(value)],
        }
    if isinstance(value, list):
        return {"type": _type_identity(value), "items": [_stable_value(item) for item in value]}
    if isinstance(value, tuple):
        return {"type": _type_identity(value), "items": [_stable_value(item) for item in value]}
    if isinstance(value, (set, frozenset)):
        items = [_stable_value(item) for item in value]
        return {
            "type": _type_identity(value),
            "items": sorted(items, key=lambda item: json.dumps(item, sort_keys=True)),
        }
    raise ValueError(f"UNSTABLE_STRATEGY_CAPTURE:{type(value).__name__}")


def _type_identity(value: Any) -> str:
    cls = type(value)
    return f"{cls.__module__}.{cls.__qualname__}"


def _code_identity(code: CodeType) -> dict[str, Any]:
    return {
        "bytecode": code.co_code.hex(),
        "constants": [_stable_value(value) for value in code.co_consts],
        "names": code.co_names,
        "varnames": code.co_varnames,
        "argcount": code.co_argcount,
        "kwonlyargcount": code.co_kwonlyargcount,
    }


def _compute_logic_hash(func: Callable) -> str:
    """Hash code, defaults and closure values so captured parameters bind identity."""
    if inspect.ismethod(func) and func.__self__ is not None:
        raise ValueError("BOUND_STRATEGY_METHOD_UNSUPPORTED")
    code = getattr(func, "__code__", None)
    if code is None:
        raise ValueError("STRATEGY_CALLABLE_CODE_REQUIRED")
    closure = getattr(func, "__closure__", None) or ()
    cells = []
    for name, cell in zip(code.co_freevars, closure, strict=True):
        try:
            value = cell.cell_contents
        except ValueError as exc:
            raise ValueError("EMPTY_STRATEGY_CLOSURE_CELL") from exc
        cells.append((name, _stable_value(value)))
    payload = {
        "code": _code_identity(code),
        "defaults": _stable_value(func.__defaults__),
        "kwdefaults": _stable_value(func.__kwdefaults__),
        "closure": cells,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class StrategySpecification(BaseModel):
    """Declarative specification of a strategy candidate in the research lab catalog."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    strategy_id: str
    version: str
    family: str
    universe_tier: str = "top_liquid"
    timeframes: list[str]
    signal_timing: str = "bar_close"
    execution_timing: str = "next_bar_open"
    parameters: dict[str, Any]
    risk_profile: dict[str, Any]
    split: str
    status: str = "active"
    description: str | None = None

    def parameters_hash(self) -> str:
        """Deterministic SHA256 digest of strategy parameters."""
        raw = json.dumps(self.parameters, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def identity_hash(self) -> str:
        """Hash every declared field so same-version metadata edits cannot pass."""
        return hashlib.sha256(canonical_bytes(self)).hexdigest()


class DraftRef(BaseModel):
    """Compare-and-swap handle for one mutable strategy draft revision."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    revision: int = Field(gt=0)
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")


class StrategyComponentMetadata(BaseModel):
    """Declarative, versioned component information for non-executable clients."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    component_id: str
    family: str
    metadata_version: str
    parameter_schema_version: str
    parameter_schema: dict[str, Any]
    required_features: tuple[str, ...]
    required_feature_schema_version: str
    decision_contract_version: str
    exit_contract_version: str
    exit_contract: dict[str, Any]


def _validated_timestamps(features: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Validate the causal evidence columns; return the parsed decision and ready times."""
    required = {"pair", "decision_ts", "row_ready_at", "eligible"}
    missing = required.difference(features.columns)
    if missing:
        raise ValueError(f"DECISION_FRAME_REQUIRED_COLUMNS:{','.join(sorted(missing))}")
    parsed_columns = []
    for column in ("decision_ts", "row_ready_at"):
        parsed = pd.to_datetime(features[column], utc=True, errors="coerce")
        if parsed.isna().any():
            raise ValueError(f"INVALID_CAUSAL_TIMESTAMP:{column}")
        parsed_columns.append(parsed)
    eligible = features["eligible"]
    # A boolean column cannot hold NaN or anything but True/False: no need to scan it.
    if eligible.dtype != bool and (eligible.isna().any() or not eligible.isin([True, False]).all()):
        raise ValueError("INVALID_ELIGIBILITY_EVIDENCE")
    pair = features["pair"]
    if pair.isna().any() or (pair.astype(str).to_numpy() == "").any():
        raise ValueError("INVALID_PAIR_EVIDENCE")
    return parsed_columns[0], parsed_columns[1]


def _validate_frame_evidence(features: pd.DataFrame) -> None:
    _validated_timestamps(features)


class DecisionFrame:
    """Causal, point-in-time decision frame presenting closed features at as_of."""

    def __init__(
        self,
        as_of: datetime,
        features: pd.DataFrame,
        eligible_pairs: Sequence[str],
        universe_snapshot_id: str | None = None,
        feature_set_id: str | None = None,
        feature_set_version: str | None = None,
        available_cash_idr: Decimal | None = None,
        *,
        _prevalidated: bool = False,
    ) -> None:
        self.as_of = _ensure_utc(as_of, "as_of")
        if available_cash_idr is not None and (
            not isinstance(available_cash_idr, Decimal)
            or not available_cash_idr.is_finite()
            or available_cash_idr < 0
        ):
            raise ValueError("INVALID_AVAILABLE_CASH_IDR")
        self.available_cash_idr = available_cash_idr
        self.universe_snapshot_id = universe_snapshot_id
        self.feature_set_id = feature_set_id
        self.feature_set_version = feature_set_version

        # Invariant checks: causal evidence is mandatory for every nonempty frame. A frame
        # built by ``create_decision_frame`` has just been validated and filtered by the
        # same rules, so it skips the second pass over its own output.
        if not features.empty and not _prevalidated:
            _validate_frame_evidence(features)
            dec_ts = pd.to_datetime(features["decision_ts"], utc=True, errors="coerce")
            ready_ts = pd.to_datetime(features["row_ready_at"], utc=True, errors="coerce")
            if (dec_ts > self.as_of).any():
                raise ValueError("FUTURE_OR_INELIGIBLE_ROWS_FORBIDDEN: decision_ts exceeds as_of")
            if (ready_ts > self.as_of).any():
                raise ValueError("FUTURE_OR_INELIGIBLE_ROWS_FORBIDDEN: row_ready_at exceeds as_of")
            if not features["eligible"].all():
                raise ValueError("FUTURE_OR_INELIGIBLE_ROWS_FORBIDDEN: contains ineligible rows")

        # A prevalidated frame is the private result of ``create_decision_frame`` (a fresh frame
        # nobody else holds), so it needs no defensive copy.
        self.features = features if _prevalidated else features.copy(deep=True)
        self.eligible_pairs = tuple(sorted(list(eligible_pairs)))

    def get_pair_features(self, pair: str) -> pd.DataFrame:
        """Return feature rows for an eligible pair up to as_of, sorted chronologically."""
        if pair not in self.eligible_pairs:
            return pd.DataFrame()
        p_df = self.features[self.features["pair"] == pair]
        if "decision_ts" in p_df.columns:
            return p_df.sort_values("decision_ts").copy()
        return p_df.copy()

    def latest_row(self, pair: str) -> pd.Series | None:
        """Return latest available feature row for a pair at or before as_of."""
        p_df = self.get_pair_features(pair)
        if p_df.empty:
            return None
        return p_df.iloc[-1]


def create_decision_frame(
    features: pd.DataFrame,
    as_of: datetime,
    universe_snapshot_id: str | None = None,
    feature_set_id: str | None = None,
    feature_set_version: str | None = None,
    available_cash_idr: Decimal | None = None,
) -> DecisionFrame:
    """Construct a DecisionFrame, strictly filtering out future and ineligible rows."""
    utc_as_of = _ensure_utc(as_of, "as_of")

    if features.empty:
        return DecisionFrame(
            as_of=utc_as_of,
            features=features.copy(),
            eligible_pairs=(),
            universe_snapshot_id=universe_snapshot_id,
            feature_set_id=feature_set_id,
            feature_set_version=feature_set_version,
            available_cash_idr=available_cash_idr,
        )

    # ``loc`` with a mask returns a new frame, so the caller's frame is never aliased or mutated.
    decision_ts, row_ready_at = _validated_timestamps(features)

    # Exclude future decision timestamps
    df = features.loc[
        decision_ts.le(utc_as_of) & row_ready_at.le(utc_as_of) & features["eligible"].eq(True)
    ]

    eligible_pairs = (
        sorted(df["pair"].unique().tolist())
        if "pair" in df.columns and not df.empty
        else []
    )

    return DecisionFrame(
        as_of=utc_as_of,
        features=df,
        eligible_pairs=eligible_pairs,
        universe_snapshot_id=universe_snapshot_id,
        feature_set_id=feature_set_id,
        feature_set_version=feature_set_version,
        available_cash_idr=available_cash_idr,
        _prevalidated=True,
    )


def expected_bar_interval(timeframes: Sequence[str]) -> pd.Timedelta | None:
    """Expected decision-time step for a strategy's bar timeframe, or None.

    None (missing, unparseable, or non-positive interval) means contiguity
    cannot be proven, so callers must fail closed and skip the entry.
    """
    try:
        interval = pd.Timedelta(
            pd.tseries.frequencies.to_offset(timeframes[0]).nanos, unit="ns"
        )
    except (IndexError, ValueError, TypeError):
        return None
    return interval if interval > pd.Timedelta(0) else None


def window_has_data_gap(
    decision_times: pd.Series, bar_interval: pd.Timedelta
) -> bool:
    """True when a decision-time window is not exactly contiguous at the bar interval.

    Any NaT timestamp or any step other than ``bar_interval`` is a data hole:
    the indicators over the window may have been computed across unseen price
    action, so an entry spanning it must be skipped (fail-closed, GAP D5). A
    window shorter than two bars carries no observable step and reports no gap.
    """
    times = pd.to_datetime(decision_times, utc=True, errors="coerce")
    if times.isna().any() or len(times) < 2:
        return bool(times.isna().any())
    return bool((times.diff().iloc[1:] != bar_interval).any())


class RegisteredStrategy:
    """Registered strategy instance bound to a validated spec and stateless function.

    Guarantees:
    - Strategies only produce order intents (SignalIntent).
    - Strategies have zero fill or ledger authority.
    """

    __slots__ = ("_specification", "_decide_fn", "_logic_hash")

    def __init__(
        self,
        specification: StrategySpecification,
        decide_fn: Callable[[DecisionFrame], list[SignalIntent]],
    ) -> None:
        object.__setattr__(self, "_specification", specification.model_copy(deep=True))
        object.__setattr__(self, "_decide_fn", decide_fn)
        object.__setattr__(self, "_logic_hash", _compute_logic_hash(decide_fn))

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("REGISTERED_STRATEGY_IMMUTABLE")

    @property
    def specification(self) -> StrategySpecification:
        """Return a defensive copy so nested config edits cannot change registration."""
        return self._specification.model_copy(deep=True)

    @property
    def logic_hash(self) -> str:
        return self._logic_hash

    def decide(self, frame: DecisionFrame) -> list[SignalIntent]:
        """Produce declarative trading signals over causal point-in-time DecisionFrame."""
        if not isinstance(frame, DecisionFrame):
            raise TypeError(f"EXPECTED_DECISION_FRAME_GOT:{type(frame).__name__}")

        if _compute_logic_hash(self._decide_fn) != self._logic_hash:
            raise ValueError("REGISTERED_STRATEGY_LOGIC_MUTATED")
        raw_intents = self._decide_fn(frame)

        if not isinstance(raw_intents, list):
            raise TypeError("ONLY_SIGNAL_INTENT_ALLOWED: decide function must return a list")

        validated_intents: list[SignalIntent] = []
        for item in raw_intents:
            if not isinstance(item, SignalIntent):
                raise TypeError(
                    f"ONLY_SIGNAL_INTENT_ALLOWED: expected SignalIntent, got {type(item).__name__}"
                )
            # Long-only spot trading check: side must be BUY or SELL, desired_qty > 0
            if item.side not in (OrderSide.BUY, OrderSide.SELL):
                raise ValueError(f"UNSUPPORTED_ORDER_SIDE:{item.side}")
            if item.desired_qty <= Decimal("0"):
                raise ValueError(f"POSITIVE_DESIRED_QTY_REQUIRED:{item.desired_qty}")

            validated_intents.append(item)

        return validated_intents
