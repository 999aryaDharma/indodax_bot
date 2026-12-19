"""Observation wiring shared by the local demo and live-sandbox apps (local only)."""

from __future__ import annotations

import math
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from indodax_lab.api.contracts.production import LedgerView
from indodax_lab.api.services.ledger_view import build_ledger_view
from indodax_lab.api.services.observation import (
    EquityHistoryStore,
    EquityPoint,
    MarkSnapshot,
)
from indodax_lab.api.services.observation_cycle import start_observation_thread
from indodax_lab.api.services.observed_reconciliation import ReconRun
from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.ledger import ResearchLedger
from indodax_lab.backtest.orders import Fill
from indodax_lab.backtest.risk import RiskPolicy
from indodax_lab.control.night_permission import NightPermissionStore, night_view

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


def demo_ledger_view() -> LedgerView:
    """Fake bot ledger: a winner, a loser, a fee-only loss and a pair still held."""
    now = datetime.now(UTC)
    ledger = ResearchLedger(Decimal("500000"), init_timestamp=now - timedelta(days=12))
    agents: dict[str, str] = {}
    for number, (hours, pair, side, qty, price, fee, agent) in enumerate((
        (250, "eth_idr", OrderSide.BUY, "0.0021", "50000000", "315", "demo-hybrid-reversion"),
        (238, "eth_idr", OrderSide.SELL, "0.0021", "51900000", "327", None),
        (170, "btc_idr", OrderSide.BUY, "0.00006", "1010000000", "182", "demo-ta-trend"),
        (169, "btc_idr", OrderSide.BUY, "0.00005", "1012000000", "152", "demo-ta-trend"),
        (150, "btc_idr", OrderSide.SELL, "0.00011", "994000000", "328", None),
        (90, "eth_idr", OrderSide.BUY, "0.002", "50500000", "303", "demo-hybrid-reversion"),
        (81, "eth_idr", OrderSide.SELL, "0.002", "50700000", "304", None),
        (6, "btc_idr", OrderSide.BUY, "0.0001", "1000000000", "300", "demo-ml-breakout"),
    ), start=1):
        fill_id = f"demo-ledger-{number}"
        ledger.process_fill(Fill(
            fill_id=fill_id, order_id=f"o{number}", event_id=f"e{number}", pair=pair, side=side,
            qty=Decimal(qty), price=Decimal(price), fees=Decimal(fee),
            timestamp=now - timedelta(hours=hours),
        ))
        if agent:
            agents[fill_id] = agent
    marks = {"btc_idr": Decimal("1008000000")}
    return build_ledger_view(
        ledger, agent_of_fill=agents.get, bot_equity=ledger.equity(marks), now=now
    )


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


DEMO_READINESS = {
    "gates": {
        "G0": {"status": "PASS", "signed_off_by": "demo", "signed_off_at": "2026-09-12"},
        "G1": {"status": "PASS", "signed_off_by": "demo", "signed_off_at": "2026-09-14"},
        "G2": {"status": "IN_REVIEW", "note": "Awaiting operator review (demo data)"},
        "G3": {"status": "IN_PROGRESS"},
        "G4": {"status": "BLOCKED", "note": "Restore drill not performed (demo data)"},
        "G5": {"status": "BLOCKED", "note": "Requires G4 before a read-only key is issued"},
    },
    "requirements": {
        "G3.days": {"current": 41},
        "G3.trades": {"current": 58},
        "G3.regimes": {"current": 2},
    },
}


def seed_demo_incidents(store: Any) -> None:
    """Fake incident history in the shape of a real month, so the console can be exercised."""
    if store.first_observation() is not None:
        return
    now = datetime.now(UTC)

    def at(days: float, minutes: float = 0.0) -> datetime:
        return now - timedelta(days=days) + timedelta(minutes=minutes)

    from indodax_lab.api.services.incidents import Condition

    def run(days, key, severity, title, subsystem, seconds, detail, extra=()):
        started = at(days)
        incident_id = store.open_incident(
            Condition(key, severity, title, subsystem, detail), started
        )
        for minutes, sev, sub, message, payload in extra:
            store.add_event(
                started + timedelta(minutes=minutes), sev, sub, message, payload, incident_id
            )
        store.close_incident(incident_id, started + timedelta(seconds=seconds), {"demo": True})

    run(
        12,
        "reconciliation_mismatch",
        "HALT",
        "Reconciliation mismatch: new orders halted",
        "reconciler",
        852,
        {"check": "idr_cash", "internal": 78220000, "venue": 78120000},
        [
            (
                0.25,
                "HALT",
                "reconciler",
                "Private API reconciliation failed · idr_cash delta -100000",
                {"check": "idr_cash", "delta": -100000, "action": "HALT_NEW_ORDERS"},
            ),
            (0.3, "CONTROL", "control", "Execution transitioned SHADOW → HALTED", {"to": "HALTED"}),
        ],
    )
    run(
        0.9,
        "venue_degraded",
        "WARN",
        "Private API rate limit burst",
        "venue",
        93,
        {"venue_health": "WARNING", "status_429": 3},
    )
    run(
        0.2,
        "venue_degraded",
        "WARN",
        "Venue latency exceeded p95 threshold",
        "venue",
        39,
        {"venue_health": "WARNING", "p95_ms": 1900},
    )


def seed_demo_audit(log: Any) -> None:
    """Fake audit trail in the shape of a real day; entries are hash-chained like real ones."""
    if log.entries(limit=1)[1]:
        return
    now = datetime.now(UTC)
    rows = [
        (
            780,
            "operator_arya",
            "operator",
            "INCIDENT_ACKNOWLEDGED",
            "inc_0044",
            "Reviewed venue latency spike",
            "OK",
        ),
        (
            700,
            "system",
            "system",
            "MODE_TRANSITION",
            "SHADOW → SHADOW",
            "No change after recovery check",
            "OK",
        ),
        (
            640,
            "system",
            "system",
            "RUNTIME_VERIFIED",
            "release demo-release-v1",
            "Scheduled 5-min verification",
            "OK",
        ),
        (
            560,
            "system",
            "system",
            "RECONCILIATION_PASSED",
            "revision 842",
            "Internal and venue state equal",
            "OK",
        ),
        (
            540,
            "system",
            "system",
            "BACKUP_UPLOAD",
            "snapshot_0921_0830",
            "Upload exceeded 60 s; retry queued",
            "FAILED",
        ),
        (
            480,
            "operator_arya",
            "operator",
            "APPROVED_ORDER",
            "ord_29310",
            "Within risk policy; deviation 0.15%",
            "OK",
        ),
        (
            420,
            "operator_arya",
            "operator",
            "REJECTED_ORDER",
            "ord_29304",
            "Price deviation above operator limit",
            "OK",
        ),
        (
            330,
            "system",
            "system",
            "RISK_POLICY_LOADED",
            "risk-prod-v2",
            "Daily policy refresh",
            "OK",
        ),
        (
            260,
            "system",
            "system",
            "CLOCK_OFFSET_WARNING",
            "market-gateway",
            "Offset reached 212 ms; auto-recovered",
            "WARN",
        ),
        (
            200,
            "operator_arya",
            "operator",
            "KILL_SWITCH_TEST",
            "kill_switch",
            "Dry run only; no state change",
            "OK",
        ),
        (
            120,
            "system",
            "system",
            "RELEASE_STARTED",
            "demo-release-v1",
            "Service restart after deploy",
            "OK",
        ),
    ]
    for minutes_ago, actor, actor_class, action, resource, reason, result in sorted(
        rows, reverse=True
    ):
        log.append(
            actor=actor,
            actor_class=actor_class,
            action=action,
            resource=resource,
            reason=reason,
            result=result,
            source="demo",
            at=now - timedelta(minutes=minutes_ago),
        )


def seed_demo_release(root: Any) -> None:
    """A real, verifiable demo release: genuine bundle hashes over the payload files written."""
    import json
    from pathlib import Path

    from indodax_lab.verification.release_bundle import create_release_bundle

    release = Path(root) / "release"
    if (release / "bundle.json").exists():
        return
    release.mkdir(parents=True, exist_ok=True)
    sha = "c2567f5960a1e4d8b7f30c9e51d2a48f6b0c3e77"
    payloads = {
        "config.payload": b"demo-config-v7",
        "schema.payload": b"demo-schema-v3",
        "feature_schema.payload": b"demo-feature-schema-fs18",
        "model.payload": b"demo-model-m02-xgb-023",
        "risk_policy.payload": b"demo-risk-policy-v12",
    }
    for name, data in payloads.items():
        (release / name).write_bytes(data)
    bundle = create_release_bundle(
        bundle_id="demo-release-v1",
        git_commit_sha=sha,
        config_payload=payloads["config.payload"],
        schema_payload=payloads["schema.payload"],
        author="demo",
        candidate_id="cand-btc-c07-042",
        model_artifact_payload=payloads["model.payload"],
        feature_schema_payload=payloads["feature_schema.payload"],
        risk_policy_payload=payloads["risk_policy.payload"],
        packaged_at=datetime.now(UTC) - timedelta(days=13),
    )
    (release / "bundle.json").write_text(bundle.model_dump_json(), encoding="utf-8")
    meta = {
        "release_id": "demo-release-v1",
        "strategy": "C07 Mean Reversion v4",
        "model": "M02-XGB-023",
        "risk_policy_id": "DEMO-risk-prod-v2",
        "host": "demo-host",
        "mode": "SHADOW",
        "runtime_git_sha": sha,
        "started_at": (datetime.now(UTC) - timedelta(days=13)).isoformat(),
    }
    (release / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    lineage = [
        {
            "release": "demo-release-v1",
            "git": "c2567f5960",
            "candidate": "cand-btc-c07-042",
            "deployed_at": "2026-09-19 03:10",
            "mode": "SHADOW",
            "note": "Current · tighter slippage guard",
        },
        {
            "release": "demo-release-v0.9",
            "git": "9d41b7e0a3",
            "candidate": "cand-btc-c07-036",
            "deployed_at": "2026-09-08 11:42",
            "mode": "SHADOW",
            "note": "Fee model corrected",
        },
        {
            "release": "demo-release-v0.8",
            "git": "a07c55d1f9",
            "candidate": "cand-btc-c07-031",
            "deployed_at": "2026-08-25 02:15",
            "mode": "SHADOW",
            "note": "Reconciler cursor fix",
        },
        {
            "release": "demo-release-v0.7",
            "git": "3be9186c22",
            "candidate": "cand-btc-c07-024",
            "deployed_at": "2026-08-12 03:10",
            "mode": "READ_ONLY",
            "note": "First shadow-capable build",
        },
    ]
    (release / "lineage.json").write_text(json.dumps(lineage), encoding="utf-8")


def seed_demo_venue_health(recorder: Any) -> None:
    """Fake request history (demo only): mostly fast successes plus a couple of slow errors."""
    calls = (
        ("get_account_snapshot", 140.0, 72),
        ("get_open_orders", 118.0, 60),
        ("get_trade_fills", 205.0, 18),
    )
    for method, latency, count in calls:
        for i in range(count):
            recorder.record(method, True, latency + (i * 7) % 60, None)
    recorder.record("get_trade_fills", False, 410.0, "TimeoutError")


def on_lifecycle(app: Any, start: Any, stop: Any) -> None:
    """Run start/stop with the app, chained after earlier hooks (Starlette 1.x dropped
    add_event_handler)."""
    previous = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(owner: Any):
        async with previous(owner) as state:
            start()
            try:
                yield state
            finally:
                stop()

    app.router.lifespan_context = lifespan


def start_sampler_on_startup(app: Any, interval_seconds: float = 10.0) -> None:
    """Observe while the local app runs; stops with the app."""
    holder: dict[str, Any] = {}

    def start() -> None:
        _thread, stop = start_observation_thread(app, interval_seconds)
        holder["stop"] = stop

    on_lifecycle(app, start, lambda: holder["stop"].set() if "stop" in holder else None)


class DemoNight:
    """The trader's night-permission switch over a local file; nothing is ever traded."""

    def __init__(self, root: Path) -> None:
        self._store = NightPermissionStore(root / "night_permission.json")

    def night_view(self):
        return night_view(self._store, datetime.now(UTC))

    def set_night(self, active: bool, *, actor: str) -> str | None:
        now = datetime.now(UTC)
        if active:
            self._store.activate(now, actor)
        else:
            self._store.end(now, "OFF", "OWNER_OFF")
        return None
