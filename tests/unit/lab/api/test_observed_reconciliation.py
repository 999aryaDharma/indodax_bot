from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from indodax_lab.api.services.observed_reconciliation import (
    ObservedReconciler,
    ReconRunStore,
    build_detail,
)

T0 = datetime(2026, 10, 2, 12, 0, tzinfo=UTC)


class Balance:
    def __init__(self, total: str) -> None:
        self.total = Decimal(total)


class Venue:
    def __init__(self, balances: dict[str, str], open_orders: int = 0) -> None:
        self.balances = {k: Balance(v) for k, v in balances.items()}
        self.open_orders = open_orders

    def get_account_snapshot(self) -> SimpleNamespace:
        return SimpleNamespace(balances=self.balances)

    def get_open_orders(self, pair: str) -> tuple[int, ...]:
        return tuple(range(self.open_orders))


class Ledger:
    def __init__(self, cash: str, positions: dict[str, str], orders: dict | None = None) -> None:
        self._snapshot = SimpleNamespace(
            cash=Decimal(cash),
            positions={p: {"base_qty": Decimal(q)} for p, q in positions.items()},
            orders=orders or {},
        )

    def restore(self, **_kwargs: object) -> SimpleNamespace:
        return self._snapshot


def reconciler(tmp_path: Path, venue: Venue, ledger: Ledger | None, clock=lambda: T0):
    return ObservedReconciler(
        venue=venue,
        execution_store=ledger,
        store=ReconRunStore(tmp_path / "recon.sqlite3"),
        clock=clock,
    )


def test_matching_ledger_and_venue_is_a_match(tmp_path: Path) -> None:
    rec = reconciler(
        tmp_path, Venue({"idr": "1000", "btc": "0.5"}), Ledger("1000", {"btc_idr": "0.5"})
    )
    run = rec.run_once()
    assert run.result == "MATCH"
    assert {c.key for c in run.checks} == {"cash", "asset:btc", "open_orders"}
    assert all(c.delta == "0" for c in run.checks)


def test_cash_difference_is_flagged_as_the_only_mismatch(tmp_path: Path) -> None:
    rec = reconciler(
        tmp_path, Venue({"idr": "900", "btc": "0.5"}), Ledger("1000", {"btc_idr": "0.5"})
    )
    run = rec.run_once()
    assert run.result == "MISMATCH"
    assert [c.key for c in run.checks if c.result == "MISMATCH"] == ["cash"]
    assert next(c for c in run.checks if c.key == "cash").delta == "-100"


def test_untracked_venue_asset_is_a_mismatch(tmp_path: Path) -> None:
    rec = reconciler(tmp_path, Venue({"idr": "1000", "eth": "2"}), Ledger("1000", {}))
    run = rec.run_once()
    assert run.result == "MISMATCH"
    assert next(c for c in run.checks if c.key == "asset:eth").internal == "0"


def test_without_a_ledger_the_run_is_unavailable_not_a_match(tmp_path: Path) -> None:
    run = reconciler(tmp_path, Venue({"idr": "1"}), None).run_once()
    assert run.result == "UNAVAILABLE"
    assert run.reason == "NO_INTERNAL_LEDGER"
    assert run.checks == ()


def test_venue_failure_is_recorded_without_raising(tmp_path: Path) -> None:
    class Broken(Venue):
        def get_account_snapshot(self) -> SimpleNamespace:
            raise TimeoutError

    run = reconciler(tmp_path, Broken({}), Ledger("1", {})).run_once()
    assert run.result == "UNAVAILABLE"
    assert run.reason == "OBSERVATION_FAILED:TimeoutError"


def test_working_orders_are_compared_with_venue_open_orders(tmp_path: Path) -> None:
    ledger = Ledger("1000", {"btc_idr": "0"}, {"o1": {"pair": "btc_idr", "state": "ACKNOWLEDGED"}})
    run = reconciler(tmp_path, Venue({"idr": "1000"}, open_orders=0), ledger).run_once()
    assert next(c for c in run.checks if c.key == "open_orders").result == "MISMATCH"


def test_consecutive_matches_reset_after_a_mismatch(tmp_path: Path) -> None:
    venue = Venue({"idr": "1000"})
    rec = reconciler(tmp_path, venue, Ledger("1000", {}))
    rec.run_once()
    rec.run_once()
    venue.balances["idr"] = Balance("1")
    rec.run_once()
    venue.balances["idr"] = Balance("1000")
    rec.run_once()
    assert rec.store.consecutive_matches() == 1
    assert rec.store.last_match_at() == T0


def test_reader_reports_stale_runs_as_unavailable(tmp_path: Path) -> None:
    now = [T0]
    rec = reconciler(tmp_path, Venue({"idr": "1000"}), Ledger("1000", {}), clock=lambda: now[0])
    rec.run_once()
    fresh = rec.as_reader()()
    assert fresh.evidence.status == "AVAILABLE" and fresh.healthy is True
    now[0] = T0 + timedelta(minutes=10)
    stale = rec.as_reader()()
    assert stale.evidence.status == "UNAVAILABLE"
    assert stale.evidence.reason == "OBSERVED_RECONCILIATION_STALE"


def test_detail_lists_runs_newest_first_with_duration_stats(tmp_path: Path) -> None:
    rec = reconciler(tmp_path, Venue({"idr": "1000"}), Ledger("1000", {}))
    for _ in range(3):
        rec.run_once()
    detail = build_detail(rec)
    assert detail.result == "MATCH"
    assert [run.revision for run in detail.runs] == [3, 2, 1]
    assert detail.consecutive_ok == 3
    assert detail.action_taken is None
    assert detail.duration_max_ms is not None and detail.duration_p95_ms is not None


def test_detail_without_runs_is_unavailable(tmp_path: Path) -> None:
    detail = build_detail(reconciler(tmp_path, Venue({}), None))
    assert detail.evidence.reason == "NO_RUN_YET"
