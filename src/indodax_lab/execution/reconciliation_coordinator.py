"""Coordinator that couples reconciliation evidence with durable cursor advancement."""

from __future__ import annotations

from collections.abc import Callable, Sequence, Set
from dataclasses import dataclass
from datetime import datetime

from indodax_lab.backtest.ledger import ResearchLedger
from indodax_lab.execution.fill_ingestion import FillIngestionStatus, VenueFillIngester
from indodax_lab.execution.read_only_reconciler import (
    PrivateReadOnlyReconciliationService,
)
from indodax_lab.execution.reconciliation import (
    ReconciliationIssue,
    ReconciliationReport,
    ReconciliationStatus,
)
from indodax_lab.execution.reconciliation_store import (
    ReconciliationCursor,
    ReconciliationCursorStore,
)


@dataclass(frozen=True)
class ReconciliationCycleResult:
    """One durable reconciliation cycle and its cursor movement."""

    report: ReconciliationReport
    cursor_before: ReconciliationCursor
    cursor_after: ReconciliationCursor

    @property
    def cursor_advanced(self) -> bool:
        return self.cursor_after.revision > self.cursor_before.revision


class DurableReconciliationCoordinator:
    """Advance the fill-history cursor without ever skipping a fill that could still be booked.

    Without fill ingestion the cursor moves only after a healthy cycle (an unbooked fill must stay
    in the window). With ingestion it moves every cycle, because ingestion is idempotent and a
    long red spell must not push the window past Indodax's 7-day history limit (I2); it then
    stops at the newest fill of a full (saturated) page, at the oldest quarantined fill and at
    the oldest open order the bot holds no venue id for (its fills may not be recognisable yet).
    """

    def __init__(
        self,
        *,
        service: PrivateReadOnlyReconciliationService,
        cursor_store: ReconciliationCursorStore,
        scope_id: str,
        overlap_ms: int = 5000,
        fill_ingester: VenueFillIngester | None = None,
    ) -> None:
        if not scope_id.strip():
            raise ValueError("RECONCILIATION_SCOPE_REQUIRED")
        if overlap_ms < 0:
            raise ValueError("RECONCILIATION_CURSOR_OVERLAP_INVALID")
        self.service = service
        self.cursor_store = cursor_store
        self.scope_id = scope_id
        self.overlap_ms = overlap_ms
        self.fill_ingester = fill_ingester

    def run(
        self,
        *,
        ledger: ResearchLedger,
        tracked_pairs: Sequence[str],
        expected_open_order_ids: Set[str] | Callable[[], Set[str]],
        evaluation_time: datetime,
        history_limit: int = 1000,
        auto_ingest_fills: bool = False,
    ) -> ReconciliationCycleResult:
        cursor = self.cursor_store.load(self.scope_id)
        if cursor is None:
            raise RuntimeError("RECONCILIATION_CURSOR_NOT_INITIALIZED")

        end_ms = int(evaluation_time.timestamp() * 1000)
        ingester = self.fill_ingester
        client = getattr(self.service, "client", None)
        ingesting = (
            auto_ingest_fills and ingester is not None and hasattr(client, "get_trade_fills")
        )
        hold_ms = end_ms
        issues: list[ReconciliationIssue] = []

        # Ingest fills into ledger before reconciliation if requested; one pair's bad fill or
        # failed read never stops the other pairs.
        if ingesting:
            for pair in tracked_pairs:
                try:
                    pair_fills = client.get_trade_fills(
                        pair,
                        start_time_ms=cursor.next_start_ms,
                        end_time_ms=end_ms,
                        limit=history_limit,
                        sort="asc",
                    )
                except Exception as exc:  # noqa: BLE001 - named below; the cursor stays put
                    issues.append(ReconciliationIssue(
                        "FILL_READ_FAILED", f"pair={pair} {type(exc).__name__}:{exc}"[:300]
                    ))
                    hold_ms = cursor.next_start_ms
                    continue
                # A full page proves nothing after its newest fill: the cursor may move up to it,
                # never past it, and the report stays red until a page comes back short.
                newest = getattr(client, "saturated", {}).get(pair)
                if newest is None and pair_fills and len(pair_fills) >= history_limit:
                    newest = max(fill.timestamp for fill in pair_fills)
                if newest is not None:
                    issues.append(ReconciliationIssue(
                        "FILL_WINDOW_SATURATED",
                        f"pair={pair} page of {history_limit} fills is full up to {newest}",
                    ))
                    hold_ms = min(hold_ms, _ms(newest))
                by_id = {fill.fill_id: fill for fill in pair_fills}
                for result in ingester.ingest_fills(pair_fills) or ():
                    if result.status != FillIngestionStatus.REJECTED:
                        continue
                    fill = by_id[result.fill_id]
                    issues.append(ReconciliationIssue(
                        "FILL_QUARANTINED",
                        f"pair={pair} fill_id={fill.fill_id} order_id={fill.order_id} "
                        f"reason={result.error}",
                    ))
                    hold_ms = min(hold_ms, _ms(fill.timestamp))
            oms_store = getattr(ingester, "oms_store", None)
            if oms_store is not None:
                for order in oms_store.load_nonterminal_orders():
                    if not order.venue_order_id:
                        hold_ms = min(hold_ms, _ms(order.created_at))

        # Orders the ingestion just filled are no longer open: resolve the expectation after it.
        if callable(expected_open_order_ids):
            expected_open_order_ids = expected_open_order_ids()
        report = self.service.run(
            ledger=ledger,
            tracked_pairs=tracked_pairs,
            expected_open_order_ids=expected_open_order_ids,
            fill_window_start_ms=cursor.next_start_ms,
            evaluation_time=evaluation_time,
            history_limit=history_limit,
        )
        if issues:
            report = ReconciliationReport(
                status=ReconciliationStatus.HALT_NEW_ORDERS,
                evaluated_at=report.evaluated_at,
                issues=report.issues + tuple(issues),
            )
        if (not ingesting and not report.healthy) or hold_ms < cursor.next_start_ms:
            return ReconciliationCycleResult(
                report=report,
                cursor_before=cursor,
                cursor_after=cursor,
            )

        advanced = self.cursor_store.advance_after_healthy(
            cursor,
            observed_end_ms=hold_ms,
            overlap_ms=self.overlap_ms,
            at=evaluation_time,
        )
        return ReconciliationCycleResult(
            report=report,
            cursor_before=cursor,
            cursor_after=advanced,
        )


def _ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)
