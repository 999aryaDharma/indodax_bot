"""Read models for Production agents and the manual-approval inbox."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from indodax_lab.api.contracts.production import (
    AgentsView,
    AgentView,
    ApprovalItemView,
    ApprovalsView,
    ResourceEvidence,
)
from indodax_lab.control.approval import (
    ManualApprovalStore,
    PendingProposal,
    ProposalStatus,
    approval_binding_hash,
)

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


def approval_item(proposal: PendingProposal, now: datetime) -> ApprovalItemView:
    order, plan = proposal.order, proposal.plan
    price = order.limit_price
    base: dict[str, Any] = {
        "proposal_id": proposal.proposal_id,
        "proposal_hash": approval_binding_hash(proposal),
        "status": _effective_status(proposal, now),
        "pair": order.pair,
        "side": str(getattr(order.side, "value", order.side)).lower(),
        "quantity": order.desired_qty,
        "limit_price": price,
        "notional": price * order.desired_qty if price is not None else None,
        "created_at": proposal.created_at,
        "expires_at": proposal.expires_at,
        "decided_at": proposal.decided_at,
        "decided_by": proposal.decided_by,
        "decision_reason": proposal.decision_reason,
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


def approval_block_reason(app: Any, proposal: PendingProposal) -> str | None:
    """Why an approval must not be recorded right now (shared by dashboard and Telegram).

    A rejection is never gated: refusing to trade is always allowed.
    """
    state = app.state
    engine = getattr(state, "risk_engine", None)
    if engine is not None:
        try:
            if bool(engine.is_kill_switch_active):
                return "KILL_SWITCH_ACTIVE"
        except Exception:  # noqa: BLE001 - unknown kill-switch state fails closed
            return "KILL_SWITCH_STATE_UNKNOWN"
    command_store = getattr(state, "command_store", None)
    side = str(getattr(proposal.order.side, "value", proposal.order.side)).lower()
    if side == "buy" and command_store is not None and command_store.is_entries_paused():
        return "ENTRIES_PAUSED"
    return None


def make_approval_gate(app: Any):
    return lambda proposal: approval_block_reason(app, proposal)


def build_approvals_view(store: Any) -> ApprovalsView:
    if not isinstance(store, ManualApprovalStore):
        return ApprovalsView(
            evidence=ResourceEvidence(
                status="UNAVAILABLE",
                source=APPROVALS_SOURCE,
                reason="APPROVAL_AUTHORITY_UNAVAILABLE",
            )
        )
    now = datetime.now(UTC)
    items = [approval_item(p, now) for p in store.get_all()]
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
