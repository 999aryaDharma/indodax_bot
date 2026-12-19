"""Valuation, equity history and limit utilization from observations (read-only)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from indodax_lab.api.contracts.production import (
    AssetValuationView,
    EquityHistoryView,
    EquityPointView,
    ResourceEvidence,
    RiskLimitItemView,
    RiskLimitsView,
    ValuationView,
)
from indodax_lab.api.services.observation import (
    EquityHistoryStore,
    EquityMetrics,
    EquityPoint,
    MarkPriceSource,
    MarksUnavailable,
    Valuation,
    downsample,
    equity_metrics,
    value_portfolio,
)
from indodax_lab.api.services.production_read import ProductionReadService
from indodax_lab.backtest.risk import RiskPolicy

RANGES = {
    "1h": timedelta(hours=1),
    "6h": timedelta(hours=6),
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "90d": timedelta(days=90),
}
WARN_AT = Decimal("0.7")
# The sampler writes about once a minute; past this the last point is history, not "now".
SAMPLE_STALE_AFTER = timedelta(minutes=15)
ZERO = Decimal("0")
FRACTION_PLACES = Decimal("0.000001")
MONEY_PLACES = Decimal("0.01")


def _money(value: Decimal | None) -> Decimal | None:
    """Derived money (marks x quantity) is rounded to 0.01; source balances stay exact."""
    return None if value is None else value.quantize(MONEY_PLACES)


def _frac(value: Decimal | None) -> Decimal | None:
    """Fractions are display ratios: fixed places, never scientific notation."""
    return None if value is None else value.quantize(FRACTION_PLACES)


def _evidence(
    status: str,
    source: str,
    *,
    as_of: datetime | None = None,
    reason: str | None = None,
    fresh: bool = False,
    revision: str | None = None,
) -> ResourceEvidence:
    return ResourceEvidence(
        status=status,  # type: ignore[arg-type]
        source=source,
        as_of=as_of,
        source_updated_at=as_of if fresh else None,
        source_revision=revision,
        freshness="FRESH" if fresh else "UNKNOWN",
        reason=reason,
    )


class ProductionInsightService:
    """Never invents a number: a missing source yields UNAVAILABLE with its reason."""

    def __init__(
        self,
        read_service: ProductionReadService,
        *,
        mark_source: MarkPriceSource | None = None,
        equity_store: EquityHistoryStore | None = None,
        policy_reader: Callable[[], RiskPolicy | None] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._read = read_service
        self._marks = mark_source
        self._store = equity_store
        self._policy_reader = policy_reader
        self._clock = clock or (lambda: datetime.now(UTC))

    # -- valuation ------------------------------------------------------------------------
    def valuation_model(self) -> tuple[Valuation | None, ValuationView]:
        now = self._clock()
        portfolio = self._read.portfolio_view()
        if portfolio.evidence.status != "AVAILABLE":
            return None, ValuationView(
                evidence=_evidence(
                    "UNAVAILABLE",
                    "production.valuation",
                    as_of=now,
                    reason=portfolio.evidence.reason or "PORTFOLIO_UNAVAILABLE",
                )
            )
        marks = None
        marks_reason: str | None = None
        if self._marks is None:
            marks_reason = "MARK_SOURCE_NOT_CONFIGURED"
        else:
            try:
                marks = self._marks.get_marks()
            except MarksUnavailable as exc:
                marks_reason = f"MARKS_UNAVAILABLE:{exc}"
        quote = portfolio.quote_currency or "idr"
        valuation = value_portfolio({b.currency: b.total for b in portfolio.balances}, marks, quote)
        equity = valuation.equity
        assets = tuple(
            AssetValuationView(
                currency=a.currency,
                total=a.total,
                mark_price=a.mark_price,
                value=_money(a.value),
                weight=_frac(a.value / equity) if (a.value is not None and equity) else None,
            )
            for a in valuation.assets
        )
        reason = None
        if equity is None:
            reason = marks_reason or f"UNPRICED_ASSETS:{','.join(valuation.unpriced)}"
        fraction = None
        if equity and valuation.exposure is not None:
            fraction = _frac(valuation.exposure / equity)
        return valuation, ValuationView(
            evidence=_evidence(
                "AVAILABLE" if equity is not None else "PARTIAL",
                "production.valuation",
                as_of=now,
                reason=reason,
                fresh=equity is not None,
            ),
            quote_currency=quote,
            equity=_money(equity),
            cash=valuation.cash,
            exposure=_money(valuation.exposure),
            exposure_fraction=fraction,
            assets=assets,
            unpriced=valuation.unpriced,
            marks_source=getattr(self._marks, "source", None),
            marks_as_of=valuation.marks_as_of,
        )

    def valuation(self) -> ValuationView:
        return self.valuation_model()[1]

    def sample(self) -> bool:
        """Record one observed equity point (sampler thread). False when skipped."""
        if self._store is None:
            return False
        valuation, _ = self.valuation_model()
        if valuation is None or valuation.equity is None or valuation.exposure is None:
            return False
        return self._store.record(
            EquityPoint(
                self._clock().astimezone(UTC),
                valuation.equity,
                valuation.cash,
                valuation.exposure,
            )
        )

    # -- history --------------------------------------------------------------------------
    def history(self, range_key: str) -> EquityHistoryView:
        if range_key not in RANGES:
            raise ValueError("RANGE_UNKNOWN")
        now = self._clock()
        source = "production.equity_history"
        if self._store is None:
            return EquityHistoryView(
                evidence=_evidence(
                    "UNAVAILABLE", source, as_of=now, reason="OBSERVATION_STORE_NOT_CONFIGURED"
                ),
                range=range_key,
            )
        metrics = equity_metrics(self._store, now)
        if metrics is None:
            return EquityHistoryView(
                evidence=_evidence("UNAVAILABLE", source, as_of=now, reason="NO_OBSERVATIONS_YET"),
                range=range_key,
            )
        points = downsample(self._store.series(now - RANGES[range_key]))
        stale = now - metrics.current_at > SAMPLE_STALE_AFTER
        pnl = None if stale else metrics.current - metrics.day_open
        evidence = _evidence(
            "AVAILABLE", source, as_of=now, fresh=True, reason="OBSERVED_SINCE_FIRST_SAMPLE"
        )
        if stale:  # sampling stopped (an unpriced coin, no marks): the day is unknown, not zero
            evidence = evidence.model_copy(update={
                "freshness": "STALE", "source_updated_at": metrics.current_at,
                "reason": "NO_RECENT_EQUITY_SAMPLE",
            })
        return EquityHistoryView(
            evidence=evidence,
            range=range_key,
            points=tuple(
                EquityPointView(at=p.at, equity=p.equity, cash=p.cash, exposure=p.exposure)
                for p in points
            ),
            observed_since=metrics.observed_since,
            peak=_money(metrics.peak),
            peak_at=metrics.peak_at,
            drawdown=None if stale else _frac(metrics.drawdown),
            day_open=_money(metrics.day_open),
            day_open_basis=metrics.day_open_basis,
            week_open=_money(metrics.week_open),
            week_open_basis=metrics.week_open_basis,
            daily_pnl=_money(pnl),
            daily_pnl_fraction=(
                _frac(pnl / metrics.day_open) if pnl is not None and metrics.day_open else None
            ),
            total_points=metrics.points,
        )

    # -- limits ---------------------------------------------------------------------------
    def risk_limits(self) -> RiskLimitsView:
        now = self._clock()
        source = "production.risk_policy"
        policy = self._policy_reader() if self._policy_reader else None
        if policy is None:
            return RiskLimitsView(
                evidence=_evidence(
                    "UNAVAILABLE", source, as_of=now, reason="RISK_POLICY_NOT_PROVIDED"
                )
            )
        valuation, _ = self.valuation_model()
        metrics = equity_metrics(self._store, now) if self._store is not None else None
        items = self._items(policy, valuation, metrics)
        known = [i for i in items if i.status != "UNAVAILABLE"]
        complete = len(known) == len(items)
        return RiskLimitsView(
            evidence=_evidence(
                "AVAILABLE" if complete else "PARTIAL",
                source,
                as_of=now,
                fresh=bool(known),
                revision=f"{policy.policy_id}:{policy.version}",
                reason=None if complete else "SOME_UTILIZATION_NOT_OBSERVABLE",
            ),
            policy_id=policy.policy_id,
            policy_version=policy.version,
            warn_at=WARN_AT,
            items=items,
        )

    @staticmethod
    def _item(
        key: str,
        label: str,
        used: Decimal | None,
        limit: Decimal,
        unit: str = "FRACTION",
        basis: str | None = None,
    ) -> RiskLimitItemView:
        if used is None or limit <= 0:
            return RiskLimitItemView(
                key=key,
                label=label,
                limit=limit,
                unit=unit,  # type: ignore[arg-type]
                basis=basis,
            )
        ratio = used / limit
        utilization = _frac(ratio)
        status = "BREACH" if ratio >= 1 else "WARN" if ratio >= WARN_AT else "WITHIN_LIMIT"
        return RiskLimitItemView(
            key=key,
            label=label,
            used=used if unit == "COUNT" else _frac(used),
            limit=limit,
            unit=unit,  # type: ignore[arg-type]
            utilization=utilization,
            status=status,
            basis=basis,
        )

    def _items(
        self, policy: RiskPolicy, valuation: Valuation | None, metrics: EquityMetrics | None
    ) -> tuple[RiskLimitItemView, ...]:
        # The brakes the trader enforces run on the bot ledger's equity: show those numbers when
        # the risk manager is there, not the whole account (which holds the owner's own coins).
        engine = getattr(self._read, "risk_engine", None)
        manager = getattr(engine, "risk_manager", None)
        enforced = manager is not None and hasattr(manager, "last_observed_equity")
        current = manager.last_observed_equity if enforced else metrics.current if metrics else None

        def loss(open_equity: Decimal | None) -> Decimal | None:
            if current is None or not open_equity:
                return None
            return max(ZERO, (open_equity - current) / open_equity)

        if enforced:
            day_open, week_open = manager.daily_start_equity, manager.weekly_start_equity
            drawdown = loss(manager.peak_equity)
            loss_basis = peak_basis = "BOT_LEDGER"
        else:
            day_open = metrics.day_open if metrics else None
            week_open = metrics.week_open if metrics else None
            drawdown = metrics.drawdown if metrics else None
            loss_basis, peak_basis = None, "OBSERVED_PEAK"

        equity = valuation.equity if valuation else None
        exposure_fraction = None
        largest = None
        count = None
        if valuation is not None and equity:
            if valuation.exposure is not None:
                exposure_fraction = valuation.exposure / equity
            values = [a.value for a in valuation.assets if a.value is not None]
            largest = (max(values) / equity) if values else ZERO
            count = Decimal(len(values))
        count_basis = "ACCOUNT_WIDE"
        # The position limit is the bot's: with a ledger, the owner's own coins are not slots.
        reader = getattr(self._read, "positions_view", None)
        positions = reader() if callable(reader) else None
        if positions is not None and positions.evidence.status != "UNAVAILABLE":
            count = Decimal(sum(1 for p in positions.data if Decimal(str(p.base_qty)) > 0))
            count_basis = "BOT_LEDGER"
        return (
            self._item(
                "daily_loss",
                "Daily loss",
                loss(day_open),
                policy.max_daily_loss_fraction,
                basis=loss_basis or (metrics.day_open_basis if metrics else None),
            ),
            self._item(
                "weekly_loss",
                "Weekly loss",
                loss(week_open),
                policy.max_weekly_loss_fraction,
                basis=loss_basis or (metrics.week_open_basis if metrics else None),
            ),
            self._item(
                "drawdown",
                "Drawdown",
                drawdown,
                policy.max_drawdown_halt_fraction,
                basis=peak_basis,
            ),
            self._item(
                "gross_exposure", "Gross exposure", exposure_fraction, policy.max_account_leverage
            ),
            self._item(
                "single_asset",
                "Single-asset concentration",
                largest,
                policy.max_position_fraction,
            ),
            self._item(
                "open_positions",
                "Open positions",
                count,
                Decimal(policy.max_open_positions),
                unit="COUNT",
                basis=count_basis,
            ),
        )
