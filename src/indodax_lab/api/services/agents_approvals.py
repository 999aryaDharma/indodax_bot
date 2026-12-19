"""Read models for Production agents and the manual-approval inbox."""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from indodax_lab.api.contracts.production import (
    AgentsView,
    AgentView,
    ApprovalItemView,
    ApprovalsView,
    NightPermissionView,
    ResourceEvidence,
)
from indodax_lab.control.approval import (
    ManualApprovalStore,
    PendingProposal,
    ProposalStatus,
    approval_binding_hash,
)
from indodax_lab.control.approval_telegram import approval_costs, max_entry_price
from indodax_lab.execution.entry_ttl import ENTRY_PRICE_TOLERANCE

AGENTS_SOURCE = "production.agents"
APPROVALS_SOURCE = "production.approval_store"
RECENT_LIMIT = 20


def _evidence(source: str, revision: str, updated_at: datetime | None) -> ResourceEvidence:
    return ResourceEvidence(
        status="AVAILABLE",
        source=source,
        source_revision=revision,
        as_of=datetime.now(UTC),
        source_updated_at=updated_at,
        freshness="FRESH",
    )


def _effective_status(proposal: PendingProposal, now: datetime) -> str:
    if proposal.status == ProposalStatus.PENDING and now > proposal.expires_at:
        return ProposalStatus.EXPIRED.value
    return proposal.status.value


def approval_item(
    proposal: PendingProposal,
    now: datetime,
    *,
    execution: tuple[str | None, str | None] = (None, None),
    context: dict[str, Any] | None = None,
) -> ApprovalItemView:
    order, plan = proposal.order, proposal.plan
    price = order.limit_price
    notional = price * order.desired_qty if price is not None else None
    context = context or {}
    pool, fee_rate = context.get("pool"), context.get("fee_rate")
    costs = approval_costs(proposal, fee_rate)
    base: dict[str, Any] = {
        "proposal_id": proposal.proposal_id,
        "proposal_hash": approval_binding_hash(proposal),
        "status": _effective_status(proposal, now),
        "pair": order.pair,
        "side": str(getattr(order.side, "value", order.side)).lower(),
        "quantity": order.desired_qty,
        "limit_price": price,
        "notional": notional,
        "created_at": proposal.created_at,
        "expires_at": proposal.expires_at,
        "decided_at": proposal.decided_at,
        "decided_by": proposal.decided_by,
        "decision_reason": proposal.decision_reason,
        "execution_state": execution[0],
        "execution_reason": execution[1],
        "max_entry_price": max_entry_price(proposal),
        "entry_tolerance_pct": ENTRY_PRICE_TOLERANCE * Decimal(100),
        "estimated_fee_rate": fee_rate,
        "estimated_fees": costs[0] if costs else None,
        "risk_with_fees": costs[1] if costs else None,
        "pool_idr": pool,
        "notional_pool_pct": notional / pool * Decimal(100) if notional and pool else None,
        "exposure_idr": context.get("exposure"),
        "current_mode": context.get("mode"),
    }
    if plan is not None:
        entry = plan.entry_price
        target = plan.take_profit
        base.update(
            strategy_id=plan.strategy_id,
            agent_kind=plan.agent_kind,
            plan_available=True,
            stop_loss=plan.stop_loss,
            take_profit=target,
            stop_distance_pct=(plan.stop_loss - entry) / entry * Decimal(100),
            target_distance_pct=(
                (target - entry) / entry * Decimal(100) if target is not None else None
            ),
            risk_amount=plan.risk_per_unit * order.desired_qty,
            reward_risk=plan.reward_risk,
            rationale=plan.rationale,
            signal_at=plan.signal_at,
        )
    return ApprovalItemView(**base)


def current_mode(state: Any) -> str | None:
    """The effective execution mode as text; None when there is no readable mode store."""
    store = getattr(state, "mode_store", None)
    try:
        mode = store.get_effective_mode() if store is not None else None
    except Exception:  # noqa: BLE001 - unreadable is unknown
        return None
    return None if mode is None else str(getattr(mode, "value", mode))


def approval_context(app: Any, positions: Any = None) -> dict[str, Any]:
    """Mode, fee rate, policy pool and bot exposure: one source for the card and Telegram.

    `positions` is a positions view the caller already read (None: read it here).
    """
    state = app.state
    exposure = None
    resolve = getattr(state, "resolve_production_service", None)
    try:
        if positions is None and callable(resolve):
            positions = resolve().positions_view()
        if positions is not None and positions.evidence.status != "UNAVAILABLE":
            exposure = sum((p.cost_basis for p in positions.data), Decimal(0))
    except Exception:  # noqa: BLE001 - unknown exposure stays None, never zero
        exposure = None
    return {
        "mode": current_mode(state),
        "fee_rate": getattr(state, "estimated_fee_rate", None),
        "pool": getattr(state, "policy_pool_idr", None),
        "exposure": exposure,
    }


def make_approval_context(app: Any):
    return lambda: approval_context(app)


# SUBMITTING stays its own state: the venue has not acknowledged the order yet.
_SUBMITTED = frozenset({"ACKNOWLEDGED"})


def _trader_book(app: Any) -> tuple[dict[str, str], dict[str, str]] | None:
    resolve = getattr(app.state, "resolve_production_service", None)
    try:
        raw = resolve().trader_book() if callable(resolve) else None
    except Exception:  # noqa: BLE001 - an unreadable book is UNAVAILABLE, never a 500
        return None
    if not isinstance(raw, dict):
        return None
    executed, blocked = raw.get("executed", {}), raw.get("blocked", {})
    if not isinstance(executed, dict) or not isinstance(blocked, dict):
        return None
    return executed, blocked


def _approval_reads(app: Any, order_ids: set[str]) -> tuple[Any, dict[str, str] | None]:
    """Positions and the shown approvals' order states, from one read (None, None: unknown)."""
    resolve = getattr(app.state, "resolve_production_service", None)
    try:
        return resolve().approval_reads(order_ids) if callable(resolve) else (None, None)
    except Exception:  # noqa: BLE001 - unknown, never "not submitted"
        return None, None


def execution_outcome(
    proposal: PendingProposal,
    now: datetime,
    book: tuple[dict[str, str], dict[str, str]] | None,
    orders: dict[str, str] | None,
) -> tuple[str | None, str | None]:
    """What became of an approval: SUBMITTED/FILLED/BLOCKED(reason)/EXPIRED/... (None if not
    approved). The OMS order state wins; then the trader's book; unknown is UNAVAILABLE."""
    if proposal.status != ProposalStatus.APPROVED:
        return None, None
    pid = proposal.proposal_id
    state = (orders or {}).get(proposal.order.internal_order_id)
    if state is not None and state != "NEW":
        return ("SUBMITTED" if state in _SUBMITTED else state), None
    if book is None:
        return "UNAVAILABLE", "TRADER_BOOK_UNAVAILABLE"
    executed, blocked = book
    outcome = executed.get(pid)
    if outcome == "EXPIRED_BEFORE_EXECUTION" or (outcome is None and now > proposal.expires_at):
        return "EXPIRED", blocked.get(pid) or "EXPIRED_BEFORE_EXECUTION"
    if outcome is not None:
        return ("SUBMITTED" if outcome in _SUBMITTED else str(outcome)), None
    if pid in blocked:
        return "BLOCKED", str(blocked[pid])
    return "AWAITING_EXECUTION", None


def approval_block_reason(app: Any, proposal: PendingProposal) -> str | None:
    """Why an approval must not be recorded right now (shared by dashboard and Telegram).

    A rejection is never gated: refusing to trade is always allowed. Outside MANUAL_APPROVAL the
    trader never executes an approval, so it is refused instead of silently expiring; only a
    declared LOCAL_SANDBOX (which never reaches the venue) is exempt from the mode check.
    """
    state = app.state
    engine = getattr(state, "risk_engine", None)
    if engine is not None:
        try:
            if bool(engine.is_kill_switch_active):
                return "KILL_SWITCH_ACTIVE"
        except Exception:  # noqa: BLE001 - unknown kill-switch state fails closed
            return "KILL_SWITCH_STATE_UNKNOWN"
    if getattr(state, "command_scope", None) != "LOCAL_SANDBOX":
        mode = current_mode(state)
        if mode is None:
            return "MODE_UNAVAILABLE"
        if mode != "MANUAL_APPROVAL":
            return "MODE_NOT_MANUAL_APPROVAL"
    command_store = getattr(state, "command_store", None)
    side = str(getattr(proposal.order.side, "value", proposal.order.side)).lower()
    if side == "buy" and command_store is not None and command_store.is_entries_paused():
        return "ENTRIES_PAUSED"
    return None


def make_approval_gate(app: Any):
    return lambda proposal: approval_block_reason(app, proposal)


def _night_permission(app: Any) -> NightPermissionView | None:
    owner = getattr(app.state, "night_permission", None) if app is not None else None
    try:
        return None if owner is None else NightPermissionView(**asdict(owner.night_view()))
    except Exception:  # noqa: BLE001 - unreadable is unavailable, never "off"
        return None


def build_approvals_view(store: Any, app: Any = None) -> ApprovalsView:
    if not isinstance(store, ManualApprovalStore):
        return ApprovalsView(
            evidence=ResourceEvidence(
                status="UNAVAILABLE",
                source=APPROVALS_SOURCE,
                reason="APPROVAL_AUTHORITY_UNAVAILABLE",
            )
        )
    now = datetime.now(UTC)
    proposals = store.get_all()
    # Only the approved proposals' orders are looked up, not the whole OMS history.
    approved = {p.order.internal_order_id for p in proposals
                if p.status == ProposalStatus.APPROVED}
    positions, orders = _approval_reads(app, approved) if app is not None else (None, None)
    context = approval_context(app, positions) if app is not None else None
    book = _trader_book(app) if app is not None and approved else None
    items = [
        approval_item(
            p, now, execution=execution_outcome(p, now, book, orders), context=context
        )
        for p in proposals
    ]
    pending = sorted((i for i in items if i.status == "PENDING"), key=lambda i: i.expires_at)
    recent = sorted(
        (i for i in items if i.status != "PENDING"),
        key=lambda i: i.decided_at or i.expires_at,
        reverse=True,
    )[:RECENT_LIMIT]
    revision = f"{len(items)}:{sum(1 for i in items if i.status != 'PENDING')}"
    newest = max((i.created_at for i in items), default=None)
    return ApprovalsView(
        evidence=_evidence(APPROVALS_SOURCE, revision, newest),
        pending=tuple(pending),
        recent=tuple(recent),
        night_permission=_night_permission(app),
    )


def build_agents_view(*, lifecycle: Any, adoption: Any, approvals: Any, reader: Any) -> AgentsView:
    if callable(reader):
        view = reader()
        if isinstance(view, AgentsView):
            return view
    ownerships = getattr(lifecycle, "list_ownerships", None)
    if not callable(ownerships):
        return AgentsView(
            evidence=ResourceEvidence(
                status="UNAVAILABLE", source=AGENTS_SOURCE, reason="AGENT_REGISTRY_UNAVAILABLE"
            )
        )
    latest_plan: dict[str, PendingProposal] = {}
    pending_counts: dict[tuple[str, str], int] = {}
    if isinstance(approvals, ManualApprovalStore):
        now = datetime.now(UTC)
        for proposal in sorted(approvals.get_all(), key=lambda p: p.created_at):
            if proposal.plan is None:
                continue
            latest_plan[proposal.plan.strategy_id] = proposal
            if _effective_status(proposal, now) == "PENDING":
                key = (proposal.plan.strategy_id, proposal.order.pair)
                pending_counts[key] = pending_counts.get(key, 0) + 1
    owned: dict[tuple[str, str], Decimal] = {}
    list_owned = getattr(adoption, "list_owned_assets", None)
    if callable(list_owned):
        owned = {(a.strategy_id, a.pair): a.quantity for a in list_owned()}
    rows = []
    for record in sorted(ownerships(), key=lambda r: (r.pair, r.strategy_id)):
        seen = latest_plan.get(record.strategy_id)
        plan = seen.plan if seen is not None else None
        rows.append(
            AgentView(
                strategy_id=record.strategy_id,
                pair=record.pair,
                status=record.status.value,
                kind=plan.agent_kind if plan is not None else "UNKNOWN",
                owned_qty=owned.get((record.strategy_id, record.pair)),
                pending_approvals=pending_counts.get((record.strategy_id, record.pair), 0),
                last_signal_at=plan.signal_at if plan is not None else None,
            )
        )
    revision = str(getattr(lifecycle, "get_revision", lambda: len(rows))())
    return AgentsView(evidence=_evidence(AGENTS_SOURCE, revision, None), data=tuple(rows))
