"""OPT-IN local demo of the Production console with fake sources.

Every balance, order, fill and release below is invented so that Operations, Fills and the
adoption/allocation workflows can be exercised without an account. It is NOT account state:
it listens on loopback only, keeps its state in a temporary directory, never reads credentials
and marks every response with `X-Indodax-Demo: fake-sources`.
"""

from __future__ import annotations

import sys
import tempfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import Request

_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from indodax_lab.api.app import create_app  # noqa: E402
from indodax_lab.api.auth import ActorClass, Principal  # noqa: E402
from indodax_lab.api.capabilities import Capability  # noqa: E402
from indodax_lab.api.contracts.production import (  # noqa: E402  # noqa: E402
    AgentsView,
    AgentView,
    FillsView,
    ResourceEvidence,
)
from indodax_lab.api.services.agents_approvals import make_approval_gate  # noqa: E402
from indodax_lab.api.services.audit_log import AuditLogStore  # noqa: E402
from indodax_lab.api.services.incidents import IncidentStore  # noqa: E402
from indodax_lab.api.services.observation import EquityHistoryStore  # noqa: E402
from indodax_lab.api.services.observed_reconciliation import (  # noqa: E402
    ObservedReconciler,
    ReconRunStore,
)
from indodax_lab.api.services.venue_health import VenueHealthRecorder  # noqa: E402
from indodax_lab.backtest.costs import OrderSide  # noqa: E402
from indodax_lab.backtest.risk import RiskPolicy  # noqa: E402
from indodax_lab.control.approval import ManualApprovalStore, TradePlan  # noqa: E402
from indodax_lab.control.mode import ExecutionMode  # noqa: E402
from indodax_lab.execution.indodax_readonly import (  # noqa: E402
    VenueAccountSnapshot,
    VenueBalance,
    VenueOrder,
)
from indodax_lab.execution.oms import OmsStateMachine  # noqa: E402
from indodax_lab.execution.state_store import ExecutionSnapshot  # noqa: E402
from indodax_lab.portfolio.adoption import AdoptionStore  # noqa: E402
from scripts.local_observation import (  # noqa: E402
    DEMO_READINESS,
    DemoMarks,
    DemoNight,
    demo_ledger_view,
    seed_demo_audit,
    seed_demo_history,
    seed_demo_incidents,
    seed_demo_reconciliation,
    seed_demo_release,
    seed_demo_venue_health,
    on_lifecycle,
    start_sampler_on_startup,
)

DEMO_POLICY = RiskPolicy(
    policy_id="DEMO-risk-prod-v2",
    version="2",
    max_account_leverage=Decimal("0.40"),
    max_position_fraction=Decimal("0.25"),
)

DEMO_HEADER = ("X-Indodax-Demo", "fake-sources")
DEMO_NAMESPACE = "production"


def _evidence(source: str) -> ResourceEvidence:
    now = datetime.now(UTC)
    return ResourceEvidence(
        status="AVAILABLE",
        source=source,
        source_revision="demo-1",
        as_of=now,
        source_updated_at=now,
        freshness="FRESH",
    )


class DemoVenue:
    """Fake account: no network, no credentials."""

    authority = "production.indodax.account"

    def __init__(self) -> None:
        self.balances = {
            "idr": VenueBalance("idr", Decimal("94110000"), Decimal("0")),
            "btc": VenueBalance("btc", Decimal("0.00421"), Decimal("0")),
            "eth": VenueBalance("eth", Decimal("0.072"), Decimal("0")),
        }

    def get_account_snapshot(self) -> VenueAccountSnapshot:
        return VenueAccountSnapshot(server_time=datetime.now(UTC), balances=self.balances)

    def get_open_orders(self, pair: str) -> tuple[Any, ...]:
        """Working demo orders (eth only, so the BTC adoption flow stays unblocked)."""
        if pair != "eth_idr":
            return ()
        now = datetime.now(UTC)

        def order(order_id, client_id, price, original, executed):
            return VenueOrder(
                order_id=order_id,
                client_order_id=client_id,
                pair="eth_idr",
                side=OrderSide.BUY,
                order_type="limit",
                status="OPEN",
                price=Decimal(price),
                original_qty=Decimal(original),
                executed_qty=Decimal(executed),
                remaining_qty=Decimal(original) - Decimal(executed),
                submitted_at=now,
            )

        return (
            order("v-29314", "cl_7f3a91c2", "51000000", "0.0078", "0"),
            order("v-29313", "cl_5be0d417", "51200000", "0.159", "0.062"),
        )


class DemoModeStore:
    def __init__(self) -> None:
        self.mode = ExecutionMode.SHADOW

    def get_effective_mode(self) -> ExecutionMode:
        return self.mode

    def get_requested_mode(self) -> ExecutionMode:
        return self.mode

    def verify_journal_integrity(self) -> bool:
        return True

    def get_journal(self) -> tuple[dict[str, Any], ...]:
        return (
            {
                "sequence": 1,
                "entry_hash": "demo-mode-r1",
                "timestamp_utc": datetime.now(UTC).isoformat(),
            },
        )

    def transition_to(self, new_mode: ExecutionMode) -> None:
        self.mode = new_mode


class DemoRiskEngine:
    def __init__(self) -> None:
        self.kill_switch_active = False

    @property
    def is_kill_switch_active(self) -> bool:
        return self.kill_switch_active

    def is_halted(self) -> bool:
        return self.kill_switch_active

    def verify_risk_state_integrity(self) -> bool:
        return True

    def trigger_kill_switch(self) -> None:
        self.kill_switch_active = True

    def reset_kill_switch(self, **_evidence: Any) -> None:
        self.kill_switch_active = False


class DemoExecutionStore:
    namespace = DEMO_NAMESPACE

    def __init__(self, root: Path) -> None:
        self.db_path = root / "production.sqlite3"

    def restore(self, **_kwargs: Any) -> ExecutionSnapshot:
        return ExecutionSnapshot(
            namespace=self.namespace,
            revision=1,
            feed_cursor=None,
            last_transaction_id=None,
            halted=False,
            cash=Decimal("94110000"),
            positions={
                "btc_idr": {"base_qty": Decimal("0.00421"), "cost_basis": Decimal("4300000")},
                "eth_idr": {"base_qty": Decimal("0.072"), "cost_basis": Decimal("3600000")},
            },
            orders=_demo_orders(),
            reservations={},
        )


def _demo_orders() -> dict[str, dict[str, Any]]:
    """Fake OMS rows shaped like a real day: working, filled and cancelled orders."""
    now = datetime.now(UTC)

    def row(venue, pair, side, qty, filled, state, price, avg, age_min, client):
        created = (now - timedelta(minutes=age_min)).isoformat()
        return {
            "venue_order_id": venue,
            "client_order_id": client,
            "pair": pair,
            "side": side,
            "desired_qty": Decimal(qty),
            "filled_qty": Decimal(filled),
            "state": state,
            "limit_price": Decimal(price),
            "average_fill_price": Decimal(avg) if avg else None,
            "created_at": created,
            "updated_at": created,
        }

    return {
        "demo-ord-1": row(
            "demo-venue-1",
            "btc_idr",
            "buy",
            "0.02",
            "0.02",
            "FILLED",
            "1000000000",
            "1000000000",
            840,
            "cl_demo_0001",
        ),
        "ord_29314": row(
            "v-29314",
            "eth_idr",
            "buy",
            "0.00780",
            "0",
            "ACKNOWLEDGED",
            "51000000",
            None,
            2,
            "cl_7f3a91c2",
        ),
        "ord_29313": row(
            "v-29313",
            "eth_idr",
            "buy",
            "0.15900",
            "0.06200",
            "PARTIALLY_FILLED",
            "51200000",
            "51199000",
            11,
            "cl_5be0d417",
        ),
        "ord_29310": row(
            "v-29310",
            "btc_idr",
            "buy",
            "0.00421",
            "0.00421",
            "FILLED",
            "1024000000",
            "1024000000",
            194,
            "cl_a91c07de",
        ),
        "ord_29302": row(
            "v-29302",
            "btc_idr",
            "sell",
            "0.00210",
            "0",
            "CANCELLED",
            "1041000000",
            None,
            302,
            "cl_c07d9912",
        ),
    }


def _fills() -> FillsView:
    return FillsView(
        evidence=_evidence("production.fill_history"),
        data=(
            {
                "fill_id": "demo-fill-1",
                "order_id": "demo-ord-1",
                "pair": "btc_idr",
                "side": "buy",
                "price": "1000000000",
                "qty": "0.02",
                "fee": "1000",
                "fee_currency": "idr",
                "filled_at": datetime.now(UTC).isoformat(),
            },
        ),
    )


def demo_principal_resolver(_request: Request) -> Principal:
    return Principal(
        subject="local-demo-operator",
        actor_class=ActorClass.OPERATOR,
        capabilities=frozenset({Capability.PRODUCTION_READ, Capability.PRODUCTION_CONTROL}),
    )


DEMO_AGENTS = (
    ("demo-ta-trend", "btc_idr", "TA"),
    ("demo-ml-breakout", "btc_idr", "TA+ML"),
    ("demo-dl-swing", "btc_idr", "TA+DL"),
    ("demo-hybrid-reversion", "eth_idr", "TA+ML+DL"),
)


def _demo_approvals() -> ManualApprovalStore:
    store = ManualApprovalStore()
    now = datetime.now(UTC)

    def order(ident: str, pair: str, side: OrderSide, price: str, qty: str):
        return OmsStateMachine.create(
            internal_order_id=ident,
            client_order_id=f"c-{ident}",
            pair=pair,
            side=side,
            desired_qty=Decimal(qty),
            limit_price=Decimal(price),
            created_at=now,
        )

    store.propose(
        order("demo-ap-1", "btc_idr", OrderSide.BUY, "1000000000", "0.01"),
        at=now,
        ttl_seconds=1800,
        plan=TradePlan(
            strategy_id="demo-ml-breakout",
            agent_kind="TA+ML",
            entry_price=Decimal("1000000000"),
            stop_loss=Decimal("980000000"),
            take_profit=Decimal("1040000000"),
            rationale=("Breakout above 4h range", "ML p(up)=0.64 (demo)"),
            signal_at=now - timedelta(minutes=2),
        ),
    )
    store.propose(
        order("demo-ap-2", "eth_idr", OrderSide.SELL, "50000000", "0.5"),
        at=now,
        ttl_seconds=1800,
        plan=TradePlan(
            strategy_id="demo-hybrid-reversion",
            agent_kind="TA+ML+DL",
            entry_price=Decimal("50000000"),
            stop_loss=Decimal("51500000"),
            take_profit=Decimal("47000000"),
            rationale=("RSI 78 on 1h", "DL regime: mean-reverting (demo)"),
            signal_at=now - timedelta(minutes=1),
        ),
    )
    store.propose(
        order("demo-ap-3", "btc_idr", OrderSide.BUY, "995000000", "0.005"),
        at=now,
        ttl_seconds=1800,
    )
    return store


def _demo_agents(store: ManualApprovalStore):
    def reader() -> AgentsView:
        pending: dict[str, int] = {}
        for proposal in store.get_pending():
            if proposal.plan is not None:
                pending[proposal.plan.strategy_id] = pending.get(proposal.plan.strategy_id, 0) + 1
        return AgentsView(
            evidence=_evidence("production.agents"),
            data=tuple(
                AgentView(
                    strategy_id=strategy_id,
                    pair=pair,
                    status="ACTIVE",
                    kind=kind,
                    pending_approvals=pending.get(strategy_id, 0),
                )
                for strategy_id, pair, kind in DEMO_AGENTS
            ),
        )

    return reader


def create_demo_app(
    state_root: Path | None = None, telegram: Any = None, observe: bool | None = None
):
    observe = state_root is None if observe is None else observe
    root = Path(state_root or tempfile.mkdtemp(prefix="indodax_demo_")).resolve()
    root.mkdir(parents=True, exist_ok=True)
    approvals = _demo_approvals()
    equity_store = EquityHistoryStore(root / "observations" / "equity.sqlite3")
    seed_demo_history(equity_store, Decimal("102232000"), Decimal("94110000"))
    venue = DemoVenue()
    reconciler = ObservedReconciler(
        venue=venue,
        execution_store=DemoExecutionStore(root),
        store=ReconRunStore(root / "observations" / "reconciliation.sqlite3"),
        cadence=timedelta(seconds=10),
    )
    seed_demo_reconciliation(reconciler)
    audit_log = AuditLogStore(root / "observations" / "audit.sqlite3")
    seed_demo_audit(audit_log)
    venue_health = VenueHealthRecorder()
    seed_demo_venue_health(venue_health)
    seed_demo_release(root)
    incident_store = IncidentStore(root / "observations" / "incidents.sqlite3")
    seed_demo_incidents(incident_store)
    app = create_app(
        production_namespace=DEMO_NAMESPACE,
        production_state_root=root,
        venue_account_source=venue,
        mode_store=DemoModeStore(),
        execution_store=DemoExecutionStore(root),
        risk_engine=DemoRiskEngine(),
        fills_reader=_fills,
        enable_commands=True,
        adoption_store=AdoptionStore(root / "adoption.sqlite3"),
        approval_store=approvals,
        agent_reader=_demo_agents(approvals),
        ledger_reader=demo_ledger_view,
        principal_resolver=demo_principal_resolver,
        mark_source=DemoMarks(),
        equity_store=equity_store,
        reconciler=reconciler,
        incident_store=incident_store,
        audit_log=audit_log,
        venue_health=venue_health,
        release_root=root,
        readiness_reader=lambda: DEMO_READINESS,
        risk_policy_reader=lambda: DEMO_POLICY,
    )
    app.state.night_permission = DemoNight(root)
    if observe:
        start_sampler_on_startup(app)
    is_factory = callable(telegram) and not hasattr(telegram, "start")
    runner = telegram(approvals) if is_factory else telegram
    if runner is not None:
        runner.bridge.approval_gate = make_approval_gate(app)
        runner.bridge.sandbox = True
        on_lifecycle(app, runner.start, runner.stop)

    @app.middleware("http")
    async def mark_demo(request: Request, call_next):
        response = await call_next(request)
        response.headers[DEMO_HEADER[0]] = DEMO_HEADER[1]
        return response

    return app
