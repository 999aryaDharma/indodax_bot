"""Task 2.2 gap-closure: experiment fee binding (D1/H4).

Contract:
- Unverified/unknown cost schedule -> net PnL & arena rank UNAVAILABLE with a
  named reason; never a guessed fee.
- Verified schedule fixture -> net computed from the exact bound rates once
  (single fee_basis_ts, single table version, Decimal).
- Cost version enters the experiment identity hash: rebinding to another
  schedule requires a new experiment version; the old manifest is immutable.

All rates below are synthetic fixtures, never real venue fees.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from indodax_lab.backtest.costs import (
    CostScheduleInterval,
    CostScheduleTable,
    OrderRole,
    OrderSide,
)
from indodax_lab.contracts.identity import ArtifactRef, manifest_digest
from indodax_lab.contracts.workbench import ExperimentManifest, ExperimentStatus
from indodax_lab.evaluation.experiment_fee_binding import (
    arena_rank_status,
    bind_experiment_cost_policy,
    resolve_trial_fees,
)
from indodax_lab.evaluation.trade_metrics import compute_gross_metrics

TS = datetime(2024, 6, 15, 12, 0, 0, tzinfo=UTC)
DUMMY_SHA = "a" * 64
NOW = datetime(2026, 9, 21, 12, 0, 0, tzinfo=UTC)

# Synthetic fixture rates only (not real venue fees).
BUY_RATES = {"service": "0.001000", "tax": "0.001000", "exchange": "0.001000"}  # total 0.003
SELL_RATES = {"service": "0.002000", "tax": "0.001000", "exchange": "0.001000"}  # total 0.004


def _interval(side: str, verified: bool, schedule_id: str, rates: dict) -> CostScheduleInterval:
    return CostScheduleInterval(
        schedule_id=schedule_id,
        market="spot_idr",
        side=OrderSide(side),
        role=OrderRole.TAKER,
        valid_from=datetime(2024, 1, 1, tzinfo=UTC),
        valid_to=None,
        service_fee_rate=Decimal(rates["service"]),
        tax_rate=Decimal(rates["tax"]),
        exchange_fee_rate=Decimal(rates["exchange"]),
        min_notional=Decimal("10000"),
        precision=0,
        sources=("task-2.2 synthetic fixture",),
        evidence_verified=verified,
    )


def _table(verified: bool, version: str = "9.9.0-fixture") -> CostScheduleTable:
    return CostScheduleTable(
        schedule_set_id="fixture_idr",
        version=version,
        intervals=(
            _interval("buy", verified, "fixture_buy", BUY_RATES),
            _interval("sell", verified, "fixture_sell", SELL_RATES),
        ),
    )


def _experiment(cost_sha: str = DUMMY_SHA, version: str = "1.0.0") -> ExperimentManifest:
    ref = ArtifactRef(kind="cost-schedule", id="fixture_idr", version="v0", sha256=cost_sha)
    return ExperimentManifest(
        experiment_id="exp-fee-001",
        version=version,
        dataset_ref=ArtifactRef(kind="dataset", id="ds-1", version="1.0.0", sha256=DUMMY_SHA),
        pipeline_ref=ArtifactRef(kind="pipeline", id="pipe-1", version="1.0.0", sha256=DUMMY_SHA),
        initial_virtual_cash=Decimal("10000000"),
        currency="IDR",
        cost_policy_ref=ref,
        risk_policy_ref=ArtifactRef(kind="policy", id="risk-1", version="1.0.0", sha256=DUMMY_SHA),
        execution_policy_ref=ArtifactRef(
            kind="policy", id="exec-1", version="1.0.0", sha256=DUMMY_SHA
        ),
        git_sha="1234567890abcdef1234567890abcdef12345678",
        environment_digest=DUMMY_SHA,
        seed=7,
        status=ExperimentStatus.DRAFT,
        created_at_utc=NOW,
    )


def _closed_trades() -> list[dict]:
    return [{"realized_pnl": "100", "qty": "1", "buy_price": "1000", "sell_price": "1100"}]


def test_unverified_schedule_blocks_net_and_arena_rank_with_named_reason() -> None:
    fees = resolve_trial_fees(_table(verified=False), market="spot_idr", fee_basis_ts=TS)
    assert "blocked" in fees and fees["blocked"].startswith("COST_SCHEDULE_NOT_VERIFIED:")

    metrics = compute_gross_metrics(_closed_trades(), "10000", fees)
    assert metrics["basis"] == "GROSS"
    assert metrics["fees"]["status"] == "UNAVAILABLE"
    assert "net_pnl" not in metrics  # no guessed fee
    assert "net_return" not in metrics

    rank = arena_rank_status(metrics)
    assert rank["status"] == "UNAVAILABLE"
    assert rank["reason"].startswith("COST_SCHEDULE_NOT_VERIFIED:")


def test_unknown_schedule_window_blocks_with_named_reason() -> None:
    fees = resolve_trial_fees(
        _table(verified=True),
        market="spot_idr",
        fee_basis_ts=datetime(2020, 1, 1, tzinfo=UTC),
    )
    assert fees["blocked"].startswith("COST_SCHEDULE_UNKNOWN:")
    metrics = compute_gross_metrics(_closed_trades(), "10000", fees)
    assert metrics["fees"]["status"] == "UNAVAILABLE"
    assert arena_rank_status(metrics)["status"] == "UNAVAILABLE"


def test_verified_schedule_computes_exact_net_once() -> None:
    fees = resolve_trial_fees(_table(verified=True), market="spot_idr", fee_basis_ts=TS)
    assert Decimal(str(fees["buy_rate"])) == Decimal("0.003")
    assert Decimal(str(fees["sell_rate"])) == Decimal("0.004")

    metrics = compute_gross_metrics(_closed_trades(), "10000", fees)
    assert metrics["basis"] == "GROSS_AND_NET"
    assert Decimal(metrics["fees"]["value"]) == Decimal("7.4")  # 1000*.003 + 1100*.004
    assert Decimal(metrics["net_pnl"]["value"]) == Decimal("92.6")

    rank = arena_rank_status(metrics)
    assert rank["status"] == "ELIGIBLE"
    assert Decimal(rank["net_pnl"]) == Decimal("92.6")
    # Owner condition (2026-10-07): the estimate label always travels with the rank.
    assert rank["net_status"] and rank["net_status"] == metrics["net_pnl"]["status"]
    assert "net_reason" in rank


def test_cost_version_enters_identity_hash_and_old_manifest_immutable() -> None:
    base = _experiment()
    base_digest = manifest_digest(base)
    rebound_same = bind_experiment_cost_policy(base, _table(True), new_version="1.0.1")
    rebound_other = bind_experiment_cost_policy(
        base, _table(True, version="9.9.1-fixture"), new_version="1.0.2"
    )
    assert manifest_digest(rebound_same) != base_digest
    assert manifest_digest(rebound_other) != manifest_digest(rebound_same)
    assert manifest_digest(base) == base_digest  # old experiment untouched
    assert base.cost_policy_ref.version == "v0"


def test_rebinding_without_version_bump_is_rejected() -> None:
    import pytest

    with pytest.raises(ValueError, match="COST_POLICY_VERSION_NOT_BUMPED"):
        bind_experiment_cost_policy(_experiment(), _table(True), new_version="1.0.0")
