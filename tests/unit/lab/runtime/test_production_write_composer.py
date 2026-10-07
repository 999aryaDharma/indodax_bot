"""GAP 3.2+3.3: FAKE-venue-only Production write composition (J1 + M3 approval bridge).

TDD RED: this module imports write_composer, which does not exist yet.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.control.approval import ManualApprovalStore, ProposalStatus, approval_binding_hash
from indodax_lab.control.approval_telegram import ApprovalTelegramBridge
from indodax_lab.control.mode import ExecutionMode
from indodax_lab.execution.oms import OmsOrderState

NOW = datetime(2026, 9, 21, 10, 0, tzinfo=UTC)
PAIR = "btc_idr"
PRICE = Decimal("1000000000")
QTY = Decimal("0.02")
EQUITY = Decimal("5000000000")
CASH = Decimal("4977929970")


class StubRiskEngine:
    """Deterministic test double: approves everything, never tripped unless told."""

    def __init__(self) -> None:
        self.is_kill_switch_active = False
        self.trips: list[str] = []

    def assess_intent(self, intent: Any, **kwargs: Any) -> Any:
        return SimpleNamespace(
            approved=True, approved_qty=intent.desired_qty, reason_code="STUB_APPROVED"
        )

    def trigger_kill_switch(self, reason: str) -> None:
        self.is_kill_switch_active = True
        self.trips.append(reason)

    def verify_risk_state_integrity(self) -> bool:
        return True


def _intent(intent_id: str = "i1") -> SignalIntent:
    return SignalIntent(
        intent_id=intent_id,
        decision_ts=NOW,
        pair=PAIR,
        side=OrderSide.BUY,
        desired_qty=QTY,
        limit_price=PRICE,
        stop_loss=PRICE - Decimal("10000000"),
        take_profit=PRICE + Decimal("20000000"),
        strategy_id="strat_fake",
    )


def _compose(tmp_path: Path, **overrides: Any):
    from indodax_lab.runtimes.production.write_composer import (
        ProductionWriteConfig,
        compose_fake_production,
    )

    cfg = ProductionWriteConfig(
        state_dir=tmp_path / "prod_fake",
        enable_write=True,
        allowed_chat_ids=("123",),
        allowed_user_ids=("7",),
        **overrides,
    )
    return compose_fake_production(cfg, {}, risk_engine=StubRiskEngine())


def test_default_mode_is_disabled_and_execute_refuses(tmp_path: Path) -> None:
    from indodax_lab.runtimes.production.write_composer import (
        GateBlockedError,
        ProductionWriteConfig,
        compose_fake_production,
    )

    comp = compose_fake_production(ProductionWriteConfig(state_dir=tmp_path / "s"), {})
    assert comp.pipeline.mode == ExecutionMode.DISABLED
    with pytest.raises(GateBlockedError, match="MODE_NOT_WRITABLE"):
        comp.execute_approved(
            "prop_missing",
            expected_binding_hash="x" * 64,
            now=NOW,
            current_equity=EQUITY,
            available_cash=CASH,
        )


def test_trading_keys_are_refused(tmp_path: Path) -> None:
    from indodax_lab.runtimes.production.write_composer import (
        ProductionWriteConfig,
        compose_fake_production,
    )

    cfg = ProductionWriteConfig(state_dir=tmp_path / "s")
    with pytest.raises(ValueError, match="TRADING_CREDENTIALS_PRESENT"):
        compose_fake_production(cfg, {"INDODAX_API_KEY": "live-key"})
    with pytest.raises(ValueError, match="TRADING_CREDENTIALS_PRESENT"):
        compose_fake_production(cfg, {"INDODAX_SECRET_KEY": "live-secret"})


def test_research_namespace_cannot_resolve_production_write(tmp_path: Path) -> None:
    from indodax_lab.runtimes.production.write_composer import (
        ProductionWriteConfig,
        resolve_production_write,
    )

    cfg = ProductionWriteConfig(state_dir=tmp_path / "s", namespace="research")
    with pytest.raises(ValueError, match="PRODUCTION_WRITE_DENIED_FOR_NAMESPACE:research"):
        resolve_production_write(cfg, {})


def test_real_venue_is_forbidden(tmp_path: Path) -> None:
    from indodax_lab.runtimes.production.write_composer import (
        ProductionWriteConfig,
        resolve_production_write,
    )

    cfg = ProductionWriteConfig(state_dir=tmp_path / "s", venue="live")
    with pytest.raises(ValueError, match="REAL_VENUE_FORBIDDEN"):
        resolve_production_write(cfg, {})


@pytest.mark.parametrize(
    ("mutate", "reason"),
    [
        ("mode", "MODE_NOT_WRITABLE"),
        ("clock", "CLOCK_UNCERTAIN"),
        ("feed", "FEED_UNHEALTHY"),
        ("recon", "RECON_UNHEALTHY_OR_STALE"),
        ("unknown", "UNRESOLVED_UNKNOWN_ORDERS"),
        ("risk", "RISK_REJECTED"),
    ],
)
def test_prewrite_gate_blocks_each_have_named_reason(mutate: str, reason: str) -> None:
    from indodax_lab.runtimes.production.write_composer import GateBlockedError, PreWriteGate

    kwargs: dict = {
        "mode": ExecutionMode.MANUAL_APPROVAL,
        "clock_ok": True,
        "feed_ok": True,
        "reconciliation_ok": True,
        "unknown_count": 0,
        "risk_ok": True,
    }
    assert PreWriteGate.check(**kwargs) is None
    if mutate == "mode":
        kwargs["mode"] = ExecutionMode.READ_ONLY
    elif mutate == "unknown":
        kwargs["unknown_count"] = 2
    elif mutate == "recon":
        kwargs["reconciliation_ok"] = False
    else:
        kwargs[f"{mutate}_ok"] = False
    with pytest.raises(GateBlockedError) as exc:
        PreWriteGate.check(**kwargs)
    assert exc.value.reason == reason


def _approve_via_bridge(comp, proposal_id: str, user_id: str = "7") -> None:
    comp.bridge.handle_update(
        {
            "callback_query": {
                "id": f"cb-{proposal_id}-{user_id}",
                "from": {"id": int(user_id)},
                "message": {"chat": {"id": 123}, "message_id": 1},
                "data": f"apr:{proposal_id}:a",
            }
        }
    )


def _healthy_report() -> object:
    from indodax_lab.execution.reconciliation import (
        ReconciliationReport,
        ReconciliationStatus,
    )

    return ReconciliationReport(
        status=ReconciliationStatus.HEALTHY,
        evaluated_at=NOW,
        issues=(),
    )


def _book(ask: Decimal = PRICE, ask_qty: str = "1", spread: Decimal = Decimal("100000")):
    """Deep, tight, fresh book around PRICE (J6-7 v1.2 eligible by default)."""
    from indodax_lab.risk.liquidity_gate import BookLevel, OrderBookSnapshot

    return OrderBookSnapshot(
        pair=PAIR,
        asks=(BookLevel(price=ask, qty=Decimal(ask_qty)),),
        bids=(BookLevel(price=ask - spread, qty=Decimal("1")),),
        venue_ts=NOW,
        received_at=NOW,
    )


def _market() -> dict:
    return {"order_book": _book(), "bar_available_at": NOW}


def test_end_to_end_fake_agent_to_reconciled_fill(tmp_path: Path) -> None:
    comp = _compose(tmp_path)
    assert comp.pipeline.mode == ExecutionMode.MANUAL_APPROVAL

    emitted = comp.emitter.emit(
        [_intent()], agent_kind="TA", rationale=["fake signal"], reference_price=PRICE
    )
    assert len(emitted.proposals) == 1
    proposal = emitted.proposals[0]
    binding = approval_binding_hash(proposal)

    _approve_via_bridge(comp, proposal.proposal_id)
    assert comp.approval_store.get(proposal.proposal_id).status == ProposalStatus.APPROVED

    receipt = comp.execute_approved(
        proposal.proposal_id,
        expected_binding_hash=binding,
        now=NOW,
        current_equity=EQUITY,
        available_cash=CASH,
        reconciliation_report=_healthy_report(),
        **_market(),
    )
    assert receipt.reconciled is True
    assert receipt.order_state in (OmsOrderState.ACKNOWLEDGED, OmsOrderState.FILLED)
    # Single financial effect: exactly one settlement tx and one venue order.
    assert comp.settlement.count_transactions() == 1
    assert len(comp.venue.orders_by_client_id) == 1


def test_kill_at_each_boundary_then_retry_has_single_financial_effect(tmp_path: Path) -> None:
    from indodax_lab.execution.oms import OmsStateMachine
    from indodax_lab.runtimes.production.write_composer import (
        AtomicSettlement,
        KillArmedError,
    )

    settlement = AtomicSettlement(tmp_path / "settle.sqlite3")
    order = OmsStateMachine.create(
        internal_order_id="ord_kill",
        client_order_id="cl_kill",
        pair=PAIR,
        side=OrderSide.BUY,
        desired_qty=QTY,
        limit_price=PRICE,
        created_at=NOW,
    )
    for point in ("BEFORE_LEDGER", "BEFORE_OMS", "BEFORE_AUDIT", "BEFORE_COMMIT"):
        with pytest.raises(KillArmedError):
            settlement.settle("tx-kill", order, QTY, PRICE, kill={point}, decided_by="telegram:7")
        assert settlement.count_transactions() == 0
    receipt = settlement.settle("tx-kill", order, QTY, PRICE, decided_by="telegram:7")
    assert receipt.duplicate is False
    # Retry is idempotent: still exactly one financial effect.
    again = settlement.settle("tx-kill", order, QTY, PRICE, decided_by="telegram:7")
    assert again.duplicate is True
    assert settlement.count_transactions() == 1
    assert settlement.count_postings("tx-kill") == 2


def test_execute_retry_after_kill_keeps_single_venue_order(tmp_path: Path) -> None:
    from indodax_lab.runtimes.production.write_composer import KillArmedError

    comp = _compose(tmp_path)
    emitted = comp.emitter.emit(
        [_intent()], agent_kind="TA", rationale=["fake signal"], reference_price=PRICE
    )
    proposal = emitted.proposals[0]
    binding = approval_binding_hash(proposal)
    _approve_via_bridge(comp, proposal.proposal_id)

    comp.settlement.arm_kill({"BEFORE_COMMIT"})
    with pytest.raises(KillArmedError):
        comp.execute_approved(
            proposal.proposal_id,
            expected_binding_hash=binding,
            now=NOW,
            current_equity=EQUITY,
            available_cash=CASH,
            reconciliation_report=_healthy_report(),
            **_market(),
        )
    comp.settlement.disarm_kill()
    receipt = comp.execute_approved(
        proposal.proposal_id,
        expected_binding_hash=binding,
        now=NOW,
        current_equity=EQUITY,
        available_cash=CASH,
        reconciliation_report=_healthy_report(),
        **_market(),
    )
    assert receipt.reconciled is True
    assert len(comp.venue.orders_by_client_id) == 1
    assert comp.settlement.count_transactions() == 1


def test_hash_binding_tamper_blocks_execution(tmp_path: Path) -> None:
    from indodax_lab.runtimes.production.write_composer import BindingMismatchError

    comp = _compose(tmp_path)
    emitted = comp.emitter.emit(
        [_intent()], agent_kind="TA", rationale=["fake signal"], reference_price=PRICE
    )
    proposal = emitted.proposals[0]
    _approve_via_bridge(comp, proposal.proposal_id)
    with pytest.raises(BindingMismatchError, match="BINDING_MISMATCH"):
        comp.execute_approved(
            proposal.proposal_id,
            expected_binding_hash="0" * 64,
            now=NOW,
            current_equity=EQUITY,
            available_cash=CASH,
            reconciliation_report=_healthy_report(),
        )


def test_telegram_first_decision_wins_and_delivery_failure_never_decides(
    tmp_path: Path,
) -> None:
    from indodax_lab.runtimes.production.write_composer import FakeApprovalTransport

    comp = _compose(tmp_path)
    emitted = comp.emitter.emit(
        [_intent()], agent_kind="TA", rationale=["fake signal"], reference_price=PRICE
    )
    proposal = emitted.proposals[0]
    pid = proposal.proposal_id

    _approve_via_bridge(comp, pid, user_id="7")
    assert comp.approval_store.get(pid).status == ProposalStatus.APPROVED
    # Second (reject) decision from another operator changes nothing.
    comp.bridge.handle_update(
        {
            "callback_query": {
                "id": "cb-second",
                "from": {"id": 7},
                "message": {"chat": {"id": 123}, "message_id": 1},
                "data": f"apr:{pid}:r",
            }
        }
    )
    assert comp.approval_store.get(pid).status == ProposalStatus.APPROVED

    # Delivery failure: nothing marked sent, proposal stays PENDING, no decision taken.
    failing_store = ManualApprovalStore()
    failing_transport = FakeApprovalTransport(fail_sends=True)
    failing_bridge = ApprovalTelegramBridge(
        failing_store,
        failing_transport,
        allowed_chat_ids=("123",),
        allowed_user_ids=("7",),
    )
    moved = failing_store.propose(emitted.proposals[0].order, at=NOW, ttl_seconds=600)
    assert failing_bridge.notify_pending() == []
    assert failing_store.get(moved.proposal_id).status == ProposalStatus.PENDING
    assert failing_transport.sent == []


def test_composer_imports_fake_venue_only() -> None:
    import ast

    tree = ast.parse(
        Path("src/indodax_lab/runtimes/production/write_composer.py").read_text(
            encoding="utf-8"
        )
    )
    imported = {
        node.names[0].name for node in ast.walk(tree) if isinstance(node, ast.Import)
    }
    imported |= {
        f"{node.module}.{alias.name}"
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
        for alias in node.names
    }
    assert not any("indodax_trading" in name for name in imported)
    assert any("fake_venue" in name for name in imported)


def test_settlement_rejects_non_positive_fill(tmp_path: Path) -> None:
    from indodax_lab.execution.oms import OmsStateMachine
    from indodax_lab.runtimes.production.write_composer import AtomicSettlement

    settlement = AtomicSettlement(tmp_path / "settle.sqlite3")
    order = OmsStateMachine.create(
        internal_order_id="ord_bad",
        client_order_id="cl_bad",
        pair=PAIR,
        side=OrderSide.BUY,
        desired_qty=QTY,
        limit_price=PRICE,
        created_at=NOW,
    )
    with pytest.raises(ValueError, match="NON_POSITIVE_FILL"):
        settlement.settle("tx-bad", order, Decimal("0"), PRICE, decided_by="telegram:7")


@pytest.mark.parametrize(
    ("market", "reason"),
    [
        ({"order_book": None, "bar_available_at": NOW}, "LIQUIDITY_INELIGIBLE:BOOK_UNAVAILABLE"),
        (
            {"order_book": _book(ask_qty="0.05"), "bar_available_at": NOW},
            "LIQUIDITY_INELIGIBLE:DEPTH_TOO_LOW",
        ),
        (
            {"order_book": _book(), "bar_available_at": None},
            "LIQUIDITY_INELIGIBLE:BAR_STALE",
        ),
        (
            {"order_book": _book(ask=PRICE * Decimal("1.005")), "bar_available_at": NOW},
            "ENTRY_PRICE_DRIFT",
        ),
    ],
)
def test_entry_market_gates_block_before_venue(
    tmp_path: Path, market: dict, reason: str
) -> None:
    """J6-5/J6-7 v1.2: liquidity and submit-price drift gate BUY entries."""
    from indodax_lab.runtimes.production.write_composer import GateBlockedError

    comp = _compose(tmp_path)
    emitted = comp.emitter.emit(
        [_intent()], agent_kind="TA", rationale=["fake signal"], reference_price=PRICE
    )
    proposal = emitted.proposals[0]
    _approve_via_bridge(comp, proposal.proposal_id)
    with pytest.raises(GateBlockedError) as exc:
        comp.execute_approved(
            proposal.proposal_id,
            expected_binding_hash=approval_binding_hash(proposal),
            now=NOW,
            current_equity=EQUITY,
            available_cash=CASH,
            reconciliation_report=_healthy_report(),
            **market,
        )
    assert exc.value.reason.startswith(reason)
    assert len(comp.venue.orders_by_client_id) == 0
    assert comp.settlement.count_transactions() == 0
