"""Observation wiring shared by the local demo and live-sandbox apps (local only)."""

from __future__ import annotations

import logging
import math
import os
import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from indodax_lab.api.services.observation import (
    EquityHistoryStore,
    EquityPoint,
    MarkSnapshot,
)
from indodax_lab.api.services.observed_reconciliation import ReconRun
from indodax_lab.backtest.risk import RiskPolicy

REPO_ROOT = Path(__file__).resolve().parent.parent
SANDBOX_POLICY = RiskPolicy(policy_id="LOCAL-SANDBOX", version="0")


def observation_root(name: str) -> Path:
    base = os.environ.get("LOCAL_OBSERVATION_ROOT")
    return Path(base) / name if base else REPO_ROOT / ".local-app" / "observations" / name


class DemoMarks:
    """Invented marks for demo mode; the demo banner already says all data is fake."""

    source = "demo.marks"
    PRICES = {"btc_idr": Decimal("1040000000"), "eth_idr": Decimal("52000000")}

    def get_marks(self) -> MarkSnapshot:
        return MarkSnapshot(dict(self.PRICES), datetime.now(UTC), self.source)


def seed_demo_history(store: EquityHistoryStore, equity_now: Decimal, cash: Decimal) -> None:
    """30 days of deterministic fake equity so charts and limits can be exercised."""
    if store.series():
        return
    now = datetime.now(UTC)
    steps = 30 * 24
    for i in range(steps + 1):
        at = now - timedelta(hours=steps - i)
        wave = Decimal(str(round(0.012 * math.sin(i / 37) + 0.006 * math.sin(i / 11), 6)))
        drift = Decimal(i) / Decimal(steps) * Decimal("0.01")
        equity = equity_now * (Decimal("0.985") + drift + wave)
        store.record(EquityPoint(at, equity, cash, max(equity - cash, Decimal("0"))))


def seed_demo_reconciliation(reconciler: Any, runs: int = 60) -> None:
    """Fake run history (all MATCH, jittered duration) so the page has a log to show."""
    if reconciler.store.recent(1):
        return
    template = reconciler.observe()
    now = datetime.now(UTC)
    for i in range(runs - 1, 0, -1):
        duration = 170 + (i * 37) % 60
        reconciler.store.append(
            ReconRun(
                0,
                now - reconciler.cadence * i,
                duration,
                template.result,
                template.checks,
                template.reason,
            )
        )
    reconciler.run_once()


def start_sampler_on_startup(app: Any, interval_seconds: float = 10.0) -> None:
    """Record observed equity while the local app runs; stops with the app."""
    stop = threading.Event()

    def loop() -> None:
        tick = 0
        while not stop.is_set():
            try:
                if app.state.reconciler is not None:
                    app.state.reconciler.run_once()
                if tick % 6 == 0:  # equity is throttled to one point a minute anyway
                    app.state.insight_service.sample()
                tick += 1
            except Exception:  # noqa: BLE001 - observation must not take the local app down
                logging.getLogger(__name__).warning("equity sample failed", exc_info=True)
            stop.wait(interval_seconds)

    thread = threading.Thread(target=loop, name="equity-sampler", daemon=True)
    app.add_event_handler("startup", thread.start)
    app.add_event_handler("shutdown", stop.set)
