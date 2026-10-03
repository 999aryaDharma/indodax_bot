"""Hybrid LOCAL mode: REAL read-only Indodax account data, LOCAL sandbox controls.

Reads (balances, open orders, recent fills) come from your account through the read-only client,
which only knows `getInfo`, open-order and trade-history calls: it has no way to place or cancel an
order or to withdraw. Guarded commands (pause, resume, kill switch, allocation, adoption) run
against a sandbox kept in memory/temp files and DO NOT reach the exchange or the live trading
system. Every response carries `X-Indodax-Local-Sandbox` and the console shows a banner.
"""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from indodax_lab.api.app import create_app  # noqa: E402
from indodax_lab.api.contracts.production import (  # noqa: E402
    AgentsView,
    AgentView,
    ResourceEvidence,
)
from indodax_lab.api.dependencies import require_production_control  # noqa: E402
from indodax_lab.api.services.agents_approvals import make_approval_gate  # noqa: E402
from indodax_lab.api.services.audit_log import AuditLogStore  # noqa: E402
from indodax_lab.api.services.incidents import IncidentStore  # noqa: E402
from indodax_lab.control.approval_telegram import attach_incident_escalation  # noqa: E402
from indodax_lab.api.services.observation import (  # noqa: E402
    EquityHistoryStore,
    PublicTickerMarks,
)
from indodax_lab.api.services.venue_fills import (  # noqa: E402
    VenueFillsReader,
)
from indodax_lab.api.services.venue_health import (  # noqa: E402
    InstrumentedVenueClient,
    VenueHealthRecorder,
)
from indodax_lab.backtest.costs import OrderSide  # noqa: E402
from indodax_lab.control.approval import AgentKind, ManualApprovalStore, TradePlan  # noqa: E402
from indodax_lab.execution.indodax_readonly import VenueAccountSnapshot  # noqa: E402
from indodax_lab.execution.oms import OmsStateMachine  # noqa: E402
from indodax_lab.portfolio.adoption import AdoptionStore  # noqa: E402
from scripts.local_demo_production import (  # noqa: E402
    DemoModeStore,
    DemoRiskEngine,
    demo_principal_resolver,
)
from scripts.local_observation import (  # noqa: E402
    SANDBOX_POLICY,
    observation_root,
    start_sampler_on_startup,
)

SANDBOX_HEADER = ("X-Indodax-Local-Sandbox", "commands-do-not-reach-live-trading")
NAMESPACE = "production"


class LiveVenueAdapter:
    """Read-only account authority backed by the real client."""

    authority = "production.indodax.account"

    def __init__(self, client: Any) -> None:
        self._client = client

    def get_account_snapshot(self) -> VenueAccountSnapshot:
        return self._client.get_account_snapshot()

    def get_open_orders(self, pair: str) -> tuple[Any, ...]:
        return self._client.get_open_orders(pair)


LiveFillsReader = VenueFillsReader


class SimulatedSignal(BaseModel):
    """A pretend agent signal. Sandbox only: it creates a proposal, never an exchange order."""

    model_config = ConfigDict(extra="forbid")

    pair: str = Field(pattern=r"^[a-z0-9]+_[a-z0-9]+$")
    side: Literal["buy", "sell"]
    quantity: Decimal
    entry_price: Decimal
    stop_loss: Decimal
    take_profit: Decimal | None = None
    strategy_id: str = Field(min_length=1, max_length=64)
    agent_kind: AgentKind = "TA"
    rationale: list[str] = Field(default_factory=list, max_length=8)
    ttl_seconds: int = Field(default=900, ge=30, le=86400)


class SandboxAgents:
    """Agents the sandbox has seen signals from. Not the lifecycle registry: it does not enforce
    exclusive pair ownership, so several agents may share a pair while the console is exercised."""

    def __init__(self, store: ManualApprovalStore) -> None:
        self._store = store
        self._known: dict[str, tuple[str, str]] = {}

    def register(self, strategy_id: str, pair: str, kind: str) -> None:
        self._known[strategy_id] = (pair, kind)

    def __call__(self) -> AgentsView:
        pending: dict[str, int] = {}
        for proposal in self._store.get_pending():
            if proposal.plan is not None:
                pending[proposal.plan.strategy_id] = pending.get(proposal.plan.strategy_id, 0) + 1
        now = datetime.now(UTC)
        rows = tuple(
            AgentView(
                strategy_id=strategy_id,
                pair=pair,
                status="ACTIVE",
                kind=kind,
                pending_approvals=pending.get(strategy_id, 0),
            )
            for strategy_id, (pair, kind) in sorted(
                self._known.items(), key=lambda item: (item[1][0], item[0])
            )
        )
        return AgentsView(
            evidence=ResourceEvidence(
                status="AVAILABLE",
                source="production.agents",
                source_revision=f"sandbox-{len(rows)}",
                as_of=now,
                source_updated_at=now,
                freshness="FRESH",
            ),
            data=rows,
        )


def _sandbox_router(store: ManualApprovalStore, agents: SandboxAgents) -> APIRouter:
    router = APIRouter(prefix="/api/v1/production/sandbox", tags=["sandbox"])

    @router.post("/simulate-signal")
    def simulate_signal(
        body: SimulatedSignal,
        _policy: Annotated[object, Depends(require_production_control)],
    ) -> dict[str, str]:
        now = datetime.now(UTC)
        try:
            if body.quantity <= 0:
                raise ValueError("SIGNAL_QUANTITY_INVALID")
            order = OmsStateMachine.create(
                internal_order_id=f"sandbox-{uuid4().hex[:12]}",
                client_order_id=f"sandbox-c-{uuid4().hex[:12]}",
                pair=body.pair,
                side=OrderSide.BUY if body.side == "buy" else OrderSide.SELL,
                desired_qty=body.quantity,
                limit_price=body.entry_price,
                created_at=now,
            )
            plan = TradePlan(
                strategy_id=body.strategy_id,
                agent_kind=body.agent_kind,
                entry_price=body.entry_price,
                stop_loss=body.stop_loss,
                take_profit=body.take_profit,
                rationale=tuple(body.rationale),
                signal_at=now,
            )
            proposal = store.propose(order, at=now, ttl_seconds=body.ttl_seconds, plan=plan)
            agents.register(body.strategy_id, body.pair, body.agent_kind)
        except (ValueError, InvalidOperation) as exc:
            raise HTTPException(
                status_code=422, detail={"code": "SIGNAL_REJECTED", "message": str(exc)}
            ) from exc
        return {"proposal_id": proposal.proposal_id, "scope": "LOCAL_SANDBOX"}

    return router


def _attach_telegram(app, store: ManualApprovalStore, telegram):
    runner = telegram(store) if callable(telegram) and not hasattr(telegram, "start") else telegram
    if runner is None:
        return None
    runner.bridge.approval_gate = make_approval_gate(app)
    runner.bridge.sandbox = True  # sandbox proposals are never sent without the banner
    app.add_event_handler("startup", lambda: runner.start())
    app.add_event_handler("shutdown", lambda: runner.stop())
    return runner


def create_live_app(
    client: Any, state_root: Path | None = None, telegram: Any = None, observe: bool | None = None
):
    """`observe` (default: only when no explicit state root) starts the equity sampler."""
    observe = state_root is None if observe is None else observe
    root = Path(state_root or tempfile.mkdtemp(prefix="indodax_live_local_")).resolve()
    root.mkdir(parents=True, exist_ok=True)
    recorder = VenueHealthRecorder()
    client = InstrumentedVenueClient(client, recorder)
    approvals = ManualApprovalStore(persistence_path=root / "approvals.json")
    agents = SandboxAgents(approvals)
    incident_store = IncidentStore(
        (observation_root("live") if observe else root / "observations") / "incidents.sqlite3"
    )
    app = create_app(
        production_namespace=NAMESPACE,
        production_state_root=root,
        venue_account_source=LiveVenueAdapter(client),
        mode_store=DemoModeStore(),
        risk_engine=DemoRiskEngine(),
        fills_reader=LiveFillsReader(client),
        enable_commands=True,
        adoption_store=AdoptionStore(root / "adoption.sqlite3"),
        approval_store=approvals,
        agent_reader=agents,
        venue_health=recorder,
        principal_resolver=demo_principal_resolver,
        command_scope="LOCAL_SANDBOX",
        mark_source=PublicTickerMarks(),
        equity_store=EquityHistoryStore(
            (observation_root("live") if observe else root / "observations") / "equity.sqlite3"
        ),
        risk_policy_reader=lambda: SANDBOX_POLICY,
        incident_store=incident_store,
        audit_log=AuditLogStore(
            (observation_root("live") if observe else root / "observations") / "audit.sqlite3"
        ),
    )
    if observe:
        start_sampler_on_startup(app)
    app.include_router(_sandbox_router(approvals, agents))
    runner = _attach_telegram(app, approvals, telegram)
    # Real observed incidents only (the demo seeds fake ones and never escalates them).
    attach_incident_escalation(runner, incident_store, os.environ)

    @app.middleware("http")
    async def mark_sandbox(request: Request, call_next):
        response = await call_next(request)
        response.headers[SANDBOX_HEADER[0]] = SANDBOX_HEADER[1]
        return response

    return app
