"""Research entry gates: ``gate_veto`` behaviour that removes entries and never adds anything.

Each gate answers allow / block with a named reason for one candidate entry. ``veto_entries``
applies the answers to a strategy's intents: a blocked pair loses its BUY; SELLs (exits) always
pass, so a gate can never keep a position open or resize one (ADR-015 rule for model gates,
applied to these rule gates too).

Unknown is never zero: a missing, stale or not-yet-warm input blocks the entry with a
``*_UNAVAILABLE`` reason (fail closed), it is never filled with a guess.

- ``cost_gate``: expected move must be at least ``multiple`` x the round-trip cost;
- ``idr_premium_gate``: skip a buy while the Indodax premium over global x USD/IDR is above the
  90th percentile of its own trailing history;
- ``crowding_gate``: Fear & Greed >= 80, or funding in the top decile of its trailing history.

Research only: no runtime composition reads these yet (wiring a parameterised gate node into
``CandidateRuntime`` needs a change request). Pure functions, no I/O, no clocks.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.contracts.decision import SignalIntent


@dataclass(frozen=True)
class GateVerdict:
    allow: bool
    reason: str | None = None


ALLOW = GateVerdict(True)


def _known(value: float | None) -> bool:
    return value is not None and math.isfinite(value)


def trailing_quantile(history: Sequence[float | None], q: float, min_obs: int) -> float | None:
    """``q`` quantile of the known values in ``history`` (the current value excluded by the
    caller), or ``None`` while fewer than ``min_obs`` are known."""
    known = sorted(v for v in history if _known(v))
    if len(known) < max(min_obs, 1):
        return None
    pos = q * (len(known) - 1)  # linear interpolation, as numpy's default
    lo = math.floor(pos)
    hi = min(lo + 1, len(known) - 1)
    return known[lo] + (known[hi] - known[lo]) * (pos - lo)


def cost_gate(
    expected_move: float | None, round_trip_cost: float | None, *, multiple: float = 2.0
) -> GateVerdict:
    if not _known(expected_move) or not _known(round_trip_cost) or round_trip_cost < 0:
        return GateVerdict(False, "COST_GATE_UNAVAILABLE")
    if expected_move < multiple * round_trip_cost:
        return GateVerdict(False, "EXPECTED_MOVE_BELOW_COST_MULTIPLE")
    return ALLOW


def idr_premium(
    local_close_idr: float | None, global_close_usd: float | None, usd_idr: float | None
) -> float | None:
    """Indodax premium over the global price in IDR; ``None`` when any input is unknown."""
    if not all(_known(v) and v > 0 for v in (local_close_idr, global_close_usd, usd_idr)):
        return None
    return local_close_idr / (global_close_usd * usd_idr) - 1.0


def idr_premium_gate(
    premium: float | None,
    prior_premiums: Sequence[float | None],
    *,
    quantile: float = 0.9,
    min_obs: int = 90,
) -> GateVerdict:
    if not _known(premium):
        return GateVerdict(False, "IDR_PREMIUM_UNAVAILABLE")
    ceiling = trailing_quantile(prior_premiums, quantile, min_obs)
    if ceiling is None:
        return GateVerdict(False, "IDR_PREMIUM_HISTORY_UNAVAILABLE")
    if premium > ceiling:
        return GateVerdict(False, "IDR_PREMIUM_ABOVE_P90")
    return ALLOW


def crowding_gate(
    fear_greed: float | None,
    funding: float | None,
    prior_funding: Sequence[float | None],
    *,
    fear_greed_block: float = 80.0,
    quantile: float = 0.9,
    min_obs: int = 90,
) -> GateVerdict:
    if not _known(fear_greed):
        return GateVerdict(False, "FEAR_GREED_UNAVAILABLE")
    if fear_greed >= fear_greed_block:
        return GateVerdict(False, "FEAR_GREED_EXTREME")
    if not _known(funding):
        return GateVerdict(False, "FUNDING_UNAVAILABLE")
    ceiling = trailing_quantile(prior_funding, quantile, min_obs)
    if ceiling is None:
        return GateVerdict(False, "FUNDING_HISTORY_UNAVAILABLE")
    if funding > ceiling:
        return GateVerdict(False, "FUNDING_TOP_DECILE")
    return ALLOW


def veto_entries(
    intents: Sequence[SignalIntent], verdicts: Mapping[str, GateVerdict]
) -> tuple[list[SignalIntent], dict[str, str]]:
    """Drop BUYs of pairs whose verdict blocks (a pair without a verdict is blocked too).

    Returns the kept intents in their original order and ``{intent_id: reason}`` for each
    removed one. Never adds, resizes or removes an exit.
    """
    kept: list[SignalIntent] = []
    removed: dict[str, str] = {}
    for intent in intents:
        if intent.side != OrderSide.BUY:
            kept.append(intent)
            continue
        verdict = verdicts.get(intent.pair, GateVerdict(False, "GATE_VERDICT_MISSING"))
        if verdict.allow:
            kept.append(intent)
        else:
            removed[intent.intent_id] = verdict.reason or "GATE_BLOCKED"
    return kept, removed


__all__ = [
    "ALLOW",
    "GateVerdict",
    "cost_gate",
    "crowding_gate",
    "idr_premium",
    "idr_premium_gate",
    "trailing_quantile",
    "veto_entries",
]
