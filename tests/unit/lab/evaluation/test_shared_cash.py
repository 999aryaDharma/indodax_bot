"""I2 slices 2-4 (ADR-016): shared-cash runs of the cross-pair strategies C04 / C11 / C12.

Slice 2: one pool, one ledger, deterministic reservations, Production limits, exits armed by fills.
Slice 3: a `shared_cash` manifest that only takes cross-pair strategies and IDR pairs, whose
identity holds the ordered pair list and the policy.
Slice 4: per-pair and aggregate evidence reported apart; nothing defaulted to zero.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import numpy as np
import pytest

from indodax_lab.backtest.events import MarketBar
from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.evaluation.shared_cash import SharedCashManifest, run_shared_cash

START = datetime(2024, 1, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)


def _ref(pair: str) -> ArtifactRef:
    sha = hashlib.sha256(pair.encode()).hexdigest()
    return ArtifactRef(kind="dataset", id=f"ds_{pair}", version="1", sha256=sha)


def _manifest(strategy: str = "c04", pairs=("btc_idr", "eth_idr", "sol_idr"), **kw):
    return SharedCashManifest(
        name="sc-test", strategy=strategy, datasets=tuple((p, _ref(p)) for p in pairs), **kw
    )


def _bars(pair: str, n: int, drift: float, seed: int, base: float) -> list[MarketBar]:
    rng = np.random.default_rng(seed)
    close, out = base, []
    for i in range(n):
        close *= float(np.exp(drift + rng.normal(0, 0.006)))
        c = Decimal(repr(round(close, 2)))
        out.append(
            MarketBar(
                pair=pair,
                open_time=START + HOUR * i,
                close_time=START + HOUR * (i + 1),
                open=c,
                high=c * Decimal("1.006"),
                low=c * Decimal("0.994"),
                close=c,
                base_volume=Decimal("500"),
                quote_volume=c * 500,
            )
        )
    return out


def _market(n: int = 240):
    return {
        "btc_idr": _bars("btc_idr", n, 0.0010, 1, 1_500_000_000.0),
        "eth_idr": _bars("eth_idr", n, 0.0006, 2, 60_000_000.0),
        "sol_idr": _bars("sol_idr", n, -0.0004, 3, 2_500_000.0),
    }


def test_the_manifest_takes_only_cross_pair_strategies_on_idr_pairs() -> None:
    with pytest.raises(ValueError, match="NOT_A_CROSS_PAIR_STRATEGY"):
        _manifest(strategy="c02")
    with pytest.raises(ValueError, match="AT_LEAST_TWO_PAIRS"):
        _manifest(pairs=("btc_idr",))
    with pytest.raises(ValueError, match="IDR_PAIRS_ONLY"):
        _manifest(pairs=("btc_idr", "eth_usdt"))
    with pytest.raises(ValueError, match="DUPLICATE_PAIR"):
        _manifest(pairs=("btc_idr", "btc_idr"))


def test_identity_holds_the_ordered_pairs_and_the_policy() -> None:
    a = _manifest(pairs=("btc_idr", "eth_idr"))
    assert _manifest(pairs=("eth_idr", "btc_idr")).run_id == a.run_id  # canonical order
    assert _manifest(pairs=("btc_idr", "eth_idr"), capital="600000").run_id != a.run_id
    assert a.mode == "shared_cash" and a.policy_id == "production-risk-policy-v1@1.2"


def test_c04_trades_one_pool_under_production_limits_and_reconciles(tmp_path) -> None:
    result = run_shared_cash(_manifest(), _market(), root=tmp_path / "a")
    assert result["status"] == "SUCCESS"
    agg = result["aggregate"]
    assert agg["reconciled"] is True, agg["findings"]
    assert agg["entry_fills"] > 0 and agg["exit_fills"] > 0
    assert Decimal(agg["min_cash"]) >= 0  # cash is never overspent
    assert agg["max_occupied_pairs"] <= 2  # Risk Policy v1.2 pair slots
    # Per pair and aggregate are separate; IDR pairs only, so the aggregate is one unit.
    assert set(result["pairs"]) == {"btc_idr", "eth_idr", "sol_idr"}
    assert agg["currency"] == "IDR"
    # Deterministic: a second run from a fresh store gives identical evidence.
    again = run_shared_cash(_manifest(), _market(), root=tmp_path / "b")
    assert again["evidence_digest"] == result["evidence_digest"]


def test_entries_without_a_stop_are_refused_and_empty_metrics_stay_unavailable(tmp_path) -> None:
    result = run_shared_cash(_manifest(strategy="c11"), _market(), root=tmp_path)
    agg = result["aggregate"]
    assert agg["entry_fills"] == 0
    assert agg["rejections"].get("MISSING_OR_INVALID_STOP", 0) > 0
    assert agg["realized_pnl"] == {"status": "UNAVAILABLE", "reason": "NO_CLOSED_TRADES"}


def test_cli_refuses_a_pair_without_a_registered_dataset(tmp_path) -> None:
    import io
    import json

    from indodax_lab.cli.shared_cash import main

    out = io.StringIO()
    code = main(
        ["--research-root", str(tmp_path), "--strategy", "c04", "--pairs", "btc_idr,eth_idr"],
        stdout=out,
    )
    assert code == 2
    assert json.loads(out.getvalue())["error"] == "DATASET_NOT_REGISTERED:btc_idr:1h"
