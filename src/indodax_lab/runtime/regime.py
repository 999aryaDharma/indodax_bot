"""Causal regime observation contract (APP-11 / ADR-002).

Enforces chronological causality, immutable lineage, and UTC awareness
for regime classification fed into strategy candidates (e.g. C07).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def _ensure_utc(dt: datetime, field_name: str) -> datetime:
    if not isinstance(dt, datetime) or dt.tzinfo is None or dt.utcoffset() != timedelta(0):
        raise ValueError(f"UTC_TIMEZONE_AWARE_REQUIRED:{field_name}")
    return dt


class RegimeState(StrEnum):
    """Normalized regime states recognized across candidates and pipelines."""

    BULL = "bull"
    BEAR = "bear"
    SIDEWAYS = "sideways"
    RANGING = "ranging"
    NEUTRAL = "neutral"
    DOWNTREND = "downtrend"
    STRONG_DOWNTREND = "strong_downtrend"
    UNKNOWN = "unknown"


class RegimeContractError(Exception):
    """Raised when regime contract validation fails."""

    code: str = "REGIME_CONTRACT_ERROR"

    def __init__(self, detail: str) -> None:
        super().__init__(f"{self.code}: {detail}")


class CausalRegimeObservation(BaseModel):
    """Immutable causal regime observation with verifiable provenance.

    Invariants:
    - All timestamps are UTC-aware.
    - ``available_at`` cannot precede ``as_of`` (temporal order invariant).
    - Decisions at timestamp T may only observe records where ``available_at <= T``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    observation_id: str
    pair: str
    regime: RegimeState
    source: str
    policy_or_model_id: str
    as_of: datetime
    available_at: datetime
    freshness: str = "FRESH"
    lineage: dict[str, Any] = Field(default_factory=dict)

    @field_validator("as_of")
    @classmethod
    def _validate_as_of(cls, v: datetime) -> datetime:
        return _ensure_utc(v, "as_of")

    @field_validator("available_at")
    @classmethod
    def _validate_available_at(cls, v: datetime) -> datetime:
        return _ensure_utc(v, "available_at")

    @field_validator("pair")
    @classmethod
    def _validate_pair(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("REGIME_PAIR_REQUIRED")
        return v.strip().lower()

    @model_validator(mode="after")
    def _validate_temporal_order(self) -> CausalRegimeObservation:
        if self.available_at < self.as_of:
            raise ValueError("AVAILABLE_AT_CANNOT_PRECEDE_AS_OF")
        return self

    def is_causally_available(self, timestamp: datetime) -> bool:
        """Return True if this observation was causally available at ``timestamp``."""
        _ensure_utc(timestamp, "timestamp")
        return self.available_at <= timestamp


__all__ = [
    "CausalRegimeObservation",
    "RegimeContractError",
    "RegimeState",
]
