"""Experiment fee binding: verified cost schedule -> trial metrics (Task 2.2).

Guarantees:
- One verified schedule resolution per trial (single fee_basis_ts, single
  table version). Unverified/unknown intervals never become guessed fees:
  they yield {"blocked": <named reason>} which keeps net PnL and arena rank
  UNAVAILABLE with that reason.
- Cost version enters the experiment identity hash via cost_policy_ref: a
  schedule change requires a new experiment version; the old manifest stays
  immutable (frozen model, new object returned).

All arithmetic is Decimal. No network, no live keys, no real-fee values here:
rates come from the caller-supplied (fixture or verified) table.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from decimal import Decimal
from typing import Any

from indodax_lab.backtest.costs import (
    CostScheduleTable,
    OrderRole,
    OrderSide,
    UnknownCostScheduleError,
    UnverifiedCostScheduleError,
    lookup_cost,
)
from indodax_lab.contracts.identity import ArtifactRef, canonical_bytes
from indodax_lab.contracts.workbench import ExperimentManifest

UNVERIFIED_REASON_PREFIX = "COST_SCHEDULE_NOT_VERIFIED"
UNKNOWN_REASON_PREFIX = "COST_SCHEDULE_UNKNOWN"


def cost_table_artifact_ref(table: CostScheduleTable) -> ArtifactRef:
    """Content-address the exact schedule bytes bound to a trial."""
    digest = hashlib.sha256(canonical_bytes(table)).hexdigest()
    return ArtifactRef(
        kind="cost-schedule",
        id=table.schedule_set_id,
        version=table.version,
        sha256=digest,
    )


def bind_experiment_cost_policy(
    experiment: ExperimentManifest,
    table: CostScheduleTable,
    *,
    new_version: str,
) -> ExperimentManifest:
    """Return a new manifest bound to table; schedule change needs a version bump."""
    ref = cost_table_artifact_ref(table)
    if ref != experiment.cost_policy_ref and new_version == experiment.version:
        raise ValueError(
            f"COST_POLICY_VERSION_NOT_BUMPED:{experiment.experiment_id}:"
            f"{experiment.version}: cost schedule changed without a new experiment version"
        )
    return experiment.model_copy(update={"cost_policy_ref": ref, "version": new_version})


def _blocked_from_lookup(error: ValueError) -> dict[str, str]:
    text = str(error)
    if isinstance(error, UnverifiedCostScheduleError):
        schedule_id = text.split("UNVERIFIED_COST_SCHEDULE:", 1)[-1].strip()
        return {"blocked": f"{UNVERIFIED_REASON_PREFIX}:{schedule_id}"}
    if isinstance(error, UnknownCostScheduleError):
        return {"blocked": f"{UNKNOWN_REASON_PREFIX}:{text}"}
    return {"blocked": f"{UNKNOWN_REASON_PREFIX}:{text}"}


def resolve_trial_fees(
    table: CostScheduleTable,
    *,
    market: str,
    fee_basis_ts: datetime,
    buy_role: OrderRole | str = OrderRole.TAKER,
    sell_role: OrderRole | str = OrderRole.TAKER,
) -> dict[str, Any]:
    """Resolve buy/sell rates once per trial from one verified schedule version.

    Returns {"buy_rate","sell_rate","schedule_id",...} (Decimal rates) for
    compute_gross_metrics, or {"blocked": <named reason>} when no verified
    schedule may be used. Never invents a fee.
    """
    for role_value in (buy_role, sell_role):
        OrderRole(str(role_value).lower())
    _require_utc(fee_basis_ts)
    try:
        buy = lookup_cost(
            table, market=market, side=OrderSide.BUY, role=buy_role, fee_basis_ts=fee_basis_ts
        )
        sell = lookup_cost(
            table, market=market, side=OrderSide.SELL, role=sell_role, fee_basis_ts=fee_basis_ts
        )
    except (UnverifiedCostScheduleError, UnknownCostScheduleError) as exc:
        return _blocked_from_lookup(exc)
    schedule_id = (
        buy.schedule_id
        if buy.schedule_id == sell.schedule_id
        else (f"{buy.schedule_id}+{sell.schedule_id}")
    )
    return {
        "buy_rate": Decimal(str(buy.total_rate)),
        "sell_rate": Decimal(str(sell.total_rate)),
        "schedule_id": schedule_id,
        "schedule_set_id": table.schedule_set_id,
        "schedule_version": table.version,
    }


def arena_rank_status(metrics: dict[str, Any]) -> dict[str, Any]:
    """Derive arena rank eligibility from trial metrics: no net, no rank.

    An ESTIMATED net (verified schedule, applied once per trial rather than
    per fill time) DOES rank, but the estimate note travels with it: callers
    must surface ``net_pnl.status/reason`` alongside the rank (review 2.2/2.4
    #4 — rank-on-estimate is a conscious, labeled choice, flagged to the
    owner for confirmation; it never applies to unverified schedules).
    """
    fees = metrics.get("fees", {}) if isinstance(metrics, dict) else {}
    net = metrics.get("net_pnl") if isinstance(metrics, dict) else None
    if not isinstance(net, dict) or "value" not in net or net.get("value") is None:
        reason = fees.get("reason") if isinstance(fees, dict) else None
        return {
            "status": "UNAVAILABLE",
            "reason": reason or "FEES_UNKNOWN:no fee schedule bound to the trial",
        }
    return {
        "status": "ELIGIBLE",
        "reason": None,
        "net_pnl": str(net["value"]),
        "net_status": net.get("status"),
        "net_reason": net.get("reason"),
    }


def _require_utc(value: datetime) -> None:
    from datetime import timedelta as _td

    if value.tzinfo is None or value.utcoffset() != _td(0):
        raise ValueError("UTC_TIMEZONE_AWARE_REQUIRED:fee_basis_ts")


__all__ = [
    "UNKNOWN_REASON_PREFIX",
    "UNVERIFIED_REASON_PREFIX",
    "arena_rank_status",
    "bind_experiment_cost_policy",
    "cost_table_artifact_ref",
    "resolve_trial_fees",
]
