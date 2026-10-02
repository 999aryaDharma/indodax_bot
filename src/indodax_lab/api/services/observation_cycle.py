"""One observation tick shared by the Production console runtime and the local apps."""

from __future__ import annotations

import logging
import threading
from typing import Any

EQUITY_EVERY = 6  # reconciliation runs every tick; equity is throttled to about a minute

log = logging.getLogger(__name__)


def observation_from_snapshot(snapshot: Any) -> dict[str, Any]:
    """The facts the incident detector needs, taken only from what the read service reported."""
    overview = snapshot.overview
    reconciliation = snapshot.reconciliation
    reported = reconciliation.evidence.status == "AVAILABLE"
    return {
        "mode": overview.mode,
        "venue_health": overview.venue_health,
        "market_health": overview.market_health,
        "risk_status": overview.risk_status,
        "unknown_orders": overview.unknown_orders_count,
        "kill_switch": snapshot.risk.kill_switch_active,
        "reconciliation_healthy": reconciliation.healthy if reported else None,
        "mismatch_count": reconciliation.mismatch_count if reported else None,
        "recon_revision": reconciliation.evidence.source_revision,
    }


def run_observation_cycle(app: Any, tick: int) -> None:
    """Reconcile, sample equity and feed the incident detector; one failure never stops the rest."""
    state = app.state
    steps = []
    if state.reconciler is not None:
        steps.append(state.reconciler.run_once)
    if tick % EQUITY_EVERY == 0:
        steps.append(state.insight_service.sample)
    if state.incident_detector is not None:
        service = state.resolve_production_service()
        steps.append(
            lambda: state.incident_detector.observe(
                observation_from_snapshot(service.snapshot(request_id="observation-cycle"))
            )
        )
    for step in steps:
        try:
            step()
        except Exception:  # noqa: BLE001 - observation must never take the console down
            log.warning("observation step failed", exc_info=True)


def start_observation_thread(
    app: Any, interval_seconds: float
) -> tuple[threading.Thread, threading.Event]:
    """Daemon loop around `run_observation_cycle`; set the returned event to stop it."""
    stop = threading.Event()

    def loop() -> None:
        tick = 0
        while not stop.is_set():
            run_observation_cycle(app, tick)
            tick += 1
            stop.wait(interval_seconds)

    thread = threading.Thread(target=loop, name="observation-cycle", daemon=True)
    thread.start()
    return thread, stop
