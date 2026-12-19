"""Production live trader (CR-20261022): release agents -> proposals -> owner approval -> Indodax.

One process is the single writer of the Production stores. On each closed bar every release agent
evaluates its candidate with the same ``CandidateRuntime`` research and shadow use. Entries become
sized, plan-bearing proposals that only the owner can approve (Telegram or console); nothing
reaches the venue without that approval. Exits are armed from the bot's real fills and run without
approval as marketable sells, so a stop still works while the owner is away. ``sync()`` is the
only place that reads venue truth: fills -> ledger/OMS, reconciliation, unknown/closed orders,
entry expiry, exit driving and execution of approved proposals.
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from indodax_lab.api.contracts.production import (
    AgentsView,
    AgentView,
    LedgerView,
    ReconciliationView,
    ResourceEvidence,
)
from indodax_lab.api.services.ledger_view import SOURCE as LEDGER_SOURCE
from indodax_lab.api.services.ledger_view import build_ledger_view
from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.ledger import Position
from indodax_lab.backtest.risk import PortfolioRiskManager, RiskPolicy
from indodax_lab.control.approval import (
    ManualApprovalStore,
    ProposalStatus,
    generate_approval_token,
)
from indodax_lab.control.approval_telegram import approval_costs
from indodax_lab.control.authority import AuthorityGate, ExecutionSnapshot
from indodax_lab.control.mode import ExecutionMode, validate_mode_transition
from indodax_lab.control.night_permission import (
    GATE_REASON_TEXT,
    NIGHT_REASON_TEXT,
    NightPermission,
    NightPermissionStore,
    NightView,
    night_view,
)
from indodax_lab.control.pipeline import TradingPipeline
from indodax_lab.control.proposal_emitter import ProposalEmitter
from indodax_lab.execution.entry_ttl import ENTRY_LIMIT_TTL_SECONDS, check_entry_price_drift
from indodax_lab.execution.fill_ingestion import VenueFillIngester
from indodax_lab.execution.ledger_store import ProductionLedgerStore
from indodax_lab.execution.oms import OmsOrder, OmsOrderState, OmsStateMachine
from indodax_lab.execution.oms_store import OmsStore
from indodax_lab.execution.order_router import OrderRouter
from indodax_lab.execution.read_only_reconciler import PrivateReadOnlyReconciliationService
from indodax_lab.execution.reconciliation import (
    ReconciliationIssue,
    ReconciliationReport,
    ReconciliationStatus,
)
from indodax_lab.execution.reconciliation_coordinator import DurableReconciliationCoordinator
from indodax_lab.execution.reconciliation_store import ReconciliationCursorStore
from indodax_lab.portfolio.constructor import PortfolioConstructor
from indodax_lab.risk.liquidity_gate import evaluate_liquidity
from indodax_lab.runtime.candidate import FeatureState, RuntimeState, feature_state_digest
from indodax_lab.runtime.exits import (
    ExitState,
    advance_exit_state,
    exit_decisions,
    open_position,
)
from indodax_lab.runtime.kernel import entry_atr
from indodax_lab.runtime.multi_pair import DEFAULT_WINDOW_BARS, build_multi_pair_frame
from indodax_lab.runtimes.production.baseline import (
    BaselineError,
    BaselineStore,
    BotScopedClient,
    compute_baseline,
)
from indodax_lab.runtimes.production.release_agents import CrossPairAgent, ReleaseAgent

logger = logging.getLogger("production_live")

#: Risk Policy v1.2 in SIM-02 terms (same numbers as research_risk; see PRODUCTION-RISK-POLICY-V1).
LIVE_RISK_POLICY = RiskPolicy(
    policy_id="production-risk-policy",
    version="1.2.0",
    max_position_fraction=Decimal("0.25"),
    max_open_positions=2,
    min_order_notional=Decimal("10000"),
    max_daily_loss_fraction=Decimal("0.03"),
    max_weekly_loss_fraction=Decimal("0.10"),
    max_drawdown_halt_fraction=Decimal("0.20"),
)
POOL_CASH = Decimal("500000")
MAX_RISK_PER_TRADE = Decimal("4000")
#: Reservation estimate only; booked fees always come from the venue's fills.
ESTIMATED_FEE_RATE = Decimal("0.003")
FEE_PRECISION = 0
QTY_PRECISION = 8
EXIT_REPRICE_SECONDS = 60
MAX_RECONCILIATION_AGE_SECONDS = 120
#: A stop is checked against the live best bid each sync; an older book decides nothing.
LIVE_STOP_MAX_BOOK_AGE_SECONDS = 30
#: Consecutive failed reconciliation reads before the console (and so an incident) shows it;
#: entries are blocked from the first failure.
RECONCILIATION_FAILURES_BEFORE_INCIDENT = 3
SCOPE_ID = "production-live"
OPEN_STATES = (OmsOrderState.ACKNOWLEDGED, OmsOrderState.PARTIALLY_FILLED)
#: Kill-switch reasons the system trips by itself: they stop entries but never the exits of
#: positions already held (owner decision 2026-12-07). An owner kill (or HALTED, or an unreadable
#: reason) stops entries, take-profit and strategy exits, but the protective stop still fires
#: (owner decision 2026-12-11).
AUTOMATIC_HALT_REASONS = frozenset({
    "ORDER_SUBMIT_UNKNOWN",
    "UNRESOLVED_UNKNOWN_ORDERS_IN_OMS",
    "DAILY_LOSS_LIMIT_EXCEEDED",
    "AUTONOMOUS_NOTIONAL_LIMIT_BREACH",
    "UNAUTHORIZED_AUTONOMOUS_PAIR",
})
#: Pending-exit reasons that are a breached stop (incl. trailing/breakeven): allowed while halted.
STOP_EXIT_REASONS = frozenset({"STOP_LOSS", "STOP_LOSS_LIVE"})


class ExitBook(BaseModel):
    """Durable exit authority: what the bot holds, who entered it and what still has to be sold."""

    model_config = ConfigDict(extra="forbid")

    exits: ExitState = Field(default_factory=ExitState)
    owners: dict[str, str] = Field(default_factory=dict)  # pair -> agent id holding it
    pending: dict[str, str] = Field(default_factory=dict)  # pair -> reason of a requested exit
    held_back: dict[str, str] = Field(default_factory=dict)  # pair -> exit waiting behind a stop
    armed: list[str] = Field(default_factory=list)  # BUY order ids turned into exit state
    planned_atr: dict[str, Decimal] = Field(default_factory=dict)  # proposal order id -> ATR
    planned_agent: dict[str, str] = Field(default_factory=dict)  # proposal order id -> agent
    executed: dict[str, str] = Field(default_factory=dict)  # proposal id -> outcome
    blocked: dict[str, str] = Field(default_factory=dict)  # proposal id -> last refusal
    dust: dict[str, str] = Field(default_factory=dict)  # pair -> ledger qty below venue minimum
    noted: list[str] = Field(default_factory=list)  # proposals whose blocked/expired note went

    @classmethod
    def load(cls, path: Path) -> ExitBook:
        if not path.exists():
            return cls()
        import json

        raw = json.loads(path.read_text(encoding="utf-8"))
        for item in raw.get("exits", {}).get("positions", []):
            moment = item.get("last_bar_close_time")  # typed `object`: pydantic will not parse it
            item["last_bar_close_time"] = datetime.fromisoformat(moment) if moment else None
        return cls.model_validate(raw)

    def save(self, path: Path) -> None:
        temp = path.with_suffix(".tmp")
        with temp.open("w", encoding="utf-8") as handle:
            handle.write(self.model_dump_json(indent=2))
            handle.flush()
            os.fsync(handle.fileno())
        temp.replace(path)


@dataclass
class AgentStatus:
    status: str = "WARMING"
    reason: str | None = None
    last_bar_at: datetime | None = None
    last_signal_at: datetime | None = None
    last_skip: str | None = None  # survives later bars: a skipped BUY stays visible


def _round_down(value: Decimal, places: int = QTY_PRECISION) -> Decimal:
    return value.quantize(Decimal(10) ** -places, rounding=ROUND_DOWN)


def _rp(value: Decimal | None) -> str:
    """Rupiah the Indonesian way: Rp 1.234.567 (whole rupiah)."""
    if value is None:
        return "-"
    rounded = value.quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return f"Rp {'-' if rounded < 0 else ''}{abs(int(rounded)):,}".replace(",", ".")


def _qty(value: Decimal) -> str:
    return f"{value.normalize():f}".replace(".", ",")


def _pair_label(pair: str) -> str:
    return pair.replace("_", "/").upper()


def _fill_bar(held: Any, bar: Any) -> bool:
    """The bar the entry filled inside: it opened before the fill and closes after it."""
    fill = held.last_bar_close_time  # the fill time until the first later bar is seen
    return fill is not None and bar.open_time < fill < bar.close_time


#: Named reasons an approved proposal did not reach the venue, with the owner's plain words.
BLOCK_REASON_TEXT = {
    **GATE_REASON_TEXT,
    "NIGHT_PERMISSION_OFF": "izin malam sudah mati sebelum order terkirim",
    "ASK_DRIFT": "harga ask naik lebih dari 0,3% di atas harga proposal",
    "ASK_BELOW_STOP": "harga ask sudah di/bawah stop loss",
    "ASK_UNAVAILABLE": "harga ask tidak tersedia",
    "LIQUIDITY": "likuiditas order book tidak cukup",
    "APPROVAL_TOKEN_INVALID": "token persetujuan tidak valid",
    "RISK_GATE": "gerbang risiko/izin menolak order",
    "MARK_UNAVAILABLE": "harga pasar posisi terbuka tidak tersedia (ticker gagal)",
}


def block_reason(exc: Exception) -> str:
    """Map an execution refusal to a named reason (the raw text goes to the log only)."""
    text = str(exc)
    for marker, reason in (
        ("ENTRY_PRICE_DRIFT", "ASK_DRIFT"),
        ("ENTRY_ASK_AT_OR_BELOW_STOP", "ASK_BELOW_STOP"),
        ("ENTRY_PRICE_REFERENCE_UNAVAILABLE", "ASK_UNAVAILABLE"),
        ("LIQUIDITY", "LIQUIDITY"),
        ("KILL_SWITCH", "KILL_SWITCH"),
        ("UNKNOWN_ORDER", "UNKNOWN_ORDER_PENDING"),
        ("RECONCILIATION", "RECONCILIATION"),
        ("APPROVAL_TOKEN", "APPROVAL_TOKEN_INVALID"),
        ("MARK_UNAVAILABLE", "MARK_UNAVAILABLE"),
    ):
        if marker in text:
            return reason
    if isinstance(exc, PermissionError):
        return "RISK_GATE"
    return f"EXECUTION_ERROR:{type(exc).__name__}"


class LiveTrader:
    def __init__(
        self,
        *,
        root: Path,
        release_id: str,
        agents: Sequence[ReleaseAgent],
        venue: Any,
        reader: Any,
        gateway: Any,
        depth: Callable[[str], Any],
        mode_store: Any,
        risk_engine: Any,
        approvals: ManualApprovalStore,
        entries_paused: Callable[[], bool],
        interval: timedelta = timedelta(hours=1),
        notify: Callable[[str], None] = lambda _text: None,
        on_proposal: Callable[[str], None] = lambda _text: None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        proposal_ttl_seconds: int = 600,
        cross_agents: Sequence[CrossPairAgent] = (),
    ) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.release_id = release_id
        self._agents = {agent.spec.agent_id: agent for agent in agents}
        self._cross = {agent.spec.agent_id: agent for agent in cross_agents}
        self._windows = {
            agent_id: {pair: [] for pair in agent.spec.pairs}
            for agent_id, agent in self._cross.items()
        }
        self._decided: dict[str, datetime | None] = {}
        self.pairs = tuple(sorted(
            {agent.spec.pair for agent in agents}
            | {pair for agent in cross_agents for pair in agent.spec.pairs}
        ))
        self.venue = venue
        self.reader = reader
        self.gateway = gateway
        self.depth = depth
        self.mode_store = mode_store
        self.risk_engine = risk_engine
        self.approvals = approvals
        self.entries_paused = entries_paused
        self.interval = interval
        self.notify = notify
        self.on_proposal = on_proposal  # Telegram sends its own approval message; this is extra
        self.clock = clock
        self._lock = threading.RLock()
        self._bars: dict[str, list[Any]] = {agent_id: [] for agent_id in self._agents}
        self.status = {agent_id: AgentStatus() for agent_id in [*self._agents, *self._cross]}
        self.report: ReconciliationReport | None = None
        self._view_report: ReconciliationReport | None = None  # what the console shows
        self._recon_failures = 0
        self._exit_notes: dict[str, str] = {}  # pair -> last exit outcome announced

        self.oms = OmsStore(self.root / "oms.sqlite3")
        self.ledger_store = ProductionLedgerStore(self.root / "ledger.sqlite3")
        self.ledger: Any = None  # opened by start(): genesis needs the venue's IDR balance
        self.cursors = ReconciliationCursorStore(self.root / "recon_cursor.sqlite3")
        self.baselines = BaselineStore(self.root / "baseline.json")
        self._book_path = self.root / "exits.json"
        self.book = ExitBook.load(self._book_path)
        self._risk_path = self.root / "risk_manager.json"
        self.night = NightPermissionStore(self.root / "night_permission.json")
        self.client = BotScopedClient(
            reader, self.baselines.load, self._is_bot_order, self._is_bot_client_order
        )
        self.router = OrderRouter(oms_store=self.oms, venue=venue, require_permit=True)
        self.gate = AuthorityGate(max_reconciliation_age_seconds=MAX_RECONCILIATION_AGE_SECONDS)
        self.emitter = ProposalEmitter(approvals, clock=clock, ttl_seconds=proposal_ttl_seconds)
        self.pipeline = TradingPipeline(
            mode=ExecutionMode.MANUAL_APPROVAL,
            gateway=gateway,
            constructor=PortfolioConstructor(),
            risk_engine=risk_engine,
            oms_store=self.oms,
            order_router=self.router,
            approval_store=approvals,
            max_reconciliation_age_seconds=MAX_RECONCILIATION_AGE_SECONDS,
            authority_gate=self.gate,
            require_execution_snapshot=True,
            release_ref=release_id,
            estimated_fee_rate=ESTIMATED_FEE_RATE,
            fee_precision=FEE_PRECISION,
            quantity_precision=QTY_PRECISION,
        )

    # -- lifecycle ---------------------------------------------------------------------------

    def start(self) -> None:
        """Genesis on first start (ledger at the pool, baseline, cursor); later starts reload."""
        now = self.clock()
        self._end_night(now, "LAPSED", "TRADER_RESTARTED")  # a restart never trades by itself
        fresh = self.baselines.load() is None
        account = self.reader.get_account_snapshot()
        idr = account.balances.get("idr")
        if idr is None:
            raise BaselineError("VENUE_IDR_BALANCE_MISSING")
        self.ledger = self.ledger_store.initialize_if_empty(
            initial_cash=min(POOL_CASH, idr.total), init_timestamp=now
        )
        if fresh:
            if self.ledger.transactions[1:] or self.oms.load_all_orders():
                raise BaselineError("BASELINE_MISSING_FOR_EXISTING_LEDGER")
            self.baselines.save(
                compute_baseline(
                    account, ledger_cash=self.ledger.cash, ledger_positions={},
                    tracked_pairs=self.pairs,
                ),
                reason="GENESIS", actor="trader", at=now,
            )
        if self.cursors.load(SCOPE_ID) is None:
            self.cursors.initialize(
                scope_id=SCOPE_ID, start_ms=int((now - timedelta(minutes=5)).timestamp() * 1000),
                at=now,
            )
        for order in self.oms.load_nonterminal_orders():
            if order.state in (OmsOrderState.SUBMITTING, OmsOrderState.CANCEL_PENDING):
                # A crash between the durable intent and the venue answer: the venue is asked
                # (UNKNOWN resolution), never written to again blindly.
                orphan = OmsStateMachine.transition(
                    order, OmsOrderState.UNKNOWN, at=max(now, order.updated_at),
                    reason=f"RESTART_ORPHAN:{order.state.value}",
                )
                self.oms.apply_transition(order, orphan, event_id=f"orphan_{uuid.uuid4().hex}")
                logger.warning("restart: %s %s -> UNKNOWN", order.internal_order_id, order.state)
        if self._risk_path.exists():
            manager = PortfolioRiskManager.load_from_json(self._risk_path)
        else:
            manager = PortfolioRiskManager(LIVE_RISK_POLICY, self.ledger.cash, now)
        self.risk_engine.risk_manager = manager
        self.coordinator = DurableReconciliationCoordinator(
            service=PrivateReadOnlyReconciliationService(client=self.client, clock=self.clock),
            cursor_store=self.cursors,
            scope_id=SCOPE_ID,
            fill_ingester=VenueFillIngester(
                ledger=self.ledger, ledger_store=self.ledger_store, oms_store=self.oms
            ),
        )

    def rebaseline(self, *, actor: str, reason: str) -> dict[str, Decimal]:
        """Owner action after trading the same account by hand; refused while bot orders open."""
        with self._lock:
            if self.oms.load_nonterminal_orders():
                raise BaselineError("REBASELINE_REFUSED_OPEN_BOT_ORDERS")
            positions = {pair: pos.base_qty for pair, pos in self.ledger.positions.items()}
            baseline = compute_baseline(
                self.reader.get_account_snapshot(), ledger_cash=self.ledger.cash,
                ledger_positions=positions, tracked_pairs=self.pairs,
            )
            self.baselines.save(baseline, reason=reason, actor=actor, at=self.clock())
            return baseline

    def _is_bot_order(self, venue_order_id: str) -> bool:
        return self.oms.find_order_by_venue_id(str(venue_order_id)) is not None

    def _is_bot_client_order(self, client_order_id: str) -> bool:
        return self.oms.find_order_by_client_order_id(str(client_order_id)) is not None

    def _save(self) -> None:
        self.book.save(self._book_path)

    # -- feed side -----------------------------------------------------------------------------

    def agents_for_feed(self, identity: str) -> list[Any]:
        from types import SimpleNamespace

        from indodax_lab.paper.live_feed import feed_identity

        interval = {3600: "1h", 900: "15m", 14400: "4h", 86400: "1d"}.get(
            int(self.interval.total_seconds()), "1h"
        )
        single = [a for a, agent in self._agents.items()
                  if feed_identity(agent.spec.pair, interval) == identity]
        cross = [a for a, agent in self._cross.items()
                 if any(feed_identity(p, interval) == identity for p in agent.spec.pairs)]
        return [SimpleNamespace(agent_id=a, version=self.release_id) for a in single + cross]

    def process(self, agent_id: str, event: Any, _version: str | None = None) -> None:
        with self._lock:
            if agent_id in self._cross:
                self.on_cross_event(agent_id, event)
            else:
                self.on_event(agent_id, event)

    def on_event(self, agent_id: str, event: Any) -> None:
        agent = self._agents[agent_id]
        runtime = agent.runtime
        pair = agent.spec.pair
        bar = event.observation
        status = self.status[agent_id]
        bars = self._bars[agent_id]
        mine = self.book.owners.get(pair) == agent_id
        held = self.book.exits.for_pair(pair) if mine else None
        # On the fill bar the runtime's own bar-range exit rules would read pre-fill prices.
        shown = held if held is not None and not _fill_bar(held, bar) else None
        state = RuntimeState(
            runtime_plan_digest=runtime.plan_digest,
            candidate_digest=runtime.candidate_digest,
            feature_state=FeatureState(bars=tuple(bars), digest=feature_state_digest(bars)),
            exit_state=ExitState(positions=(shown,) if shown is not None else ()),
        )
        fault = None
        try:
            intents = tuple(runtime.evaluate(event, state))
        except Exception as exc:  # noqa: BLE001 - one agent's fault stops only its entries
            fault, intents = f"{type(exc).__name__}:{exc}"[:200], ()
        if fault is None:
            window = max(50, runtime.required_window or 0)
            bars.append(bar)
            del bars[:-window]
        fresh = self.clock() - bar.close_time <= self.interval * 2
        # The held position's stop is the trader's, not the strategy's: it is checked even
        # when the strategy raised (I5).
        stop_hit = self._advance_held(held, bar, fresh) if held is not None else None
        status.last_bar_at = bar.close_time
        if fault is not None:
            status.status, status.reason = "FAULT", fault
        elif not fresh:
            status.status = "WARMING"  # replayed history: never a decision about the present
        else:
            status.status, status.reason = "RUNNING", None
        if not fresh:
            return
        # A bar the position already saw (or that closed before its fill) decides no exit.
        new_bar = held is not None and (
            held.last_bar_close_time is None or bar.close_time > held.last_bar_close_time)
        if new_bar and (stop_hit or any(i.side == OrderSide.SELL for i in intents)):
            self._mark_exit(pair, "STOP_LOSS" if stop_hit == "STOP_LOSS" else "EXIT_RULE")
            self._save()
            self._drive_exits(self.clock())
        for intent in intents:
            if intent.side == OrderSide.BUY:
                self._propose(agent_id, agent.spec.agent_kind, agent.strategy_id, intent, bar, bars)

    def on_cross_event(self, agent_id: str, event: Any) -> None:
        """Cross-pair agent (C04/C11/C12): one decision per timestamp once every pair closed it."""
        agent = self._cross[agent_id]
        bar = event.observation
        pair = bar.pair
        status = self.status[agent_id]
        windows = self._windows[agent_id]
        windows[pair] = [*windows[pair], bar][-(DEFAULT_WINDOW_BARS + 1):]
        fresh = self.clock() - bar.close_time <= self.interval * 2
        held = self.book.exits.for_pair(pair) if self.book.owners.get(pair) == agent_id else None
        hit = self._advance_held(held, bar, fresh) if held is not None else None
        if hit and fresh:
            self._mark_exit(pair, "STOP_LOSS" if hit == "STOP_LOSS" else "EXIT_RULE")
            self._save()
            self._drive_exits(self.clock())
        status.last_bar_at = bar.close_time
        if not fresh:
            status.status = "WARMING"
            return
        status.status, status.reason = "RUNNING", None
        moment = bar.close_time
        aligned = all(w and w[-1].close_time == moment for w in windows.values())
        if not aligned or self._decided.get(agent_id) == moment:
            return
        self._decided[agent_id] = moment
        cash = None if self.ledger is None else self.ledger.cash - sum(
            self._reservations().values(), Decimal("0"))
        try:
            frame = build_multi_pair_frame(windows, moment, available_cash_idr=cash).frame
            intents = agent.decide(frame) if frame.eligible_pairs else []
        except Exception as exc:  # noqa: BLE001 - one agent's fault stops only that agent
            status.status, status.reason = "FAULT", f"{type(exc).__name__}:{exc}"[:200]
            return
        for raw in intents:
            if raw.side != OrderSide.BUY or raw.pair not in windows:
                continue
            intent = raw.model_copy(update={
                "strategy_id": agent.strategy_id,
                "intent_id": f"{agent_id}:{moment.isoformat()}:{raw.intent_id}",
            })
            self._propose(agent_id, "TA", agent.strategy_id, intent, windows[raw.pair][-1],
                          windows[raw.pair])

    def _advance_held(self, held: Any, bar: Any, fresh: bool) -> str | None:
        """Advance the held position's exit state on a new bar; the exit reason the bar hit.

        Bars at or before the last one seen (or the entry fill) never move the stop
        (``advance_exit_state``); a position armed before it recorded its fill time is not
        advanced by replayed history either (C1).
        """
        if _fill_bar(held, bar):
            # Its open, high and low include trading before the fill: only the close is post-fill
            # evidence, for the exits and for the trailing stop (the live stop watcher covers the
            # stop in between).
            bar = bar.model_copy(update={"open": bar.close, "high": bar.close, "low": bar.close})
        decisions = exit_decisions(ExitState(positions=(held,)), bar)
        if held.last_bar_close_time is None and not fresh:
            return None
        advanced = advance_exit_state(ExitState(positions=(held,)), bar)
        if advanced.positions != (held,):
            others = tuple(p for p in self.book.exits.positions if p.pair != held.pair)
            self.book.exits = ExitState(positions=others + advanced.positions)
            self._save()
        last = held.last_bar_close_time
        new = last is None or bar.close_time > last
        return decisions[0].reason if decisions and new else None

    def _global_block_reason(self) -> str | None:
        """Why no agent may enter now, whatever the pair (None: entries allowed)."""
        mode = self.mode_store.get_effective_mode()
        if mode != ExecutionMode.MANUAL_APPROVAL:
            return f"MODE_NOT_MANUAL_APPROVAL:{mode.value}"
        if self.entries_paused():
            return "ENTRIES_PAUSED"
        if self.risk_engine.is_kill_switch_active:
            return "KILL_SWITCH_ACTIVE"
        return None

    def _entry_block_reason(self, pair: str, now: datetime) -> str | None:
        blocked = self._global_block_reason()
        if blocked is not None:
            return blocked
        if self.report is None or not self.report.healthy:
            return "RECONCILIATION_UNHEALTHY"
        if (now - self.report.evaluated_at).total_seconds() > MAX_RECONCILIATION_AGE_SECONDS:
            return "RECONCILIATION_STALE"
        held = self.ledger.positions.get(pair)
        open_entry = any(
            o.pair == pair and o.side == OrderSide.BUY for o in self.oms.load_nonterminal_orders()
        )
        live_proposal = any(
            p.order.pair == pair
            and p.status in (ProposalStatus.PENDING, ProposalStatus.APPROVED)
            and now <= p.expires_at
            for p in self.approvals.get_all()
        )
        # Dust the venue will not sell (I6) does not occupy the pair; the ledger keeps it.
        holds = held is not None and held.base_qty > 0 \
            and self.book.dust.get(pair) != str(held.base_qty)
        if holds or pair in self.book.owners or open_entry or live_proposal \
                or pair in self.book.pending:
            return "PAIR_OCCUPIED"
        return None

    def _propose(
        self, agent_id: str, kind: Any, label: str, intent: Any, bar: Any, bars: Sequence[Any]
    ) -> None:
        now = self.clock()
        status = self.status[agent_id]
        status.last_signal_at = bar.close_time
        pair = intent.pair
        # Short, deterministic ids: the venue's client order id length is unproven (J4).
        short = hashlib.sha256(intent.intent_id.encode("utf-8")).hexdigest()[:24]
        intent = intent.model_copy(update={"intent_id": short})
        reason = self._entry_block_reason(pair, now)
        atr = entry_atr(bars)
        if reason is None and atr is None:
            reason = "EXIT_ATR_UNAVAILABLE"
        if reason is None and intent.stop_loss is None:
            reason = "STOP_LOSS_REQUIRED"
        price = intent.limit_price or bar.close
        if reason is None:
            try:
                cash, positions, marks = self._book(now)
            except Exception as exc:  # noqa: BLE001 - no mark, no sizing
                reason = f"MARK_UNAVAILABLE:{type(exc).__name__}"
        if reason is None:
            marks = {**marks, pair: price}
            equity = cash + sum((p.base_qty * marks[q] for q, p in positions.items()), Decimal("0"))
            sized = self.risk_engine.risk_manager.assess_order(
                intent.model_copy(update={"limit_price": price}),
                current_equity=equity,
                current_positions=positions,
                mark_prices=marks,
                evaluation_time=now,
                available_cash=cash - sum(self._reservations().values(), Decimal("0")),
                estimated_fee_rate=ESTIMATED_FEE_RATE,
                fee_precision=FEE_PRECISION,
                quantity_precision=QTY_PRECISION,
                max_risk_amount=MAX_RISK_PER_TRADE,
            )
            if not sized.approved:
                reason = f"RISK:{sized.reason_code}"
        if reason is not None:
            status.reason = reason
            status.last_skip = f"{bar.close_time:%Y-%m-%d %H:%M} {reason}"
            logger.info("entry skipped %s %s: %s", agent_id, pair, reason)
            return
        emitted = self.emitter.emit(
            [intent.model_copy(update={"desired_qty": sized.approved_qty, "limit_price": price})],
            agent_kind=kind,
            rationale=(
                f"{label} · {pair} · bar {bar.close_time:%Y-%m-%d %H:%M} UTC",
                "UNQUALIFIED (CR-20261022): belum ada bukti forward 90 hari/100 trade",
            ),
            reference_price=price,
        )
        for proposal in emitted.proposals:
            self.book.planned_atr[proposal.order.internal_order_id] = atr
            self.book.planned_agent[proposal.order.internal_order_id] = agent_id
            self._save()  # the exit plan is durable before anything can approve the entry
            if self._night_approved(proposal, now):
                continue
            order, plan = proposal.order, proposal.plan
            self.on_proposal(
                f"Proposal {proposal.proposal_id} {pair} BUY {order.desired_qty} @ "
                f"{order.limit_price}; stop {plan.stop_loss}, target {plan.take_profit or '-'}, "
                f"risiko Rp {(plan.risk_per_unit * order.desired_qty):.0f}; kedaluwarsa "
                f"{proposal.expires_at:%H:%M} UTC. Setujui di Telegram atau console."
            )
        if emitted.skipped:
            status.reason = ",".join(r for _i, r in emitted.skipped)
        self._save()

    # -- night permission (CR-20261219) ----------------------------------------------------------

    def _night_block_reason(self) -> str | None:
        """Why tonight's permission may not be (or stay) on: any of these ends it.

        One failed venue read already blocks entries by itself; the permission ends on a real
        mismatch or when the failures repeat (the report the console shows).
        """
        reason = self._global_block_reason()
        if reason is not None:
            return reason.split(":")[0].removesuffix("_ACTIVE")
        return self.uncertain_reason()

    def uncertain_reason(self) -> str | None:
        """Why the trader cannot be sure of its own money right now (None: it can)."""
        if self._view_report is None or not self._view_report.healthy:
            return "RECONCILIATION"
        if any(o.state == OmsOrderState.UNKNOWN for o in self.oms.load_nonterminal_orders()):
            return "UNKNOWN_ORDER_PENDING"
        if self.risk_engine.risk_manager.is_halted:
            return "RISK_HALTED"
        return None

    def _night_unsent(self) -> set[str]:
        """Approved proposals that expired without an order at the venue: they used nothing."""
        unsent = set()
        for pid, outcome in dict(self.book.executed).items():
            proposal = self.approvals.get(pid)
            if outcome != "EXPIRED_BEFORE_EXECUTION" or proposal is None:
                continue
            order = self.oms.load_order(proposal.order.internal_order_id)
            if order is None or order.state == OmsOrderState.REJECTED:
                unsent.add(pid)
        return unsent

    def _night_approved(self, proposal: Any, now: datetime) -> bool:
        """Approve a fresh entry under tonight's permission; False leaves it to the owner.

        It replaces the owner's tap only: ``_execute_approved`` runs every check as usual.
        """
        night = self.night.active()
        if night is None or not night.starts_at <= now < night.ends_at:
            return False
        order = proposal.order
        costs = approval_costs(proposal, ESTIMATED_FEE_RATE)
        reason = self._night_block_reason() or self.night.reserve(
            now, proposal_id=proposal.proposal_id, pair=order.pair,
            risk_idr=costs[1] if costs else None, unsent=self._night_unsent(),
        )
        if reason is not None:
            self.notify(
                f"Izin malam tidak dipakai untuk {_pair_label(order.pair)}: "
                f"{NIGHT_REASON_TEXT.get(reason, reason)}. Proposalnya menunggu persetujuanmu."
            )
            return False
        operator, secret = f"night-permission:{night.night}", self.approvals.signing_secret
        nonce = uuid.uuid4().hex if secret else None
        try:
            self.approvals.approve(
                proposal.proposal_id, operator_id=operator, at=now, reason="NIGHT_PERMISSION",
                token=generate_approval_token(proposal.proposal_id, operator, proposal.expires_at,
                                              secret, nonce=nonce) if secret else None,
                nonce=nonce,
            )
        except (ValueError, PermissionError, TimeoutError) as exc:  # e.g. the owner was faster
            logger.warning("night approval of %s refused: %s", proposal.proposal_id, exc)
            return False
        self.notify(
            f"Izin malam: entry {_pair_label(order.pair)} disetujui otomatis. Beli "
            f"{_qty(order.desired_qty)} @ {_rp(order.limit_price)}, stop "
            f"{_rp(proposal.plan.stop_loss)}, risiko {_rp(costs[1])} termasuk fee. "
            "Dikirim setelah lolos pemeriksaan harga dan likuiditas."
        )
        return True

    def _night_covers(self, proposal: Any, now: datetime) -> bool:
        """An entry the permission approved goes out only while that same night is still on."""
        kind, _, key = (proposal.decided_by or "").partition(":")
        if kind != "night-permission":
            return True  # the owner's own approval
        night = self.night.active()
        return night is not None and night.night == key and now < night.ends_at

    def _check_night(self, now: datetime) -> None:
        night = self.night.active()
        if night is None:
            return
        if now >= night.ends_at:
            self._end_night(now, "FINISHED", "WINDOW_ENDED")
            return
        reason = self._night_block_reason()
        if reason is not None:
            self._end_night(now, "LAPSED", reason)

    def _end_night(self, now: datetime, status: Any, reason: str) -> None:
        night = self.night.end(now, status, reason)
        if night is None:
            return
        head = "Izin malam selesai." if status == "FINISHED" else (
            f"Izin malam berhenti: {NIGHT_REASON_TEXT.get(reason, reason)}. Entry berikutnya "
            "menunggu persetujuanmu.")
        self.notify(f"{head} {self._night_summary(night)}")

    def _night_summary(self, night: NightPermission) -> str:
        unsent = self._night_unsent()
        sent = [e for e in night.entries if e.proposal_id not in unsent]
        parts = [f"Order terpakai {len(sent)} dari {night.max_entries}."]
        for entry in night.entries:
            proposal = self.approvals.get(entry.proposal_id)
            order = self.oms.load_order(proposal.order.internal_order_id) if proposal else None
            if entry.proposal_id in unsent:
                last = self.book.blocked.get(entry.proposal_id, "")
                word = f"tidak jadi dikirim ({BLOCK_REASON_TEXT.get(last, last) or 'kedaluwarsa'})"
            else:
                word = order.state.value if order is not None else "belum dikirim"
            parts.append(f"{_pair_label(entry.pair)}: {word}.")
        for item in night.refused:
            pair, why = item.split(":", 1)
            parts.append(f"{_pair_label(pair)} tidak memakai izin: {NIGHT_REASON_TEXT[why]}.")
        if not night.entries and not night.refused:
            parts.append("Tidak ada sinyal entry.")
        return " ".join(parts)

    def set_night(self, active: bool, *, actor: str) -> str | None:
        """The owner's switch (Telegram or console); the reason when it cannot go on now."""
        with self._lock:
            now = self.clock()
            if not active:
                self.night.end(now, "OFF", "OWNER_OFF")
            else:
                reason = self._night_block_reason()
                if reason is not None:
                    return reason
                try:
                    self.night.activate(now, actor)
                except ValueError as exc:
                    return str(exc)
            logger.info("night permission %s by %s", "on" if active else "off", actor)
            if not actor.startswith("telegram:"):  # Telegram edits its own message
                self.notify(f"Izin malam {'diaktifkan' if active else 'dimatikan'} dari console.")
            return None

    def night_prompt_due(self) -> bool:
        return self.night.prompt_due(self.clock())

    def night_prompted(self) -> None:
        with self._lock:
            self.night.mark_prompted(self.clock())

    def night_view(self) -> NightView:
        return night_view(self.night, self.clock(), blocked_reason=self._night_block_reason(),
                          unsent=self._night_unsent())

    # -- venue truth ----------------------------------------------------------------------------

    def _book(
        self, now: datetime, *, strict: bool = True
    ) -> tuple[Decimal, dict[str, Position], dict[str, Decimal]]:
        positions = {
            pair: Position(pair=pair, base_qty=pos.base_qty, cost_basis=pos.cost_basis)
            for pair, pos in self.ledger.positions.items()
            if pos.base_qty > 0
        }
        marks = {
            pair: self.gateway.get_market_snapshot(pair=pair, as_of_utc=now).last_price
            for pair in positions
        }
        # The gateway answers an unreachable ticker with last_price 0; valuing a position at 0
        # latched a false DRAWDOWN_BREACH on 2026-12-18. Unavailable is never zero for equity,
        # entries and risk; exits/cancels (strict=False) price from the book and must still go.
        missing = sorted(pair for pair, mark in marks.items() if not mark > 0)
        if strict and missing:
            raise ValueError("MARK_UNAVAILABLE:" + ",".join(missing))
        return self.ledger.cash, positions, marks

    def _reservations(self) -> dict[str, Decimal]:
        return {
            o.internal_order_id: (o.desired_qty - o.filled_qty) * (o.limit_price or Decimal("0"))
            * (1 + ESTIMATED_FEE_RATE)
            for o in self.oms.load_nonterminal_orders()
            if o.side == OrderSide.BUY
        }

    def _snapshot(
        self, now: datetime, *, exit_scope: bool, pair: str | None = None
    ) -> ExecutionSnapshot:
        cash, positions, marks = self._book(now, strict=not exit_scope)
        reservations = {k: v.quantize(Decimal("1")) for k, v in self._reservations().items()}
        # An exit is held back only by an uncertain write on its own pair (C2).
        unknown = sum(
            o.state == OmsOrderState.UNKNOWN and (pair is None or o.pair == pair)
            for o in self.oms.load_nonterminal_orders()
        )
        report = self.report
        return ExecutionSnapshot(
            snapshot_id=f"snap_{uuid.uuid4().hex[:12]}",
            created_at=now,
            ledger_revision=len(self.ledger.transactions),
            oms_revision=len(self.oms.load_all_orders()),
            risk_revision=0,
            available_cash=cash - sum(reservations.values(), Decimal("0")),
            current_equity=cash + sum((p.base_qty * marks[q] for q, p in positions.items()),
                                      Decimal("0")),
            positions={pair: p.base_qty for pair, p in positions.items()},
            mark_prices=marks,
            cash_reservations=reservations,
            # Exit scope (CR-20261022 §3): selling no more than the venue holds needs no healthy
            # entry reconciliation; the caller has just checked the venue balance itself.
            reconciliation_healthy=True if exit_scope else bool(report and report.healthy),
            reconciliation_scope="all",
            reconciliation_time=now if exit_scope or report is None else report.evaluated_at,
            unknown_orders_count=unknown,
        )

    def sync(self) -> None:
        with self._lock:
            now = self.clock()
            self._reconcile(now)
            self._check_night(now)  # before UNKNOWN is resolved: an uncertain order ends it
            self._resolve_unknown(now)
            self._close_finished_orders(now)
            self._release_undispatched(now)
            self._track_exits()
            self._expire_entries(now)
            self._check_live_stops(now)
            self._drive_exits(now)
            self._execute_approved(now)
            self._observe_risk(now)

    def _reconcile(self, now: datetime) -> None:
        def expected() -> set[str]:
            orders = self.oms.load_nonterminal_orders()
            return {o.venue_order_id for o in orders if o.venue_order_id}

        try:
            self.report = self.coordinator.run(
                ledger=self.ledger, tracked_pairs=self.pairs, expected_open_order_ids=expected,
                evaluation_time=now, auto_ingest_fills=True,
            ).report
            self._recon_failures = 0
            self._view_report = self.report
        except Exception as exc:  # noqa: BLE001 - an unreadable venue is an unhealthy venue
            self._recon_failures += 1
            detail = f"{type(exc).__name__}:{exc}"[:300]
            logger.warning("reconciliation failed (%d in a row): %s", self._recon_failures, detail)
            self.report = ReconciliationReport(  # entries are blocked from the first failure
                status=ReconciliationStatus.HALT_NEW_ORDERS,
                evaluated_at=now,
                issues=(ReconciliationIssue("RECONCILIATION_ERROR", detail),),
            )
            # A blip that heals within a few syncs is not a CRITICAL incident: the console
            # keeps the last report (it turns STALE by itself) until failures repeat.
            if self._recon_failures >= RECONCILIATION_FAILURES_BEFORE_INCIDENT \
                    or self._view_report is None:
                self._view_report = self.report
        if not self.report.healthy:
            logger.warning("reconciliation: %s", [i.code for i in self.report.issues])

    def _resolve_unknown(self, now: datetime) -> None:
        for order in self.oms.load_nonterminal_orders():
            if order.state == OmsOrderState.UNKNOWN:
                try:
                    self.router.resolve_unknown_order(order, now=now)
                except Exception as exc:  # noqa: BLE001 - stays UNKNOWN, entries stay blocked
                    logger.warning("unknown order %s unresolved: %s", order.internal_order_id, exc)

    def _close_finished_orders(self, now: datetime) -> None:
        for order in self.oms.load_nonterminal_orders():
            if order.state not in OPEN_STATES or not order.venue_order_id:
                continue
            try:
                venue = self.venue.get_order(order.pair, order.venue_order_id)
            except Exception:  # noqa: BLE001 - try again next sync
                continue
            if venue is None:
                continue
            status = str(getattr(venue, "status", "")).lower()
            if status.startswith("cancel") and venue.executed_qty == order.filled_qty:
                closed = OmsStateMachine.transition(
                    order, OmsOrderState.CANCELLED, at=max(now, order.updated_at),
                    reason="VENUE_CANCELLED",
                )
                self.oms.apply_transition(order, closed, event_id=f"closed_{uuid.uuid4().hex}")

    def _release_undispatched(self, now: datetime) -> None:
        """A NEW order never reached the venue (SUBMITTING is written before the network call).

        One left behind by a failed snapshot/permit would otherwise block its pair forever:
        an exit is rebuilt by the next ``_drive_exits``; an entry is kept only while its approved
        proposal can still execute.
        """
        retrying = {
            p.order.internal_order_id for p in self.approvals.get_all()
            if p.status == ProposalStatus.APPROVED and p.proposal_id not in self.book.executed
            and now <= p.expires_at
        }
        for order in self.oms.load_nonterminal_orders():
            if order.state != OmsOrderState.NEW or order.internal_order_id in retrying:
                continue
            released = OmsStateMachine.transition(
                order, OmsOrderState.REJECTED, at=max(now, order.updated_at),
                reason="NOT_DISPATCHED",
            )
            self.oms.apply_transition(order, released, event_id=f"undispatched_{uuid.uuid4().hex}")
            logger.warning("released undispatched order %s", order.internal_order_id)

    def _track_exits(self) -> None:
        """Arm exit state from the bot's filled entries; follow the held quantity; disarm at 0."""
        changed = False
        for order in self.oms.load_all_orders():
            oid = order.internal_order_id
            if order.side != OrderSide.BUY or order.filled_qty <= 0 or oid in self.book.armed:
                continue
            proposal = next(
                (p for p in self.approvals.get_all() if p.order.internal_order_id == oid), None
            )
            atr = self.book.planned_atr.get(oid)
            held = self.ledger.positions.get(order.pair)
            if proposal is None or proposal.plan is None or atr is None or held is None:
                self.notify(
                    f"KRITIS: posisi {_pair_label(order.pair)} terisi tanpa rencana exit ({oid})"
                )
                self.book.armed.append(oid)
                changed = True
                continue
            plan = proposal.plan
            others = ExitState(
                positions=tuple(p for p in self.book.exits.positions if p.pair != order.pair)
            )
            self.book.exits = open_position(
                others, pair=order.pair, strategy_id=plan.strategy_id,
                entry_price=order.average_fill_price or plan.entry_price, entry_atr=atr,
                stop_loss=plan.stop_loss, take_profit=plan.take_profit, qty=held.base_qty,
                opened_at=order.updated_at,  # bars closed before the fill never move the stop
            )
            self.book.owners[order.pair] = self.book.planned_agent.get(oid, "")
            self.book.dust.pop(order.pair, None)
            self.book.armed.append(oid)
            changed = True
            self.notify(
                f"Entry terisi {_pair_label(order.pair)}: {_qty(held.base_qty)} @ "
                f"{_rp(order.average_fill_price)}; stop {_rp(plan.stop_loss)}, "
                f"target {_rp(plan.take_profit)}"
            )
        open_pairs = {o.pair for o in self.oms.load_nonterminal_orders()}
        for position in self.book.exits.positions:
            held = self.ledger.positions.get(position.pair)
            qty = held.base_qty if held is not None else Decimal("0")
            others = tuple(p for p in self.book.exits.positions if p.pair != position.pair)
            if qty <= 0 and position.pair not in open_pairs:
                self.book.exits = ExitState(positions=others)
                self.book.owners.pop(position.pair, None)
                self.book.pending.pop(position.pair, None)
                self.book.held_back.pop(position.pair, None)
                self.notify(f"Posisi {_pair_label(position.pair)} tertutup")
                changed = True
            elif qty > 0 and qty != position.qty:
                self.book.exits = ExitState(positions=others + (position.model_copy(
                    update={"qty": qty}),))
                changed = True
        if changed:
            self._save()

    def _cancel(self, order: OmsOrder, now: datetime) -> None:
        try:
            permit = self.gate.authorize_cancel(
                order, self._snapshot(now, exit_scope=True), self.release_id, now
            )
            self.router.cancel_order(order, permit=permit, now=now)
        except Exception as exc:  # noqa: BLE001 - retried next sync
            logger.warning("cancel %s failed: %s", order.internal_order_id, exc)

    def _expire_entries(self, now: datetime) -> None:
        approved_at = {
            p.order.internal_order_id: p.decided_at for p in self.approvals.get_all()
            if p.decided_at is not None
        }
        for order in self.oms.load_nonterminal_orders():
            if order.side != OrderSide.BUY or order.state not in OPEN_STATES:
                continue
            approved = approved_at.get(order.internal_order_id, order.created_at)
            start = max(order.created_at, approved)
            if (now - start).total_seconds() <= ENTRY_LIMIT_TTL_SECONDS:
                continue
            try:  # an entry that filled meanwhile is booked by the fills, never cancelled (C3)
                # The trade client answers order lookups; the instrumented read client has none.
                if order.venue_order_id:
                    venue = self.venue.get_order(order.pair, order.venue_order_id)
                else:
                    venue = self.venue.get_order_by_client_order_id(
                        order.pair, order.client_order_id)
            except Exception as exc:  # noqa: BLE001 - no venue answer, no cancel: next sync
                logger.warning("expired entry %s not checked: %s", order.internal_order_id, exc)
                continue
            if venue is None or venue.executed_qty >= order.desired_qty \
                    or str(getattr(venue, "status", "")).lower() in ("filled", "finished"):
                continue
            self._cancel(order, now)

    def _mark_exit(self, pair: str, reason: str) -> None:
        """Request an exit; a pending stop is never downgraded, the other exit waits behind it."""
        current = self.book.pending.get(pair)
        stop, was_stop = reason in STOP_EXIT_REASONS, current in STOP_EXIT_REASONS
        if was_stop and not stop:
            self.book.held_back[pair] = reason
            return
        if stop and current is not None and not was_stop:
            self.book.held_back[pair] = current  # back in place if a live stop's bid recovers
        self.book.pending[pair] = reason

    def _exit_allowed(self, reason: str | None) -> bool:
        """HALT blocks take-profit and strategy exits; a breached stop still sells (2026-12-11)."""
        return reason in STOP_EXIT_REASONS or self._exits_allowed()

    def _exits_allowed(self) -> bool:
        """False while halted by the owner: only protective stops may then go out."""
        if self.mode_store.get_effective_mode() == ExecutionMode.HALTED:
            return False
        return (
            not self.risk_engine.is_kill_switch_active
            or self.risk_engine.kill_switch_reason() in AUTOMATIC_HALT_REASONS
        )

    def _check_live_stops(self, now: datetime) -> None:
        """Between closed bars the stop is checked against the live best bid every sync (I7).

        Only a fresh, uncrossed book decides; a missing, old or crossed one leaves the position to
        the bar check. It runs while halted too: a pending take-profit/strategy exit that the halt
        holds back is replaced by the stop once the bid breaches it.
        """
        for position in self.book.exits.positions:
            pair = position.pair
            pending = self.book.pending.get(pair)
            if pair not in self.book.owners or (pending and self._exit_allowed(pending)):
                continue
            try:
                book = self.depth(pair)
                bid = book.bids[0].price
                crossed = bool(book.asks) and bid >= book.asks[0].price
                # shortcut: Indodax's depth payload has no server timestamp, so this ages the
                # book from its local receive time (it only catches a cached/stale provider);
                # switch to the venue time if the feed ever carries one.
                age = (now - (book.venue_ts or book.received_at)).total_seconds()
            except Exception as exc:  # noqa: BLE001 - no bid: no decision this sync
                logger.warning("live stop %s unchecked: %s", pair, exc)
                continue
            if crossed:
                logger.warning("live stop %s unchecked: crossed book", pair)
                continue
            if age > LIVE_STOP_MAX_BOOK_AGE_SECONDS:
                logger.warning("live stop %s unchecked: book %ss old", pair, age)
                continue
            if bid <= position.stop_loss:
                self._mark_exit(pair, "STOP_LOSS_LIVE")
                self._save()

    def _exit_note(self, pair: str, outcome: str, text: str) -> None:
        """One message per pair and outcome: a venue refusing every retry is told once."""
        if self._exit_notes.get(pair) != outcome:
            self._exit_notes[pair] = outcome
            self.notify(text)

    def _drive_exits(self, now: datetime) -> None:
        if not self.book.pending:
            return
        halted = not self._exits_allowed()
        nonterminal = self.oms.load_nonterminal_orders()
        for pair in list(self.book.pending):
            if not self._exit_allowed(self.book.pending.get(pair)):
                continue  # halted: take-profit and strategy exits wait for the reset
            held = self.ledger.positions.get(pair)
            qty_held = held.base_qty if held is not None else Decimal("0")
            # An UNKNOWN order (uncertain write) on this pair keeps it in `mine`: that pair waits
            # for reconciliation, the other pairs' stops still run (C2).
            mine = [o for o in nonterminal if o.pair == pair]
            for order in mine:  # an exit wins over a resting entry; a stale sell is repriced
                stale = (now - order.updated_at).total_seconds() > EXIT_REPRICE_SECONDS
                if order.state in OPEN_STATES and (order.side == OrderSide.BUY or stale):
                    self._cancel(order, now)
            if mine:
                if any(o.state == OmsOrderState.UNKNOWN for o in mine):
                    self._exit_note(
                        pair, "WAIT_UNKNOWN",
                        f"Exit {_pair_label(pair)} ({self.book.pending.get(pair)}) menunggu: ada "
                        "order UNKNOWN di pair ini yang belum terselesaikan; tidak ada order "
                        "baru sampai status di venue jelas (bila perlu: cli.resolve_unknown)",
                    )
                continue
            if qty_held <= 0:
                self.book.pending.pop(pair, None)
                self.book.held_back.pop(pair, None)
                continue
            try:
                # No bot order rests on this pair here, so the bot's whole slice is free to sell;
                # `available` would also subtract coins the owner locked in their own orders.
                free = self.client.get_account_snapshot().balances[pair.split("_")[0]].total
                bid = self.depth(pair).bids[0].price
            except Exception as exc:  # noqa: BLE001 - no balance or book: try next sync
                logger.warning("exit %s waits: %s", pair, exc)
                continue
            position = self.book.exits.for_pair(pair)
            if self.book.pending.get(pair) == "STOP_LOSS_LIVE" and position is not None \
                    and bid > position.stop_loss:
                # The bid recovered before the sell went out: an exit the stop replaced waits again.
                prior = self.book.held_back.pop(pair, None)
                if prior is None:
                    self.book.pending.pop(pair, None)
                else:
                    self.book.pending[pair] = prior
                continue
            qty = _round_down(min(qty_held, free))
            if qty * bid < LIVE_RISK_POLICY.min_order_notional:
                if qty_held * bid < LIVE_RISK_POLICY.min_order_notional:
                    # Dust (I6): the venue will not take it. The pair is free again; the ledger
                    # keeps the remainder (no write-off without the owner).
                    self.book.dust[pair] = str(qty_held)
                    self.book.pending.pop(pair, None)
                    self.book.held_back.pop(pair, None)
                    self.book.owners.pop(pair, None)
                    self.book.exits = ExitState(positions=tuple(
                        p for p in self.book.exits.positions if p.pair != pair))
                    self.notify(
                        f"Sisa {_pair_label(pair)} {_qty(qty_held)} di bawah minimum order "
                        f"({_rp(LIVE_RISK_POLICY.min_order_notional)}); dianggap tertutup untuk "
                        "slot pair, tetap tercatat di ledger"
                    )
                elif self.book.dust.get(pair) != str(qty):
                    self.book.dust[pair] = str(qty)
                    self.notify(
                        f"Exit {_pair_label(pair)} {_qty(qty)} di bawah minimum order; "
                        "saldo venue lebih kecil dari ledger, perlu tindakan manual"
                    )
                continue
            order = OmsStateMachine.create(
                internal_order_id=f"exit-{pair}-{uuid.uuid4().hex[:10]}",
                client_order_id=f"x{uuid.uuid4().hex[:15]}",
                pair=pair, side=OrderSide.SELL, desired_qty=qty, created_at=now, limit_price=bid,
            )
            try:
                self.oms.create_order(order, event_id=f"init_{order.internal_order_id}")
                permit = self.gate.authorize(
                    order, self._snapshot(now, exit_scope=True, pair=pair), self.release_id,
                    None, now,
                )
                submitted = self.router.submit_order(order, permit=permit, now=now)
            except Exception as exc:  # noqa: BLE001 - retried next sync, named in the log
                logger.warning("exit %s not sent: %s", pair, exc)
                continue
            outcome = f"{submitted.state.value}:{submitted.last_reason or ''}"
            if submitted.state == OmsOrderState.REJECTED:
                text = (f"Exit {_pair_label(pair)} ditolak venue: {submitted.last_reason}; "
                        "dicoba ulang tiap sync")
            else:
                why = self.book.pending.get(pair)
                if halted:
                    why = f"STOP_LOSS_WHILE_HALTED:{why}"
                    logger.warning("protective stop sent while halted: %s %s", pair, qty)
                text = (f"Exit {_pair_label(pair)} ({why}): jual "
                        f"{_qty(qty)} @ {_rp(bid)} -> {submitted.state.value}")
            self._exit_note(pair, outcome if submitted.state == OmsOrderState.REJECTED
                            else f"sent:{order.internal_order_id}", text)
        self._save()

    def _approval_note(self, proposal: Any, text: str) -> None:
        """At most one blocked/expired note per approved proposal (persisted across restarts)."""
        if proposal.proposal_id in self.book.noted:
            return
        self.book.noted.append(proposal.proposal_id)
        self.notify(text)

    def _execute_approved(self, now: datetime) -> None:
        """Send approved entries; every one that does not go gets a named reason (UI contract)."""
        global_reason = self._global_block_reason()
        if global_reason is not None:
            global_reason = global_reason.split(":")[0].removesuffix("_ACTIVE")
        unknown = any(
            o.state == OmsOrderState.UNKNOWN for o in self.oms.load_nonterminal_orders()
        )
        for proposal in self.approvals.get_all():
            pid = proposal.proposal_id
            if proposal.status != ProposalStatus.APPROVED or pid in self.book.executed:
                continue
            order = proposal.order
            label = f"{_pair_label(order.pair)} ({pid})"
            if now > proposal.expires_at:
                self.book.executed[pid] = "EXPIRED_BEFORE_EXECUTION"
                last = self.book.blocked.get(pid)
                why = f": {BLOCK_REASON_TEXT.get(last, last)}" if last else ""
                self._approval_note(
                    proposal, f"Approval {label} kedaluwarsa sebelum dieksekusi{why}."
                )
                continue
            existing = self.oms.load_order(order.internal_order_id)
            if existing is not None and existing.state != OmsOrderState.NEW:
                self.book.executed[pid] = existing.state.value
                continue
            reason = global_reason
            # The pipeline would latch the kill switch on an UNKNOWN order; an uncertain write
            # that heals before any new write must not need an owner reset.
            if reason is None and unknown:
                reason = "UNKNOWN_ORDER_PENDING"
            if reason is None and not self._night_covers(proposal, now):
                reason = "NIGHT_PERMISSION_OFF"
            if reason is None:
                try:
                    submitted = self._submit_approved(proposal, now)
                except Exception as exc:  # noqa: BLE001 - retried until the proposal expires
                    reason = block_reason(exc)
                    logger.warning("approval %s not executed: %s: %s", pid, reason, exc)
            if reason is not None:
                self.book.blocked[pid] = reason
                self._approval_note(
                    proposal,
                    f"Approval {label} belum dieksekusi: {BLOCK_REASON_TEXT.get(reason, reason)} "
                    f"[{reason}]. Dicoba ulang sampai {proposal.expires_at:%H:%M} UTC.",
                )
                continue
            self.book.executed[pid] = submitted.state.value
            self.notify(
                f"Order {_pair_label(order.pair)} BELI {_qty(order.desired_qty)} @ "
                f"{_rp(order.limit_price)} -> {submitted.state.value}"
            )
        self._save()

    def _submit_approved(self, proposal: Any, now: datetime) -> OmsOrder:
        order = proposal.order
        book = self.depth(order.pair)
        decision = evaluate_liquidity(
            book, side=order.side, order_notional_idr=order.desired_qty * order.limit_price,
            risk_reducing=False, bar_available_at=None, now=now,
        )
        # CR-20261022 §3: bar age was checked when proposed; after a manual approval the
        # book age, the drift gate and the pipeline slippage check decide.
        reasons = [r for r in decision.reasons if r != "BAR_STALE"]
        if reasons:
            raise ValueError("LIQUIDITY_INELIGIBLE:" + ",".join(reasons))
        stop = proposal.plan.stop_loss if proposal.plan is not None else None
        check_entry_price_drift(order.limit_price, book.asks[0].price, stop)
        self.pipeline.mode = ExecutionMode.MANUAL_APPROVAL
        return self.pipeline.execute_approved_proposal(
            proposal.proposal_id, now=now,
            market_snapshot=self.gateway.get_market_snapshot(pair=order.pair, as_of_utc=now),
            reconciliation_report=self.report,
            execution_snapshot=self._snapshot(now, exit_scope=False),
        )

    def _observe_risk(self, now: datetime) -> None:
        manager = getattr(self.risk_engine, "risk_manager", None)
        try:
            cash, positions, marks = self._book(now)
        except Exception:  # noqa: BLE001 - no marks, no equity observation this round
            return
        equity = cash + sum((p.base_qty * marks[q] for q, p in positions.items()), Decimal("0"))
        manager.observe_equity(equity, now)
        manager.save_to_json(self._risk_path)

    # -- operator ------------------------------------------------------------------------------

    def resume(self, *, actor: str, reason: str = "OPERATOR_RESUME") -> tuple[str, ...]:
        """Console Resume (or ``deploy_resume``): every gate, then RECOVERY -> MANUAL_APPROVAL."""
        with self._lock:
            now = self.clock()
            failed = []
            if self.mode_store.verify_journal_integrity() is not True:
                failed.append("RECOVERY_GATE_FAILED")
            if self.risk_engine.verify_risk_state_integrity() is not True \
                    or self.risk_engine.is_kill_switch_active:
                failed.append("RISK_GATE_FAILED")
            if self.report is None or not self.report.healthy or (
                now - self.report.evaluated_at
            ).total_seconds() > MAX_RECONCILIATION_AGE_SECONDS:
                failed.append("RECONCILIATION_GATE_FAILED")
            manager = getattr(self.risk_engine, "risk_manager", None)
            if manager is None or manager.is_halted:
                failed.append("RISK_VALUATION_HALTED")
            if failed:
                return tuple(failed)
            path = (ExecutionMode.RECOVERY, ExecutionMode.READ_ONLY, ExecutionMode.SHADOW,
                    ExecutionMode.MANUAL_APPROVAL)
            for mode in path:
                current = self.mode_store.get_effective_mode()
                if current != mode and validate_mode_transition(current, mode):
                    self.mode_store.transition_to(mode, reason=reason, operator=actor)
            if self.mode_store.get_effective_mode() != ExecutionMode.MANUAL_APPROVAL:
                return ("MODE_TRANSITION_FAILED",)
            return ()

    # -- console reads -----------------------------------------------------------------------

    def agents_view(self) -> AgentsView:
        now = self.clock()
        rows = []
        listed = [(a, (x.spec.pair,), x.spec.agent_kind) for a, x in self._agents.items()]
        listed += [(a, x.spec.pairs, "TA") for a, x in self._cross.items()]
        blocked = self._global_block_reason()
        if blocked is not None:
            blocked = "ENTRIES_BLOCKED:" + blocked.removeprefix("MODE_NOT_MANUAL_APPROVAL:")
        for agent_id, pairs, kind in sorted(listed, key=lambda row: row[1]):
            status = self.status[agent_id]
            pending = sum(
                1 for p in self.approvals.get_all()
                if p.status == ProposalStatus.PENDING and now <= p.expires_at
                and self.book.planned_agent.get(p.order.internal_order_id) == agent_id
            )
            owned = None
            held_pairs = [p for p in pairs if self.book.owners.get(p) == agent_id]
            if not held_pairs and self.ledger is not None:
                owned = Decimal(0)  # owns no pair: holds nothing (not "unavailable")
            elif len(held_pairs) == 1 and self.ledger is not None:
                position = self.ledger.positions.get(held_pairs[0])
                owned = position.base_qty if position is not None else None
            label = status.status if status.reason is None else f"{status.status}:{status.reason}"
            if status.status == "RUNNING" and status.reason is None and blocked:
                label = f"RUNNING:{blocked}"  # evaluating, but no entry can be proposed
            if status.last_skip:
                label += f" | last skip {status.last_skip}"
            rows.append(AgentView(
                strategy_id=agent_id, pair=",".join(pairs), status=label[:120],
                kind=kind, owned_qty=owned, pending_approvals=pending,
                last_signal_at=status.last_signal_at, last_bar_at=status.last_bar_at,
            ))
        return AgentsView(
            evidence=ResourceEvidence(
                status="AVAILABLE", source="production.live_trader",
                source_revision=self.release_id, as_of=now,
            ),
            data=tuple(rows),
        )

    def reconciliation_view(self) -> ReconciliationView:
        report, now = self._view_report, self.clock()
        source = "production.reconciliation"  # the console read service accepts only this source
        if report is None:
            return ReconciliationView(evidence=ResourceEvidence(
                status="UNAVAILABLE", source=source, reason="NO_RUN_YET"))
        stale = (now - report.evaluated_at).total_seconds() > MAX_RECONCILIATION_AGE_SECONDS
        return ReconciliationView(
            evidence=ResourceEvidence(
                status="UNAVAILABLE" if stale else "AVAILABLE", source=source, as_of=now,
                source_revision=report.evaluated_at.isoformat(),
                source_updated_at=report.evaluated_at, freshness="STALE" if stale else "FRESH",
                reason=("RECONCILIATION_STALE" if stale else
                        ",".join(issue.code for issue in report.issues) or None),
            ),
            healthy=None if stale else report.healthy,
            mismatch_count=None if stale else len(report.issues),
        )

    def ledger_view(self) -> LedgerView:
        if self.ledger is None:
            return LedgerView(evidence=ResourceEvidence(
                status="UNAVAILABLE", source=LEDGER_SOURCE, reason="LIVE_TRADER_NOT_STARTED"))
        orders, agents = self.oms.fill_orders(), dict(self.book.planned_agent)
        holding = any(p.base_qty > 0 for p in dict(self.ledger.positions).values())
        manager = getattr(self.risk_engine, "risk_manager", None)
        # Flat: cash is the whole of it. Holding: the last equity the risk brakes were run on.
        equity = getattr(manager, "last_observed_equity", None) if holding else self.ledger.cash
        return build_ledger_view(
            self.ledger, agent_of_fill=lambda fill: agents.get(orders.get(fill, "")) or None,
            bot_equity=equity, now=self.clock(),
        )

    def execution_view(self) -> LiveExecutionView:
        return LiveExecutionView(self)


class LiveExecutionView:
    """`restore()`-shaped read of the trader's OMS and ledger for the console's positions/orders."""

    namespace = "production"

    def __init__(self, trader: LiveTrader) -> None:
        self._trader = trader
        self.db_path = trader.root / "oms.sqlite3"

    def restore(self) -> Any:
        from indodax_lab.execution.state_store import ExecutionSnapshot as StateSnapshot

        trader = self._trader
        ledger = trader.ledger
        if ledger is None:
            raise RuntimeError("LIVE_TRADER_NOT_STARTED")
        orders: Mapping[str, Any] = {
            o.internal_order_id: {
                "client_order_id": o.client_order_id, "venue_order_id": o.venue_order_id,
                "pair": o.pair, "side": o.side.value, "desired_qty": o.desired_qty,
                "filled_qty": o.filled_qty, "state": o.state.value, "limit_price": o.limit_price,
                "average_fill_price": o.average_fill_price, "created_at": o.created_at,
                "updated_at": o.updated_at,
            }
            for o in trader.oms.load_all_orders()
        }
        return StateSnapshot(
            namespace="production",
            revision=len(ledger.transactions),
            feed_cursor=None,
            cash=ledger.cash,
            positions={
                pair: {"base_qty": pos.base_qty, "cost_basis": pos.cost_basis}
                for pair, pos in ledger.positions.items() if pos.base_qty > 0
            },
            orders=dict(orders),
            reservations={},
            last_transaction_id=None,
            halted=bool(trader.risk_engine.is_kill_switch_active),
        )
