"""Real Production API responses are the single source of the frontend contract fixtures.

`frontend/src/api/__fixtures__/production/*.json` is generated from this builder. This test fails
when a backend response shape drifts from the committed fixtures, so the vitest suite that feeds
the same files through the real client guards cannot silently go stale.

Regenerate after an intentional contract change:
    UPDATE_FRONTEND_CONTRACT_FIXTURES=1 pytest \
        tests/integration/lab/api/test_frontend_contract_fixtures.py
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from adoption_support import (
    DECIDE,
    OPERATOR,
    PROPOSE,
    FakeVenue,
    decide_body,
    open_order,
    propose_body,
)
from fastapi.testclient import TestClient

from indodax_lab.api.app import create_app
from indodax_lab.api.contracts.production import (
    AuditView,
    FillsView,
    ReconciliationView,
    ReleaseView,
    ResourceEvidence,
)
from indodax_lab.api.services.audit_log import AuditLogStore
from indodax_lab.api.services.incidents import IncidentStore
from indodax_lab.api.services.observation import EquityHistoryStore, EquityPoint, MarkSnapshot
from indodax_lab.api.services.venue_health import VenueHealthRecorder
from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.risk import RiskPolicy
from indodax_lab.control.approval import ManualApprovalStore, TradePlan
from indodax_lab.control.mode import ExecutionMode
from indodax_lab.execution.indodax_readonly import VenueBalance
from indodax_lab.execution.oms import OmsStateMachine
from indodax_lab.portfolio.adoption import AdoptionStore
from indodax_lab.portfolio.lifecycle import StrategyLifecycleManager
from scripts.local_observation import (
    DEMO_READINESS,
    DemoNight,
    demo_ledger_view,
    seed_demo_audit,
    seed_demo_incidents,
    seed_demo_release,
)

FIXTURE_DIR = (
    Path(__file__).resolve().parents[4] / "frontend" / "src" / "api" / "__fixtures__" / "production"
)
BASE = "/api/v1/production"


def _evidence(source: str) -> ResourceEvidence:
    now = datetime.now(UTC)
    return ResourceEvidence(
        status="AVAILABLE",
        source=source,
        source_revision="contract-1",
        as_of=now,
        source_updated_at=now,
        freshness="FRESH",
    )


class _ModeStore:
    def get_effective_mode(self):
        return ExecutionMode.MANUAL_APPROVAL

    def get_requested_mode(self):
        return ExecutionMode.MANUAL_APPROVAL

    def verify_journal_integrity(self):
        return True

    def get_journal(self):
        return (
            {"sequence": 2, "entry_hash": "mode-r2", "timestamp_utc": "2026-09-24T04:00:00+00:00"},
        )


class _RiskEngine:
    is_kill_switch_active = False

    def verify_risk_state_integrity(self):
        return True


class _ExecutionStore:
    namespace = "production_main"

    def __init__(self, root: Path) -> None:
        self.db_path = root / "production.sqlite3"

    def restore(self, **_kwargs: Any):
        return SimpleNamespace(
            namespace=self.namespace,
            revision=9,
            positions={"btc_idr": {"base_qty": Decimal("0.02"), "cost_basis": Decimal("20000000")}},
            orders={
                "ord-00001": {
                    "client_order_id": "cl-00001",
                    "venue_order_id": "venue-1",
                    "pair": "btc_idr",
                    "side": "buy",
                    "desired_qty": Decimal("0.01"),
                    "filled_qty": Decimal("0.01"),
                    "state": "FILLED",
                    "limit_price": Decimal("1020000000"),
                    "average_fill_price": Decimal("1019500000"),
                    "created_at": "2026-09-30T03:50:00+00:00",
                    "updated_at": "2026-09-30T04:00:00+00:00",
                },
                "ord-00002": {
                    "venue_order_id": None,
                    "pair": "eth_idr",
                    "side": "sell",
                    "desired_qty": Decimal("1"),
                    "filled_qty": Decimal("0"),
                    "state": "OPEN",
                    "limit_price": Decimal("51200000"),
                    "average_fill_price": None,
                    "created_at": "2026-09-30T04:10:00+00:00",
                    "updated_at": "2026-09-30T04:10:00+00:00",
                },
            },
        )


def _shape(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _shape(item) for key, item in sorted(value.items())}
    if isinstance(value, list):
        shapes = {json.dumps(_shape(item), sort_keys=True) for item in value}
        return [json.loads(item) for item in sorted(shapes)]
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    return "string"


class _FixedMarks:
    source = "contract.marks"

    def get_marks(self) -> MarkSnapshot:
        return MarkSnapshot(
            {"btc_idr": Decimal("1000000000"), "eth_idr": Decimal("50000000")},
            datetime.now(UTC),
            self.source,
        )


def build_contract_app(root: Path) -> tuple[Any, FakeVenue]:
    """Fully wired fake-source app; also used for local UI previews (no keys, no network)."""
    # The live trader's book: an exit plan for the held pair (positions carry stop/target).
    (root / "exits.json").write_text(
        json.dumps({"exits": {"positions": [
            {"pair": "btc_idr", "stop_loss": "950000000", "take_profit": "1100000000"}
        ]}, "executed": {}, "blocked": {}}),
        encoding="utf-8",
    )
    adoption_store = AdoptionStore(root / "adoption.db")
    venue = FakeVenue(
        balances={
            "idr": VenueBalance("idr", Decimal("1000000"), Decimal("0")),
            "btc": VenueBalance("btc", Decimal("0.05"), Decimal("0")),
            "eth": VenueBalance("eth", Decimal("1"), Decimal("0")),
        }
    )

    def fills() -> FillsView:
        return FillsView(
            evidence=_evidence("production.fill_history"),
            data=(
                {
                    "fill_id": "fill-1",
                    "order_id": "ord-00001",
                    "pair": "btc_idr",
                    "side": "buy",
                    "price": "1000000000",
                    "qty": "0.01",
                    "fee": "1000",
                    "fee_currency": "idr",
                    "filled_at": "2026-09-30T04:00:00+00:00",
                },
            ),
        )

    lifecycle = StrategyLifecycleManager()
    lifecycle.register_strategy("s-breakout", "btc_idr")
    lifecycle.register_strategy("s-meanrev", "eth_idr")
    approvals = ManualApprovalStore()
    now = datetime.now(UTC)

    def _order(ident: str, pair: str, side: OrderSide, price: str):
        return OmsStateMachine.create(
            internal_order_id=ident,
            client_order_id=f"c-{ident}",
            pair=pair,
            side=side,
            desired_qty=Decimal("0.01"),
            limit_price=Decimal(price),
            created_at=now,
        )

    approvals.propose(
        _order("ap-1", "btc_idr", OrderSide.BUY, "1000000000"),
        at=now,
        ttl_seconds=900,
        plan=TradePlan(
            strategy_id="s-breakout",
            agent_kind="TA+ML",
            entry_price=Decimal("1000000000"),
            stop_loss=Decimal("980000000"),
            take_profit=Decimal("1040000000"),
            rationale=("Breakout above 4h range", "ML p(up)=0.64"),
            signal_at=now,
        ),
    )
    approvals.propose(
        _order("ap-2", "eth_idr", OrderSide.SELL, "50000000"), at=now, ttl_seconds=900
    )
    approvals.propose(
        _order("ap-3", "btc_idr", OrderSide.BUY, "990000000"),
        at=now - timedelta(hours=1),
        ttl_seconds=60,
    )

    equity_store = EquityHistoryStore(root / "observations" / "equity.sqlite3", min_interval=timedelta(0))
    for hours_ago, equity in ((30, "101000000"), (26, "102000000"), (5, "103500000"), (0, "102430000")):
        equity_store.record(
            EquityPoint(
                now - timedelta(hours=hours_ago), Decimal(equity), Decimal("1000000"), Decimal("101430000")
            )
        )

    incident_store = IncidentStore(root / "observations" / "incidents.sqlite3")
    seed_demo_incidents(incident_store)
    audit_log = AuditLogStore(root / "observations" / "audit.sqlite3")
    seed_demo_audit(audit_log)
    seed_demo_release(root)
    health = VenueHealthRecorder()
    health.record("get_account_snapshot", True, 120.0, None)
    health.record("get_account_snapshot", True, 95.0, None)
    health.record("get_trade_fills", False, 400.0, "TimeoutError")
    app = create_app(
        production_namespace="production_main",
        production_state_root=root,
        venue_account_source=venue,
        venue_health=health,
        mark_source=_FixedMarks(),
        equity_store=equity_store,
        incident_store=incident_store,
        audit_log=audit_log,
        release_root=root,
        readiness_reader=lambda: DEMO_READINESS,
        risk_policy_reader=lambda: RiskPolicy(policy_id="risk-prod-v2", version="2"),
        lifecycle_manager=lifecycle,
        approval_store=approvals,
        mode_store=_ModeStore(),
        execution_store=_ExecutionStore(root),
        risk_engine=_RiskEngine(),
        reconciliation_reader=lambda: ReconciliationView(
            evidence=_evidence("production.reconciliation"), healthy=True, mismatch_count=0
        ),
        release_reader=lambda: ReleaseView(
            evidence=_evidence("production.release_registry"),
            status="AVAILABLE",
            verified=True,
            release_id="rel-prod-v1",
        ),
        fills_reader=fills,
        ledger_reader=demo_ledger_view,
        audit_reader=lambda: AuditView(
            evidence=_evidence("production.audit"),
            last_event={"event_id": "audit-1", "kind": "MODE_TRANSITION"},
        ),
        enable_commands=True,
        adoption_store=adoption_store,
        estimated_fee_rate=Decimal("0.003"),
        policy_pool_idr=Decimal("500000"),
    )
    app.state.principal_resolver = lambda request: OPERATOR
    app.state.night_permission = DemoNight(root)
    return app, venue


def build_contract_responses(root: Path) -> dict[str, Any]:
    app, venue = build_contract_app(root)
    client = TestClient(app)

    out: dict[str, Any] = {}

    def get(name: str, path: str) -> None:
        response = client.get(f"{BASE}{path}")
        assert response.status_code == 200, (name, response.text)
        out[name] = response.json()

    for name, path in (
        ("overview", "/overview"),
        ("snapshot", "/snapshot"),
        ("portfolio", "/portfolio"),
        ("positions", "/positions"),
        ("orders-page", "/orders/page?offset=0&limit=50"),
        ("fills-page", "/fills/page?offset=0&limit=50"),
        ("reconciliation", "/reconciliation"),
        ("risk", "/risk"),
        ("release", "/release"),
        ("audit", "/audit"),
        ("command-state", "/command-state"),
        ("session", "/session"),
        ("adoption-empty", "/adoption"),
        ("agents", "/agents"),
        ("approvals", "/approvals"),
        ("venue-health", "/venue-health"),
        ("ledger", "/ledger"),
        ("valuation", "/valuation"),
        ("equity-history", "/equity-history?range=24h"),
        ("risk-limits", "/risk-limits"),
        ("incidents", "/incidents?days=30"),
        ("readiness", "/readiness"),
        ("audit-log", "/audit/log?limit=50&hours=24"),
        ("release-detail", "/release/detail"),
    ):
        get(name, path)

    first = out["approvals"]["data"]["pending"][0]
    decide_approval = {
        "request_id": "req-approve",
        "reason": "contract",
        "expected_revision": 1,
        "proposal_id": first["proposal_id"],
        "decision": "APPROVE",
        "proposal_hash": first["proposal_hash"],
    }
    out["approval-decide-receipt"] = client.post(
        f"{BASE}/commands/approvals/decide", json=decide_approval
    ).json()
    get("approvals-after", "/approvals")

    proposed = client.post(PROPOSE, json=propose_body()).json()
    out["adoption-propose-receipt"] = proposed
    get("adoption-pending", "/adoption")
    out["adoption-decide-receipt"] = client.post(DECIDE, json=decide_body(proposed["data"])).json()
    get("adoption-owned", "/adoption")

    venue.open_orders["btc_idr"] = (open_order(),)
    out["adoption-propose-blocked-receipt"] = client.post(
        PROPOSE, json=propose_body(request_id="req-blocked", revision=1)
    ).json()
    out["pause-entry-receipt"] = client.post(
        f"{BASE}/commands/pause-entry",
        json={"request_id": "req-pause", "reason": "contract", "expected_revision": 1},
    ).json()
    return out


def test_frontend_contract_fixtures_match_real_backend_shapes(tmp_path: Path) -> None:
    responses = build_contract_responses(tmp_path)

    if os.environ.get("UPDATE_FRONTEND_CONTRACT_FIXTURES") == "1":
        FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
        for name, body in responses.items():
            (FIXTURE_DIR / f"{name}.json").write_text(
                json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )

    committed = {path.stem for path in FIXTURE_DIR.glob("*.json")}
    assert committed == set(responses), (
        "fixture set drifted; regenerate with UPDATE_FRONTEND_CONTRACT_FIXTURES=1"
    )
    for name, body in responses.items():
        stored = json.loads((FIXTURE_DIR / f"{name}.json").read_text(encoding="utf-8"))
        assert _shape(stored) == _shape(body), (
            f"{name} response shape drifted from the committed frontend fixture; "
            "regenerate with UPDATE_FRONTEND_CONTRACT_FIXTURES=1 and re-run the frontend tests"
        )


def test_fixture_builder_exercises_every_source_as_available(tmp_path: Path) -> None:
    responses = build_contract_responses(tmp_path)

    [position] = responses["positions"]["data"]["data"]
    assert (position["stop_loss"], position["take_profit"]) == ("950000000", "1100000000")
    [approved] = [i for i in responses["approvals-after"]["data"]["recent"]
                  if i["status"] == "APPROVED"]
    assert approved["execution_state"] == "AWAITING_EXECUTION"  # the book has no outcome yet

    for name in ("portfolio", "reconciliation", "release", "audit", "fills-page"):
        assert responses[name]["data"]["evidence"]["status"] == "AVAILABLE", name
    assert responses["adoption-pending"]["data"]["pending_proposals"]
    assert responses["adoption-owned"]["data"]["owned_assets"]
    assert responses["adoption-propose-blocked-receipt"]["status"] == "BLOCKED"
