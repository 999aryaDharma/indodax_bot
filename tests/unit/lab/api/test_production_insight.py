from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from indodax_lab.api.contracts.production import BalanceView, PortfolioView, ResourceEvidence
from indodax_lab.api.services.observation import (
    EquityHistoryStore,
    EquityPoint,
    MarkSnapshot,
    MarksUnavailable,
)
from indodax_lab.api.services.production_insight import ProductionInsightService
from indodax_lab.backtest.risk import RiskPolicy

NOW = datetime(2026, 10, 2, 12, 0, tzinfo=UTC)


def portfolio(available: bool = True) -> PortfolioView:
    evidence = ResourceEvidence(
        status="AVAILABLE" if available else "UNAVAILABLE",
        source="production.venue_account",
        reason=None if available else "VENUE_ACCOUNT_UNAVAILABLE",
    )
    if not available:
        return PortfolioView(evidence=evidence)
    return PortfolioView(
        evidence=evidence,
        balances=(
            BalanceView(
                currency="idr", available=Decimal("1000"), hold=Decimal("0"), total=Decimal("1000")
            ),
            BalanceView(
                currency="btc", available=Decimal("1"), hold=Decimal("0"), total=Decimal("1")
            ),
        ),
        quote_currency="idr",
        balance_authority="AVAILABLE",
    )


class Marks:
    source = "test.marks"

    def __init__(self, price: str | None) -> None:
        self.price = price

    def get_marks(self) -> MarkSnapshot:
        if self.price is None:
            raise MarksUnavailable("TimeoutError")
        return MarkSnapshot({"btc_idr": Decimal(self.price)}, NOW, self.source)


def service(
    tmp_path: Path,
    *,
    available: bool = True,
    price: str | None = "9000",
    policy: RiskPolicy | None = None,
    store: bool = True,
) -> ProductionInsightService:
    read = SimpleNamespace(portfolio_view=lambda: portfolio(available))
    history = (
        EquityHistoryStore(tmp_path / "e.sqlite3", min_interval=timedelta(0)) if store else None
    )
    return ProductionInsightService(
        read,  # type: ignore[arg-type]
        mark_source=Marks(price),
        equity_store=history,
        policy_reader=(lambda: policy) if policy else None,
        clock=lambda: NOW,
    )


def test_valuation_values_assets_at_marks(tmp_path: Path) -> None:
    view = service(tmp_path).valuation()
    assert view.evidence.status == "AVAILABLE"
    assert view.equity == Decimal("10000")
    assert view.exposure_fraction == Decimal("0.9")
    assert view.assets[0].weight == Decimal("0.9")


def test_valuation_reports_missing_marks_instead_of_guessing(tmp_path: Path) -> None:
    view = service(tmp_path, price=None).valuation()
    assert view.evidence.status == "PARTIAL"
    assert view.equity is None
    assert view.evidence.reason == "MARKS_UNAVAILABLE:TimeoutError"


def test_a_partial_valuation_keeps_its_marks_through_the_api(tmp_path: Path) -> None:
    """One coin without a market (RNDR after its rename) must not hide every other mark."""
    from indodax_lab.api.contracts.common import ApiEnvelope
    from indodax_lab.api.routers.production_insight import _envelope

    view = service(tmp_path, price=None).valuation()
    body = _envelope(SimpleNamespace(state=SimpleNamespace(request_id="r")), view, "s")
    assert body["status"] == view.evidence.status == "PARTIAL"
    ApiEnvelope.model_validate(body)


def test_a_stopped_equity_series_never_reports_a_zero_day(tmp_path: Path) -> None:
    svc = service(tmp_path)
    assert svc._store is not None
    svc._store.record(
        EquityPoint(NOW - timedelta(hours=30), Decimal("11000"), Decimal("0"), Decimal("0"))
    )
    view = svc.history("24h")
    assert view.daily_pnl is None and view.daily_pnl_fraction is None and view.drawdown is None
    assert view.evidence.freshness == "STALE"
    assert view.evidence.reason == "NO_RECENT_EQUITY_SAMPLE"
    assert view.evidence.source_updated_at == NOW - timedelta(hours=30)
    assert view.peak == Decimal("11000")


def test_valuation_unavailable_without_portfolio_authority(tmp_path: Path) -> None:
    view = service(tmp_path, available=False).valuation()
    assert view.evidence.status == "UNAVAILABLE"
    assert view.evidence.reason == "VENUE_ACCOUNT_UNAVAILABLE"


def test_sample_records_once_per_interval(tmp_path: Path) -> None:
    svc = service(tmp_path)
    assert svc.sample() is True
    assert svc.history("24h").total_points == 1


def test_sample_skipped_when_equity_is_unknown(tmp_path: Path) -> None:
    assert service(tmp_path, price=None).sample() is False


def test_history_states_why_it_is_empty(tmp_path: Path) -> None:
    assert (
        service(tmp_path, store=False).history("24h").evidence.reason
        == "OBSERVATION_STORE_NOT_CONFIGURED"
    )
    assert service(tmp_path).history("24h").evidence.reason == "NO_OBSERVATIONS_YET"
    with pytest.raises(ValueError, match="RANGE_UNKNOWN"):
        service(tmp_path).history("5y")


def test_limits_unavailable_without_a_policy(tmp_path: Path) -> None:
    view = service(tmp_path).risk_limits()
    assert view.evidence.status == "UNAVAILABLE"
    assert view.evidence.reason == "RISK_POLICY_NOT_PROVIDED"
    assert view.items == ()


def test_limits_flag_warn_and_breach_from_observed_equity(tmp_path: Path) -> None:
    policy = RiskPolicy(
        policy_id="p",
        version="1",
        max_daily_loss_fraction=Decimal("0.05"),
        max_drawdown_halt_fraction=Decimal("0.15"),
    )
    svc = service(tmp_path, policy=policy)
    store = svc._store
    assert store is not None
    store.record(EquityPoint(NOW - timedelta(days=1), Decimal("11000"), Decimal("0"), Decimal("0")))
    store.record(
        EquityPoint(NOW - timedelta(hours=1), Decimal("12000"), Decimal("0"), Decimal("0"))
    )
    store.record(
        EquityPoint(NOW - timedelta(minutes=1), Decimal("10000"), Decimal("1000"), Decimal("9000"))
    )
    items = {item.key: item for item in svc.risk_limits().items}
    assert items["daily_loss"].status == "BREACH"  # 11000 -> 10000 is 9.1% against 5%
    assert items["drawdown"].used == Decimal("0.166667")  # 2000 / 12000, six places
    assert items["drawdown"].status == "BREACH"  # 16.7% against 15%
    assert items["single_asset"].used == Decimal("0.9")
    assert items["open_positions"].unit == "COUNT"


def test_limits_without_observations_stay_unavailable_per_item(tmp_path: Path) -> None:
    policy = RiskPolicy(policy_id="p", version="1")
    view = service(tmp_path, policy=policy).risk_limits()
    by_key = {item.key: item for item in view.items}
    assert by_key["daily_loss"].status == "UNAVAILABLE"
    assert by_key["gross_exposure"].status == "BREACH" or by_key["gross_exposure"].status == "WARN"
    assert view.evidence.status == "PARTIAL"


def test_limits_show_the_brakes_the_trader_enforces_on_its_ledger(tmp_path: Path) -> None:
    """The account holds the owner's coins too; the daily, weekly and drawdown brakes run on the
    bot ledger's equity in the risk manager, and the console shows those numbers."""
    from indodax_lab.api.services.health_words import risk_state_word
    from indodax_lab.backtest.risk import PortfolioRiskManager

    policy = RiskPolicy(policy_id="p", version="1", max_daily_loss_fraction=Decimal("0.03"))
    manager = PortfolioRiskManager(policy, Decimal("500000"), NOW - timedelta(days=2))
    manager.observe_equity(Decimal("510000"), NOW - timedelta(hours=2))  # new peak, same day
    manager.observe_equity(Decimal("500000"), NOW - timedelta(minutes=1))
    svc = service(tmp_path, policy=policy)
    svc._read.risk_engine = SimpleNamespace(risk_manager=manager)

    items = {item.key: item for item in svc.risk_limits().items}

    assert items["drawdown"].used == Decimal("0.019608")  # 10000 / 510000
    assert items["drawdown"].basis == "BOT_LEDGER"
    assert items["daily_loss"].status != "UNAVAILABLE"
    assert items["daily_loss"].basis == "BOT_LEDGER"
    # One limit that cannot be evaluated is not "within limits".
    partial = SimpleNamespace(risk_limits=lambda: SimpleNamespace(items=[
        SimpleNamespace(status="WITHIN_LIMIT"), SimpleNamespace(status="UNAVAILABLE")]))
    assert risk_state_word(partial) == "UNKNOWN"
