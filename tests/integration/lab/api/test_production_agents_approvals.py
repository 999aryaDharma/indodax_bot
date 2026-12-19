"""Production Main: agent listing and the manual-approval inbox (dashboard channel)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from adoption_support import OPERATOR, VIEWER, FakeVenue
from fastapi.testclient import TestClient

from indodax_lab.api.app import create_app
from indodax_lab.backtest.costs import OrderSide
from indodax_lab.control.approval import (
    ManualApprovalStore,
    ProposalStatus,
    TradePlan,
    approval_binding_hash,
)
from indodax_lab.control.mode import ExecutionMode
from indodax_lab.control.night_permission import NightPermissionStore, night_view
from indodax_lab.execution.oms import OmsStateMachine
from indodax_lab.portfolio.adoption import AdoptionStore
from indodax_lab.portfolio.lifecycle import StrategyLifecycleManager

AGENTS = "/api/v1/production/agents"
APPROVALS = "/api/v1/production/approvals"
DECIDE = "/api/v1/production/commands/approvals/decide"


def _order(ident: str = "o1", side=OrderSide.BUY, pair="btc_idr"):
    return OmsStateMachine.create(
        internal_order_id=ident,
        client_order_id=f"c-{ident}",
        pair=pair,
        side=side,
        desired_qty=Decimal("0.01"),
        limit_price=Decimal("1000000000"),
        created_at=datetime.now(UTC),
    )


def _plan(strategy_id="s-breakout", kind="TA+ML") -> TradePlan:
    return TradePlan(
        strategy_id=strategy_id,
        agent_kind=kind,
        entry_price=Decimal("1000000000"),
        stop_loss=Decimal("980000000"),
        take_profit=Decimal("1040000000"),
        rationale=("Breakout above 4h range",),
        signal_at=datetime.now(UTC),
    )


class _Mode:
    def __init__(self, mode: str = "MANUAL_APPROVAL") -> None:
        self.mode = mode

    def get_effective_mode(self):
        return ExecutionMode(self.mode)

    def get_requested_mode(self):
        return ExecutionMode(self.mode)


def _client(
    tmp_path: Path,
    *,
    approvals=None,
    lifecycle=None,
    adoption=None,
    principal=OPERATOR,
    mode="MANUAL_APPROVAL",
    **extra,
):
    app = create_app(
        production_namespace="production_main",
        production_state_root=tmp_path,
        venue_account_source=FakeVenue(),
        enable_commands=True,
        approval_store=approvals,
        lifecycle_manager=lifecycle,
        adoption_store=adoption,
        mode_store=_Mode(mode) if mode else None,
        **extra,
    )
    app.state.principal_resolver = lambda request: principal
    return TestClient(app)


def _body(proposal, request_id="d-1", decision="APPROVE", **extra):
    return {
        "request_id": request_id,
        "reason": "Reviewed plan and risk",
        "expected_revision": 1,
        "proposal_id": proposal.proposal_id,
        "decision": decision,
        "proposal_hash": approval_binding_hash(proposal),
        **extra,
    }


# ---- approvals read -----------------------------------------------------------------------


def test_approvals_are_unavailable_without_a_store(tmp_path: Path) -> None:
    body = _client(tmp_path).get(APPROVALS).json()
    assert body["status"] == "UNAVAILABLE"
    assert body["data"]["evidence"]["reason"] == "APPROVAL_AUTHORITY_UNAVAILABLE"
    assert body["data"]["pending"] == []


def test_pending_proposal_exposes_plan_risk_and_expiry(tmp_path: Path) -> None:
    store = ManualApprovalStore()
    proposal = store.propose(_order(), at=datetime.now(UTC), plan=_plan(), ttl_seconds=600)
    data = _client(tmp_path, approvals=store).get(APPROVALS).json()["data"]

    assert data["evidence"]["status"] == "AVAILABLE"
    [item] = data["pending"]
    assert item["proposal_id"] == proposal.proposal_id
    assert item["pair"] == "btc_idr" and item["side"] == "buy"
    assert item["strategy_id"] == "s-breakout" and item["agent_kind"] == "TA+ML"
    assert Decimal(item["stop_loss"]) == Decimal("980000000")
    assert Decimal(item["take_profit"]) == Decimal("1040000000")
    assert Decimal(item["risk_amount"]) == Decimal("200000")
    assert Decimal(item["reward_risk"]) == Decimal("2")
    assert Decimal(item["stop_distance_pct"]) == Decimal("-2")
    assert Decimal(item["target_distance_pct"]) == Decimal("4")
    assert item["plan_available"] is True
    assert item["proposal_hash"] == approval_binding_hash(proposal)
    assert item["rationale"] == ["Breakout above 4h range"]


def test_a_proposal_without_a_plan_reports_unavailable_fields_not_zeros(tmp_path: Path) -> None:
    store = ManualApprovalStore()
    store.propose(_order(), at=datetime.now(UTC))
    [item] = _client(tmp_path, approvals=store).get(APPROVALS).json()["data"]["pending"]
    assert item["plan_available"] is False
    for field in ("stop_loss", "take_profit", "risk_amount", "reward_risk", "strategy_id"):
        assert item[field] is None, field


def test_expired_proposals_are_listed_as_expired_not_pending(tmp_path: Path) -> None:
    store = ManualApprovalStore()
    past = datetime.now(UTC) - timedelta(hours=1)
    store.propose(_order(), at=past, plan=_plan(), ttl_seconds=60)
    data = _client(tmp_path, approvals=store).get(APPROVALS).json()["data"]
    assert data["pending"] == []
    assert [i["status"] for i in data["recent"]] == ["EXPIRED"]


def test_binding_hash_changes_when_the_plan_changes() -> None:
    store = ManualApprovalStore()
    a = store.propose(_order("a"), at=datetime.now(UTC), plan=_plan())
    wider = _plan().model_copy(update={"stop_loss": Decimal("970000000")})
    b = a.model_copy(update={"plan": wider})
    assert approval_binding_hash(a) != approval_binding_hash(b)


# ---- decide -------------------------------------------------------------------------------


def test_approve_records_the_decision_and_audits_the_actor(tmp_path: Path) -> None:
    store = ManualApprovalStore()
    proposal = store.propose(_order(), at=datetime.now(UTC), plan=_plan(), ttl_seconds=600)
    client = _client(tmp_path, approvals=store)

    receipt = client.post(DECIDE, json=_body(proposal)).json()

    assert receipt["status"] == "APPLIED", receipt
    decided = store.get(proposal.proposal_id)
    assert decided.status == ProposalStatus.APPROVED
    assert decided.decided_by == "dashboard:operator-1"
    assert receipt["audit_event_id"]
    assert client.get(APPROVALS).json()["data"]["pending"] == []


def test_signed_stores_are_approved_with_a_bound_token(tmp_path: Path) -> None:
    store = ManualApprovalStore(signing_secret=b"s3cret")
    proposal = store.propose(_order(), at=datetime.now(UTC), plan=_plan(), ttl_seconds=600)
    receipt = _client(tmp_path, approvals=store).post(DECIDE, json=_body(proposal)).json()
    assert receipt["status"] == "APPLIED", receipt
    assert store.get(proposal.proposal_id).approval_token


def test_reject_records_a_rejection(tmp_path: Path) -> None:
    store = ManualApprovalStore()
    proposal = store.propose(_order(), at=datetime.now(UTC), plan=_plan(), ttl_seconds=600)
    receipt = (
        _client(tmp_path, approvals=store)
        .post(DECIDE, json=_body(proposal, decision="REJECT"))
        .json()
    )
    assert receipt["status"] == "REJECTED"
    assert store.get(proposal.proposal_id).status == ProposalStatus.REJECTED


def test_approval_must_bind_the_exact_reviewed_plan(tmp_path: Path) -> None:
    store = ManualApprovalStore()
    proposal = store.propose(_order(), at=datetime.now(UTC), plan=_plan(), ttl_seconds=600)
    client = _client(tmp_path, approvals=store)

    missing = client.post(DECIDE, json={**_body(proposal), "proposal_hash": None})
    wrong = client.post(DECIDE, json={**_body(proposal, "d-2"), "proposal_hash": "0" * 64})

    assert missing.status_code == 422 or missing.status_code == 409
    assert wrong.status_code == 409
    assert wrong.json()["detail"]["code"] == "PROPOSAL_MUTATED"
    assert store.get(proposal.proposal_id).status == ProposalStatus.PENDING


def test_a_second_decision_is_blocked_because_the_first_one_wins(tmp_path: Path) -> None:
    store = ManualApprovalStore()
    proposal = store.propose(_order(), at=datetime.now(UTC), plan=_plan(), ttl_seconds=600)
    client = _client(tmp_path, approvals=store)
    client.post(DECIDE, json=_body(proposal))

    second = client.post(DECIDE, json=_body(proposal, "d-2", decision="REJECT")).json()

    assert second["status"] == "BLOCKED"
    assert "PROPOSAL_NOT_PENDING" in second["validation_issues"]
    assert store.get(proposal.proposal_id).status == ProposalStatus.APPROVED


def test_an_expired_proposal_cannot_be_approved(tmp_path: Path) -> None:
    store = ManualApprovalStore()
    proposal = store.propose(
        _order(), at=datetime.now(UTC) - timedelta(hours=1), plan=_plan(), ttl_seconds=60
    )
    receipt = _client(tmp_path, approvals=store).post(DECIDE, json=_body(proposal)).json()
    assert receipt["status"] == "BLOCKED"
    assert "PROPOSAL_EXPIRED" in receipt["validation_issues"]


def test_same_request_id_is_idempotent_and_conflicts_are_rejected(tmp_path: Path) -> None:
    store = ManualApprovalStore()
    proposal = store.propose(_order(), at=datetime.now(UTC), plan=_plan(), ttl_seconds=600)
    client = _client(tmp_path, approvals=store)
    first = client.post(DECIDE, json=_body(proposal)).json()
    again = client.post(DECIDE, json=_body(proposal)).json()
    conflict = client.post(DECIDE, json=_body(proposal, decision="REJECT"))

    assert again == first
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "CONFLICTING_IDEMPOTENCY_PAYLOAD"


def test_unknown_proposal_is_404_and_viewers_cannot_decide(tmp_path: Path) -> None:
    store = ManualApprovalStore()
    proposal = store.propose(_order(), at=datetime.now(UTC), plan=_plan(), ttl_seconds=600)
    ghost = proposal.model_copy(update={"proposal_id": "prop_missing"})
    assert (
        _client(tmp_path, approvals=store).post(DECIDE, json=_body(ghost)).status_code == 404
    )
    viewer = _client(tmp_path, approvals=store, principal=VIEWER)
    assert viewer.post(DECIDE, json=_body(proposal, "d-9")).status_code in {401, 403}
    assert viewer.get(APPROVALS).status_code == 200
    assert store.get(proposal.proposal_id).status == ProposalStatus.PENDING


def test_a_buy_cannot_be_approved_while_entries_are_paused(tmp_path: Path) -> None:
    store = ManualApprovalStore()
    proposal = store.propose(_order(), at=datetime.now(UTC), plan=_plan(), ttl_seconds=600)
    client = _client(tmp_path, approvals=store)
    client.post(
        "/api/v1/production/commands/pause-entry",
        json={"request_id": "p", "reason": "pause", "expected_revision": 1},
    )
    receipt = client.post(DECIDE, json={**_body(proposal), "expected_revision": 2}).json()
    assert receipt["status"] == "BLOCKED"
    assert "ENTRIES_PAUSED" in receipt["validation_issues"]
    assert store.get(proposal.proposal_id).status == ProposalStatus.PENDING


def test_without_a_store_the_decision_is_blocked_not_lost(tmp_path: Path) -> None:
    proposal = ManualApprovalStore().propose(_order(), at=datetime.now(UTC), plan=_plan())
    receipt = _client(tmp_path).post(DECIDE, json=_body(proposal)).json()
    assert receipt["status"] == "BLOCKED"
    assert "APPROVAL_AUTHORITY_UNAVAILABLE" in receipt["validation_issues"]


# ---- agents -------------------------------------------------------------------------------


def test_agents_are_unavailable_without_any_source(tmp_path: Path) -> None:
    body = _client(tmp_path).get(AGENTS).json()
    assert body["status"] == "UNAVAILABLE"
    assert body["data"]["data"] == []


def test_agents_come_from_lifecycle_ownership_with_kind_and_pending_counts(
    tmp_path: Path,
) -> None:
    lifecycle = StrategyLifecycleManager()
    lifecycle.register_strategy("s-breakout", "btc_idr")
    lifecycle.register_strategy("s-meanrev", "eth_idr")
    approvals = ManualApprovalStore()
    approvals.propose(_order(), at=datetime.now(UTC), plan=_plan("s-breakout", "TA+DL"))
    data = _client(tmp_path, lifecycle=lifecycle, approvals=approvals).get(AGENTS).json()["data"]

    assert data["evidence"]["status"] == "AVAILABLE"
    rows = {row["strategy_id"]: row for row in data["data"]}
    assert rows["s-breakout"]["pair"] == "btc_idr"
    assert rows["s-breakout"]["status"] == "ACTIVE"
    assert rows["s-breakout"]["kind"] == "TA+DL"
    assert rows["s-breakout"]["pending_approvals"] == 1
    assert rows["s-meanrev"]["kind"] == "UNKNOWN"
    assert rows["s-meanrev"]["pending_approvals"] == 0


def test_agents_include_the_adopted_quantity_for_their_pair(tmp_path: Path) -> None:
    from adoption_support import accepted_proposal, decide_body, make_client

    lifecycle = StrategyLifecycleManager()
    lifecycle.register_strategy("s1", "btc_idr")
    client, adoption = make_client(tmp_path)
    proposal = accepted_proposal(client)
    assert client.post(
        "/api/v1/production/commands/adoption/decide", json=decide_body(proposal)
    ).json()["status"] == "APPLIED"

    app = create_app(
        production_namespace="production_main",
        production_state_root=tmp_path,
        venue_account_source=FakeVenue(),
        lifecycle_manager=lifecycle,
        adoption_store=AdoptionStore(tmp_path / "adoption.db"),
    )
    app.state.principal_resolver = lambda request: VIEWER
    [row] = TestClient(app).get(AGENTS).json()["data"]["data"]
    assert row["strategy_id"] == "s1" and Decimal(row["owned_qty"]) == Decimal("0.01")


def test_several_agents_may_share_a_pair_when_the_source_reports_them(tmp_path: Path) -> None:
    """The console groups by pair and never hides a second agent; enforcement stays in lifecycle."""
    from indodax_lab.api.contracts.production import AgentsView, AgentView, ResourceEvidence

    now = datetime.now(UTC)
    view = AgentsView(
        evidence=ResourceEvidence(
            status="AVAILABLE",
            source="production.agents",
            source_revision="r1",
            as_of=now,
            source_updated_at=now,
            freshness="FRESH",
        ),
        data=(
            AgentView(strategy_id="a", pair="btc_idr", status="ACTIVE", kind="TA"),
            AgentView(strategy_id="b", pair="btc_idr", status="ACTIVE", kind="TA+ML+DL"),
        ),
    )
    app = create_app(
        production_namespace="production_main",
        production_state_root=tmp_path,
        venue_account_source=FakeVenue(),
        agent_reader=lambda: view,
    )
    app.state.principal_resolver = lambda request: VIEWER
    rows = TestClient(app).get(AGENTS).json()["data"]["data"]
    assert [(r["strategy_id"], r["pair"]) for r in rows] == [("a", "btc_idr"), ("b", "btc_idr")]


def test_an_engaged_kill_switch_blocks_approval_on_the_dashboard(tmp_path: Path) -> None:
    store = ManualApprovalStore()
    proposal = store.propose(_order(), at=datetime.now(UTC), plan=_plan(), ttl_seconds=600)
    client = _client(tmp_path, approvals=store)
    client.app.state.risk_engine = type("R", (), {"is_kill_switch_active": True})()
    receipt = client.post(DECIDE, json=_body(proposal)).json()
    assert receipt["status"] == "BLOCKED"
    assert "KILL_SWITCH_ACTIVE" in receipt["validation_issues"]
    assert store.get(proposal.proposal_id).status == ProposalStatus.PENDING
    rejected = client.post(DECIDE, json=_body(proposal, "d-r", decision="REJECT")).json()
    assert rejected["status"] == "REJECTED"


# ---- review follow-ups: audit before acting, revision fence, audited refusals --------------------


class Sink:
    def __init__(self, fail_on: str | None = None) -> None:
        self.events: list[tuple[str, str]] = []
        self.fail_on = fail_on

    def __call__(self, *, request_id: str, command_type: str, status: str, reason: str) -> None:
        if self.fail_on == status:
            raise RuntimeError("sink down")
        self.events.append((command_type, status))


def _pending(tmp_path: Path, sink=None):
    store = ManualApprovalStore()
    proposal = store.propose(_order(), at=datetime.now(UTC), plan=_plan(), ttl_seconds=600)
    client = _client(tmp_path, approvals=store)
    client.app.state.command_audit_sink = sink
    return client, store, proposal


def test_the_intent_is_audited_before_the_decision_takes_effect(tmp_path: Path) -> None:
    sink = Sink()
    client, store, proposal = _pending(tmp_path, sink)
    receipt = client.post(DECIDE, json={**_body(proposal), "expected_revision": 1}).json()
    assert receipt["status"] == "APPLIED"
    assert sink.events == [("approvals/decide", "INTENT"), ("approvals/decide", "APPLIED")]


def test_a_failing_audit_sink_blocks_the_decision_instead_of_losing_the_trail(
    tmp_path: Path,
) -> None:
    client, store, proposal = _pending(tmp_path, Sink(fail_on="INTENT"))
    response = client.post(DECIDE, json={**_body(proposal), "expected_revision": 1})
    assert response.status_code == 500
    assert response.json()["detail"]["code"] == "COMMAND_AUDIT_FAILURE"
    assert store.get(proposal.proposal_id).status == ProposalStatus.PENDING


def test_a_stale_revision_is_refused_for_decisions(tmp_path: Path) -> None:
    client, store, proposal = _pending(tmp_path)
    response = client.post(DECIDE, json={**_body(proposal), "expected_revision": 99})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "STALE_REVISION"
    assert store.get(proposal.proposal_id).status == ProposalStatus.PENDING


def test_refused_attempts_leave_an_audit_trail(tmp_path: Path) -> None:
    sink = Sink()
    client, _, proposal = _pending(tmp_path, sink)
    client.post(DECIDE, json={**_body(proposal), "expected_revision": 1, "proposal_hash": "0" * 64})
    client.post(DECIDE, json={**_body(proposal, "d-2"), "expected_revision": 99})
    ghost = proposal.model_copy(update={"proposal_id": "prop_missing"})
    client.post(DECIDE, json={**_body(ghost, "d-3"), "expected_revision": 1})
    assert [s for _, s in sink.events] == ["REFUSED", "REFUSED", "REFUSED"]


def test_a_refusal_is_still_returned_when_the_audit_sink_is_down(tmp_path: Path) -> None:
    client, _, proposal = _pending(tmp_path, Sink(fail_on="REFUSED"))
    mutated = {**_body(proposal), "proposal_hash": "0" * 64, "expected_revision": 1}
    response = client.post(DECIDE, json=mutated)
    assert response.status_code == 409


# ---- audit 2026-12-10: approval is not execution --------------------------------------------


def test_approval_is_refused_outside_manual_approval_instead_of_silently_expiring(
    tmp_path: Path,
) -> None:
    for mode in ("RECOVERY", "SHADOW", None):
        store = ManualApprovalStore()
        proposal = store.propose(_order(), at=datetime.now(UTC), plan=_plan(), ttl_seconds=600)
        receipt = _client(tmp_path / str(mode), approvals=store, mode=mode).post(
            DECIDE, json=_body(proposal)
        ).json()
        assert receipt["status"] == "BLOCKED", mode
        expected = "MODE_UNAVAILABLE" if mode is None else "MODE_NOT_MANUAL_APPROVAL"
        assert expected in receipt["validation_issues"], receipt
        assert store.get(proposal.proposal_id).status == ProposalStatus.PENDING


def test_a_declared_local_sandbox_may_approve_in_any_mode(tmp_path: Path) -> None:
    store = ManualApprovalStore()
    proposal = store.propose(_order(), at=datetime.now(UTC), plan=_plan(), ttl_seconds=600)
    client = _client(tmp_path, approvals=store, mode="SHADOW", command_scope="LOCAL_SANDBOX")
    assert client.post(DECIDE, json=_body(proposal)).json()["status"] == "APPLIED"


def _approve(tmp_path: Path, **book) -> tuple[dict, str]:
    import json

    store = ManualApprovalStore()
    proposal = store.propose(_order(), at=datetime.now(UTC), plan=_plan(), ttl_seconds=600)
    if book:
        (tmp_path / "exits.json").write_text(json.dumps(book), encoding="utf-8")
    client = _client(tmp_path, approvals=store)
    assert client.post(DECIDE, json=_body(proposal)).json()["status"] == "APPLIED"
    [item] = client.get(APPROVALS).json()["data"]["recent"]
    return item, proposal.proposal_id


def test_an_approval_without_a_trader_book_reports_unavailable_not_success(
    tmp_path: Path,
) -> None:
    item, _ = _approve(tmp_path)
    assert item["status"] == "APPROVED"
    assert item["execution_state"] == "UNAVAILABLE"
    assert item["execution_reason"] == "TRADER_BOOK_UNAVAILABLE"


def test_a_trader_book_read_that_raises_is_unavailable_not_a_500() -> None:
    from types import SimpleNamespace

    from indodax_lab.api.services.agents_approvals import _trader_book

    def broken() -> object:
        raise OSError("disk gone")

    app = SimpleNamespace(state=SimpleNamespace(
        resolve_production_service=lambda: SimpleNamespace(trader_book=broken)
    ))
    assert _trader_book(app) is None


def test_an_approval_the_trader_refused_shows_blocked_with_the_named_reason(
    tmp_path: Path,
) -> None:
    store = ManualApprovalStore()
    proposal = store.propose(_order(), at=datetime.now(UTC), plan=_plan(), ttl_seconds=600)
    import json

    (tmp_path / "exits.json").write_text(
        json.dumps({"executed": {}, "blocked": {proposal.proposal_id: "ASK_DRIFT"}}),
        encoding="utf-8",
    )
    client = _client(tmp_path, approvals=store)
    client.post(DECIDE, json=_body(proposal))
    [item] = client.get(APPROVALS).json()["data"]["recent"]
    assert (item["execution_state"], item["execution_reason"]) == ("BLOCKED", "ASK_DRIFT")


def test_execution_outcomes_map_to_submitted_filled_and_expired() -> None:
    from indodax_lab.api.services.agents_approvals import execution_outcome

    store = ManualApprovalStore()
    now = datetime.now(UTC)
    p = store.propose(_order(), at=now, plan=_plan(), ttl_seconds=600)
    store.approve(p.proposal_id, operator_id="x", at=now, reason="ok")
    p = store.get(p.proposal_id)
    pid, oid = p.proposal_id, p.order.internal_order_id
    empty: tuple[dict, dict] = ({}, {})
    assert execution_outcome(p, now, ({pid: "ACKNOWLEDGED"}, {}), None) == ("SUBMITTED", None)
    assert execution_outcome(p, now, empty, {oid: "FILLED"}) == ("FILLED", None)
    assert execution_outcome(p, now, empty, {oid: "SUBMITTING"}) == ("SUBMITTING", None)
    assert execution_outcome(p, now, empty, {oid: "ACKNOWLEDGED"}) == ("SUBMITTED", None)
    assert execution_outcome(p, now, empty, {oid: "NEW"}) == ("AWAITING_EXECUTION", None)
    expired_book = ({pid: "EXPIRED_BEFORE_EXECUTION"}, {pid: "LIQUIDITY"})
    assert execution_outcome(p, now, expired_book, None) == ("EXPIRED", "LIQUIDITY")
    later = now + timedelta(hours=1)
    assert execution_outcome(p, later, ({}, {pid: "ENTRIES_PAUSED"}), None) == (
        "EXPIRED", "ENTRIES_PAUSED"
    )
    pending = store.propose(_order("o2"), at=now, plan=_plan(), ttl_seconds=600)
    assert execution_outcome(pending, now, empty, None) == (None, None)


def test_card_carries_fee_estimate_pool_share_exposure_mode_and_drift_ceiling(
    tmp_path: Path,
) -> None:
    store = ManualApprovalStore()
    store.propose(_order(), at=datetime.now(UTC), plan=_plan(), ttl_seconds=600)
    client = _client(
        tmp_path,
        approvals=store,
        estimated_fee_rate=Decimal("0.003"),
        policy_pool_idr=Decimal("500000"),
    )
    [item] = client.get(APPROVALS).json()["data"]["pending"]
    assert Decimal(item["estimated_fees"]) == Decimal("59400")
    assert Decimal(item["risk_with_fees"]) == Decimal("259400")
    assert Decimal(item["notional_pool_pct"]) == Decimal("2000")
    assert Decimal(item["max_entry_price"]) == Decimal("1003000000")
    assert Decimal(item["entry_tolerance_pct"]) == Decimal("0.3")
    assert item["current_mode"] == "MANUAL_APPROVAL"
    assert item["exposure_idr"] is None  # no execution store: unknown, not zero


def test_without_a_fee_rate_or_pool_the_card_shows_nothing_invented(tmp_path: Path) -> None:
    store = ManualApprovalStore()
    store.propose(_order(), at=datetime.now(UTC), plan=_plan(), ttl_seconds=600)
    [item] = _client(tmp_path, approvals=store).get(APPROVALS).json()["data"]["pending"]
    for field in ("estimated_fees", "risk_with_fees", "pool_idr", "notional_pool_pct"):
        assert item[field] is None, field


def test_command_state_reports_the_kill_switch_and_mode_for_the_halt_card(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path, mode="RECOVERY")
    client.app.state.risk_engine = type("R", (), {"is_kill_switch_active": True})()
    data = client.get("/api/v1/production/command-state").json()["data"]
    assert data["kill_switch_active"] is True and data["effective_mode"] == "RECOVERY"
    bare = _client(tmp_path / "b", mode=None).get("/api/v1/production/command-state").json()
    assert bare["data"]["kill_switch_active"] is None and bare["data"]["effective_mode"] is None


# ---- night permission (CR-20261219) -------------------------------------------------------

NIGHT = "/api/v1/production/commands/night-permission"


class _Night:
    def __init__(self, root: Path, refuse: str | None = None) -> None:
        self.store, self.refuse, self.actors = NightPermissionStore(root / "n.json"), refuse, []

    def night_view(self):
        return night_view(self.store, datetime.now(UTC), blocked_reason=self.refuse)

    def set_night(self, active: bool, *, actor: str) -> str | None:
        if active and self.refuse:
            return self.refuse
        self.actors.append(actor)
        now = datetime.now(UTC)
        if active:
            self.store.activate(now, actor)
        else:
            self.store.end(now, "OFF", "OWNER_OFF")
        return None


def _night_body(active: bool, request_id: str, revision: int = 1) -> dict:
    return {"request_id": request_id, "reason": "tonight", "expected_revision": revision,
            "active": active}


def test_the_console_switches_the_night_permission_and_shows_its_limits(tmp_path: Path) -> None:
    client = _client(tmp_path, approvals=ManualApprovalStore())
    assert client.get(APPROVALS).json()["data"]["night_permission"] is None  # no live trader
    night = client.app.state.night_permission = _Night(tmp_path)
    assert client.post(NIGHT, json=_night_body(True, "n-1")).json()["status"] == "APPLIED"
    view = client.get(APPROVALS).json()["data"]["night_permission"]
    assert (view["status"], view["max_entries"], view["max_risk_idr"]) == ("ACTIVE", 2, "8000")
    client.post(NIGHT, json=_night_body(True, "n-1"))  # a replay is answered, not applied again
    assert len(night.actors) == 1 and night.actors[0].startswith("dashboard:")
    # Switching off works even from a page with an old revision.
    assert client.post(NIGHT, json=_night_body(False, "n-2", 99)).json()["status"] == "APPLIED"
    assert client.get(APPROVALS).json()["data"]["night_permission"]["status"] == "OFF"


def test_the_night_permission_is_refused_with_a_reason(tmp_path: Path) -> None:
    client = _client(tmp_path, approvals=ManualApprovalStore())
    missing = client.post(NIGHT, json=_night_body(True, "n-0")).json()
    assert (missing["status"], missing["validation_issues"]) == (
        "BLOCKED", ["NIGHT_PERMISSION_UNAVAILABLE"])
    client.app.state.night_permission = _Night(tmp_path, refuse="KILL_SWITCH")
    blocked = client.post(NIGHT, json=_night_body(True, "n-1")).json()
    assert (blocked["status"], blocked["validation_issues"]) == ("BLOCKED", ["KILL_SWITCH"])
    assert client.post(NIGHT, json=_night_body(True, "n-2", 99)).status_code == 409
    client.app.state.principal_resolver = lambda request: VIEWER
    assert client.post(NIGHT, json=_night_body(True, "n-3")).status_code == 403
