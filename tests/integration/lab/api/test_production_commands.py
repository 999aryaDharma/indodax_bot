"""Integration tests for guarded Production portfolio and lifecycle commands (API-04)."""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient

from indodax_lab.api.app import create_app
from indodax_lab.api.audit import CommandAuditError
from indodax_lab.api.auth import ActorClass, Principal
from indodax_lab.api.capabilities import Capability
from indodax_lab.api.contracts.production import ReconciliationView, ReleaseView, ResourceEvidence
from indodax_lab.control.mode import ExecutionMode
from indodax_lab.execution.indodax_readonly import VenueAccountSnapshot, VenueBalance
from indodax_lab.execution.state_store import ExecutionStateStore
from indodax_lab.portfolio.allocation import (
    AllocationPolicy,
    AllocationStore,
    FloorBreachIntent,
)
from indodax_lab.portfolio.lifecycle import (
    StrategyLifecycleManager,
    StrategyLifecycleStore,
)


class FakeReadOnlyIndodaxClient:
    authority = "production.indodax.account"

    def __init__(self, balances: dict[str, VenueBalance] | None = None):
        self._balances = balances or {
            "idr": VenueBalance("idr", Decimal("1250000"), Decimal("100")),
            "btc": VenueBalance("btc", Decimal("0.05"), Decimal("0")),
        }

    def get_account_snapshot(self):
        return VenueAccountSnapshot(
            server_time=datetime.now(UTC),
            balances=self._balances,
        )


class FakeModeStore:
    def __init__(self, mode: ExecutionMode = ExecutionMode.READ_ONLY, corrupt: bool = False):
        self.mode = mode
        self.corrupt = corrupt
        self.transitions: list[ExecutionMode] = [mode]

    def get_effective_mode(self):
        return self.mode

    def get_requested_mode(self):
        return self.mode

    def verify_journal_integrity(self):
        return not self.corrupt

    def transition_to(self, new_mode: ExecutionMode):
        self.mode = new_mode
        self.transitions.append(new_mode)


class FakeRiskEngine:
    def __init__(self, halted: bool = False, kill_switch: bool = False):
        self._halted = halted
        self.kill_switch_active = kill_switch

    def is_halted(self) -> bool:
        return self._halted

    @property
    def is_kill_switch_active(self) -> bool:
        return self._halted or self.kill_switch_active

    def verify_risk_state_integrity(self) -> bool:
        return True

    def trigger_kill_switch(self) -> None:
        self.kill_switch_active = True
        self._halted = True


class FakeReleaseManager:
    def __init__(
        self,
        status: str = "AVAILABLE",
        verified: bool = True,
        release_id: str = "rel-prod-v1",
    ):
        self.status = status
        self.verified = verified
        self.release_id = release_id


class FakeReconciliationService:
    def __init__(self, healthy: bool = True, mismatch_count: int = 0):
        self.healthy = healthy
        self.mismatch_count = mismatch_count

    def get_latest_report(self):
        return SimpleNamespace(
            healthy=self.healthy,
            mismatch_count=self.mismatch_count,
            discrepancies=() if self.healthy else ("mismatch-1",),
        )

    def view(self):
        return ReconciliationView(
            evidence=sandbox_evidence("production.reconciliation"),
            healthy=self.healthy,
            mismatch_count=self.mismatch_count,
        )


def sandbox_evidence(source):
    now = datetime.now(UTC)
    return ResourceEvidence(
        status="AVAILABLE",
        source=source,
        source_revision="sandbox-1",
        as_of=now,
        source_updated_at=now,
        freshness="FRESH",
    )


def make_client(
    principal: Principal | None = None,
    tmp_path: Path | None = None,
    audit_sink: Any = None,
    mode_store: Any = None,
    risk_engine: Any = None,
    release_manager: Any = None,
    reconciliation_service: Any = None,
    lifecycle_manager: Any = None,
    allocation_store: Any = None,
    adoption_store: Any = None,
    execution_store: Any = None,
) -> TestClient:
    state_root = tmp_path or Path(Path.cwd().anchor) / "var" / "lib" / "indodax"
    app = create_app(
        production_namespace="production_main",
        production_state_root=state_root,
        venue_account_source=FakeReadOnlyIndodaxClient(),
        mode_store=mode_store or FakeModeStore(),
        risk_engine=risk_engine or FakeRiskEngine(),
        execution_store=execution_store,
        release_reader=(
            lambda: ReleaseView(
                evidence=sandbox_evidence("production.release_registry"),
                status=release_manager.status,
                verified=release_manager.verified,
                release_id=release_manager.release_id,
            )
        )
        if release_manager is not None
        else None,
        reconciliation_reader=(
            reconciliation_service.view if reconciliation_service is not None else None
        ),
        enable_commands=True,
        allocation_store=allocation_store,
        adoption_store=adoption_store,
        lifecycle_manager=lifecycle_manager,
        release_manager=release_manager,
        reconciliation_service=reconciliation_service,
        command_audit_sink=audit_sink,
    )
    if principal is not None:
        app.state.principal_resolver = lambda request: principal
    return TestClient(app)


def test_api_04_0():
    """API-04-AC0: Research actor and read-only viewer cannot invoke Production commands."""
    research_principal = Principal(
        subject="researcher-1",
        actor_class=ActorClass.RESEARCH,
        capabilities=frozenset({Capability.RESEARCH_READ, Capability.PRODUCTION_CONTROL}),
    )
    read_only_principal = Principal(
        subject="viewer-1",
        actor_class=ActorClass.OPERATOR,
        capabilities=frozenset({Capability.PRODUCTION_READ}),
    )
    anonymous_client = make_client(None)
    research_client = make_client(research_principal)
    viewer_client = make_client(read_only_principal)

    cmd_payload = {
        "request_id": "req-001",
        "reason": "Test pause",
        "expected_revision": 1,
    }

    # Anonymous -> 403
    resp_anon = anonymous_client.post(
        "/api/v1/production/commands/pause-entry", json=cmd_payload
    )
    assert resp_anon.status_code == 403

    # Research actor -> 403
    resp_research = research_client.post(
        "/api/v1/production/commands/pause-entry", json=cmd_payload
    )
    assert resp_research.status_code == 403

    # Read-only viewer -> 403
    resp_viewer = viewer_client.post(
        "/api/v1/production/commands/pause-entry", json=cmd_payload
    )
    assert resp_viewer.status_code == 403


def test_api_04_1(tmp_path: Path):
    """API-04-AC1: Stale revision or changed proposal rejects approval."""
    operator = Principal(
        subject="operator-1",
        actor_class=ActorClass.OPERATOR,
        capabilities=frozenset({Capability.PRODUCTION_CONTROL, Capability.PRODUCTION_READ}),
    )
    client = make_client(operator, tmp_path=tmp_path)

    # 1. Create an allocation proposal at revision 1
    prop_resp = client.post(
        "/api/v1/production/commands/allocation/propose",
        json={
            "request_id": "req-prop-01",
            "reason": "Propose initial allocation",
            "expected_revision": 1,
            "purpose": "ALLOCATION_UPDATE",
            "policy_draft": {
                "max_risk_per_trade": "0.01",
                "max_daily_loss": "0.05",
                "absolute_drawdown_allowance": "100000",
                "capital_ceiling": "1000000",
            },
        },
    )
    assert prop_resp.status_code == 200
    prop_data = prop_resp.json()["data"]
    proposal_id = prop_data["proposal_id"]
    proposal_hash = prop_data["proposal_hash"]

    # 2. Reject approval if expected_revision does not match (stale revision)
    stale_resp = client.post(
        "/api/v1/production/commands/allocation/decide",
        json={
            "request_id": "req-decide-stale",
            "reason": "Approve proposal with stale revision",
            "expected_revision": 99,  # Mismatch
            "proposal_id": proposal_id,
            "decision": "APPROVE",
            "proposal_hash": proposal_hash,
        },
    )
    assert stale_resp.status_code == 409
    assert stale_resp.json()["detail"]["code"] == "STALE_REVISION"

    # 3. Reject approval if proposal hash has changed (changed proposal bytes)
    mutated_resp = client.post(
        "/api/v1/production/commands/allocation/decide",
        json={
            "request_id": "req-decide-mutated",
            "reason": "Approve proposal with altered hash",
            "expected_revision": 1,
            "proposal_id": proposal_id,
            "decision": "APPROVE",
            "proposal_hash": "corrupted-hash-bytes",
        },
    )
    assert mutated_resp.status_code == 409
    assert mutated_resp.json()["detail"]["code"] == "PROPOSAL_MUTATED"


def test_api_04_2(tmp_path: Path):
    """API-04-AC2: Duplicate identical request returns same receipt; conflicting rejects."""
    operator = Principal(
        subject="operator-1",
        actor_class=ActorClass.OPERATOR,
        capabilities=frozenset({Capability.PRODUCTION_CONTROL}),
    )
    client = make_client(operator, tmp_path=tmp_path)

    payload_a = {
        "request_id": "req-idempotent-01",
        "reason": "Pause entry operations",
        "expected_revision": 1,
    }
    payload_conflicting = {
        "request_id": "req-idempotent-01",
        "reason": "Conflicting reason for same request id",
        "expected_revision": 1,
    }

    # First attempt: succeeds
    resp1 = client.post("/api/v1/production/commands/pause-entry", json=payload_a)
    assert resp1.status_code == 200
    receipt1 = resp1.json()

    # Second attempt with identical payload: returns cached receipt
    resp2 = client.post("/api/v1/production/commands/pause-entry", json=payload_a)
    assert resp2.status_code == 200
    receipt2 = resp2.json()
    assert receipt1 == receipt2

    # Third attempt with conflicting payload: strictly rejected with 409
    resp_conflict = client.post("/api/v1/production/commands/pause-entry", json=payload_conflicting)
    assert resp_conflict.status_code == 409
    assert resp_conflict.json()["detail"]["code"] == "CONFLICTING_IDEMPOTENCY_PAYLOAD"


def test_api_04_3(tmp_path: Path):
    """API-04-AC3: Command audit failure cannot acknowledge successful mutation."""
    operator = Principal(
        subject="operator-1",
        actor_class=ActorClass.OPERATOR,
        capabilities=frozenset({Capability.PRODUCTION_CONTROL}),
    )

    def failing_audit_sink(**kwargs):
        raise CommandAuditError("DISK_FULL_AUDIT_WRITE_FAILED")

    client = make_client(operator, tmp_path=tmp_path, audit_sink=failing_audit_sink)

    resp = client.post(
        "/api/v1/production/commands/pause-entry",
        json={
            "request_id": "req-audit-fail-01",
            "reason": "Testing audit failure guard",
            "expected_revision": 1,
        },
    )
    # Fail-closed: Cannot return 200 / ACK; must return 500 error
    assert resp.status_code == 500
    assert resp.json()["detail"]["code"] == "COMMAND_AUDIT_FAILURE"


def test_api_04_4(tmp_path: Path):
    """API-04-AC4: Resume revalidates recovery risk release and reconciliation gates."""
    operator = Principal(
        subject="operator-1",
        actor_class=ActorClass.OPERATOR,
        capabilities=frozenset({Capability.PRODUCTION_CONTROL}),
    )

    # Subcase 1: Recovery journal corrupt -> rejected
    corrupt_mode_store = FakeModeStore(corrupt=True)
    c1 = make_client(operator, tmp_path=tmp_path, mode_store=corrupt_mode_store)
    r1 = c1.post(
        "/api/v1/production/commands/resume",
        json={"request_id": "req-res-1", "reason": "Resume", "expected_revision": 1},
    )
    assert r1.status_code == 409
    assert "RECOVERY_GATE_FAILED" in r1.json()["detail"]["failed_gates"]

    # Subcase 2: Risk engine halted -> rejected
    halted_risk = FakeRiskEngine(halted=True)
    c2 = make_client(operator, tmp_path=tmp_path, risk_engine=halted_risk)
    r2 = c2.post(
        "/api/v1/production/commands/resume",
        json={"request_id": "req-res-2", "reason": "Resume", "expected_revision": 1},
    )
    assert r2.status_code == 409
    assert "RISK_GATE_FAILED" in r2.json()["detail"]["failed_gates"]

    # Subcase 3: Release unverified -> rejected
    unverified_rel = FakeReleaseManager(verified=False)
    c3 = make_client(operator, tmp_path=tmp_path, release_manager=unverified_rel)
    r3 = c3.post(
        "/api/v1/production/commands/resume",
        json={"request_id": "req-res-3", "reason": "Resume", "expected_revision": 1},
    )
    assert r3.status_code == 409
    assert "RELEASE_GATE_FAILED" in r3.json()["detail"]["failed_gates"]

    # Subcase 4: Reconciliation unhealthy -> rejected
    unhealthy_recon = FakeReconciliationService(healthy=False, mismatch_count=2)
    c4 = make_client(operator, tmp_path=tmp_path, reconciliation_service=unhealthy_recon)
    r4 = c4.post(
        "/api/v1/production/commands/resume",
        json={"request_id": "req-res-4", "reason": "Resume", "expected_revision": 1},
    )
    assert r4.status_code == 409
    assert "RECONCILIATION_GATE_FAILED" in r4.json()["detail"]["failed_gates"]

    # Subcase 5: Operational checks alone lack canonical floor/daily valuation.
    healthy_recon = FakeReconciliationService(healthy=True, mismatch_count=0)
    clean_mode_store = FakeModeStore(mode=ExecutionMode.SHADOW, corrupt=False)
    c5 = make_client(
        operator,
        tmp_path=tmp_path,
        mode_store=clean_mode_store,
        risk_engine=FakeRiskEngine(halted=False),
        release_manager=FakeReleaseManager(verified=True),
        reconciliation_service=healthy_recon,
        execution_store=ExecutionStateStore(tmp_path / "resume.db", namespace="production_main"),
    )
    r5 = c5.post(
        "/api/v1/production/commands/resume",
        json={
            "request_id": "req-res-5",
            "reason": "Resume after verified checks",
            "expected_revision": 1,
        },
    )
    assert r5.status_code == 409
    assert "RISK_VALUATION_AUTHORITY_UNAVAILABLE" in r5.json()["detail"]["failed_gates"]


def test_api_04_5():
    """API-04-AC5: No route exposes order withdrawal or model reload authority."""
    client = make_client()
    for route in client.app.routes:
        path = getattr(route, "path", "").lower()
        assert "/withdraw" not in path, f"Forbidden withdraw route found: {path}"
        assert "/reload" not in path, f"Forbidden model reload route found: {path}"
        assert "/direct-promote" not in path, f"Forbidden direct promotion route found: {path}"
        if "/orders" in path:
            methods = getattr(route, "methods", set())
            assert methods <= {"GET", "HEAD"}, f"Non-read methods on order route {path}: {methods}"


def test_api_04_6(tmp_path: Path):
    """API-04-AC6: Proposal flow exposes defaults; unset settings prevent activation."""
    operator = Principal(
        subject="operator-1",
        actor_class=ActorClass.OPERATOR,
        capabilities=frozenset({Capability.PRODUCTION_CONTROL}),
    )
    client = make_client(operator, tmp_path=tmp_path)

    # 1. Propose allocation with unset mandatory risk settings (missing max_risk_per_trade, etc.)
    prop_resp = client.post(
        "/api/v1/production/commands/allocation/propose",
        json={
            "request_id": "req-prop-unset-01",
            "reason": "Propose with missing mandatory fields",
            "expected_revision": 1,
            "purpose": "ALLOCATION_UPDATE",
            "policy_draft": {},  # completely empty draft
        },
    )
    assert prop_resp.status_code == 200
    body = prop_resp.json()
    assert body["status"] == "ACCEPTED"
    data = body["data"]

    # Verify defaults are exposed:
    assert data["defaults"]["absolute_drawdown_allowance"] == "100000"
    assert "adjusted_peak_equity" in data["defaults"]
    assert "active_floor" in data["defaults"]
    assert "distance_to_floor" in data["defaults"]

    # Verify validation issues list missing mandatory settings:
    validation_issues = data["validation_issues"]
    assert any(
        "UNSET_MANDATORY_RISK_SETTING:max_risk_per_trade" in issue for issue in validation_issues
    )
    assert any(
        "UNSET_MANDATORY_RISK_SETTING:capital_ceiling" in issue for issue in validation_issues
    )

    # 2. Attempt to decide/activate invalid proposal -> prevented from activation without mutating
    proposal_id = data["proposal_id"]
    proposal_hash = data["proposal_hash"]

    decide_resp = client.post(
        "/api/v1/production/commands/allocation/decide",
        json={
            "request_id": "req-decide-blocked-01",
            "reason": "Try to activate invalid proposal",
            "expected_revision": 1,
            "proposal_id": proposal_id,
            "decision": "APPROVE",
            "proposal_hash": proposal_hash,
        },
    )
    assert decide_resp.status_code == 200
    decide_body = decide_resp.json()
    assert decide_body["status"] == "BLOCKED"
    assert "MANDATORY_RISK_SETTINGS_UNSET" in decide_body["reason"]


def test_api_04_7(tmp_path: Path):
    """API-04-AC7: Agent parameter changes require release; no exit hot-edits."""
    operator = Principal(
        subject="operator-1",
        actor_class=ActorClass.OPERATOR,
        capabilities=frozenset({Capability.PRODUCTION_CONTROL}),
    )
    client = make_client(operator, tmp_path=tmp_path)

    # 1. Verify no endpoint exists to hot-edit position exits
    hot_exit_resp = client.post(
        "/api/v1/production/commands/positions/exit-edit",
        json={"pair": "btc_idr", "stop_loss": "500000000"},
    )
    assert hot_exit_resp.status_code in (404, 405)

    # 2. Verify no endpoint exists to hot-edit agent parameters
    hot_param_resp = client.post(
        "/api/v1/production/commands/agents/parameter-edit",
        json={"strategy_id": "strat-1", "parameters": {"rsi_period": 14}},
    )
    assert hot_param_resp.status_code in (404, 405)

    # 3. Propose risk widening (increase drawdown allowance without qualification)
    prop_resp = client.post(
        "/api/v1/production/commands/allocation/propose",
        json={
            "request_id": "req-prop-widening",
            "reason": "Attempting unevidenced risk widening",
            "expected_revision": 1,
            "purpose": "ALLOCATION_UPDATE",
            "policy_draft": {
                "max_risk_per_trade": "0.01",
                "max_daily_loss": "0.05",
                "absolute_drawdown_allowance": "500000",  # 5x higher than standard 100,000
                "capital_ceiling": "1000000",
                "is_qualified": False,  # Missing qualification
            },
        },
    )
    assert prop_resp.status_code == 200
    prop_data = prop_resp.json()["data"]
    assert any("UNQUALIFIED_RISK_WIDENING" in issue for issue in prop_data["validation_issues"])


def test_api_04_8(tmp_path: Path):
    """API-04-AC8: New-period approval binds incident review; retries create one period."""
    db_path = tmp_path / "lifecycle.db"
    store = StrategyLifecycleStore(db_path)
    alloc_store = AllocationStore(tmp_path / "alloc.db")
    alloc_store.activate_policy(
        AllocationPolicy(
            policy_id="policy-01",
            version="1",
            is_qualified=True,
            cash_flow_rule_reviewed=True,
            capital_ceiling=Decimal("1145000"),
        ),
        actor="operator-1",
        reason="Qualified sandbox policy",
        request_id="policy-init",
    )
    mgr = StrategyLifecycleManager(store=store, allocation_store=alloc_store)

    # Setup initial risk period
    prior_period = alloc_store.create_risk_period(
        initial_equity=Decimal("1250000"),
        policy_id="policy-01",
        release_ref=None,
        predecessor_period_id=None,
        actor="operator-1",
        reason="Init",
        request_id="req-init-period",
        revision=1,
        allowance=Decimal("100000"),
    )

    # Record a completed closeout for prior period
    breach = FloorBreachIntent(
        breach_id="breach-01",
        period_id=prior_period.period_id,
        portfolio_revision=1,
        adjusted_peak_equity=Decimal("1250000"),
        active_floor=Decimal("1150000"),
        evaluated_equity=Decimal("1140000"),
        drawdown_amount=Decimal("110000"),
        breached_at_utc=datetime.now(UTC),
        reason="Peak breach",
        status="ACTIVE",
    )
    closeout = mgr.initiate_controlled_closeout(breach)
    mgr.mark_closeout_completed(
        closeout_id=closeout.closeout_id,
        terminal_equity=Decimal("1145000"),
        realized_loss=Decimal("105000"),
        fill_links=(),
        now=datetime.now(UTC),
    )

    operator = Principal(
        subject="operator-1",
        actor_class=ActorClass.OPERATOR,
        capabilities=frozenset({Capability.PRODUCTION_CONTROL}),
    )
    client = make_client(
        operator,
        tmp_path=tmp_path,
        lifecycle_manager=mgr,
        allocation_store=alloc_store,
        release_manager=FakeReleaseManager(release_id="release-qualified-v2"),
        reconciliation_service=FakeReconciliationService(),
        execution_store=ExecutionStateStore(
            tmp_path / "renew.db", namespace="production_main", initial_cash=Decimal("1145000")
        ),
    )

    # 1. Propose NEW_RISK_PERIOD binding incident review ref and qualified release
    prop_resp = client.post(
        "/api/v1/production/commands/allocation/propose",
        json={
            "request_id": "req-prop-period-02",
            "reason": "Renew risk period after incident 2026-09-30",
            "expected_revision": 1,
            "purpose": "NEW_RISK_PERIOD",
            "incident_review_ref": "incident-postmortem-20260930",
            "release_ref": "release-qualified-v2",
            "new_initial_equity": "1145000",
            "policy_draft": {
                "max_risk_per_trade": "4000",
                "max_daily_loss": "15000",
                "absolute_drawdown_allowance": "100000",
                "capital_ceiling": "1145000",
                "is_qualified": True,
            },
        },
    )
    assert prop_resp.status_code == 200
    prop_data = prop_resp.json()["data"]
    proposal_id = prop_data["proposal_id"]
    proposal_hash = prop_data["proposal_hash"]

    # 2. Decide / approve NEW_RISK_PERIOD
    decide_resp1 = client.post(
        "/api/v1/production/commands/allocation/decide",
        json={
            "request_id": "req-decide-period-02",
            "reason": "Approve new period after incident postmortem",
            "expected_revision": 1,
            "proposal_id": proposal_id,
            "decision": "APPROVE",
            "proposal_hash": proposal_hash,
        },
    )
    assert decide_resp1.status_code == 200
    data1 = decide_resp1.json()["data"]
    new_period_id = data1["new_period_id"]
    assert new_period_id.startswith("period-") or new_period_id.startswith("rp_")

    # 3. Identical retry creates at most one period (returns same receipt)
    decide_resp2 = client.post(
        "/api/v1/production/commands/allocation/decide",
        json={
            "request_id": "req-decide-period-02",
            "reason": "Approve new period after incident postmortem",
            "expected_revision": 1,
            "proposal_id": proposal_id,
            "decision": "APPROVE",
            "proposal_hash": proposal_hash,
        },
    )
    assert decide_resp2.status_code == 200
    assert decide_resp2.json()["data"]["new_period_id"] == new_period_id

    # 4. Stale state / changed revision rejects
    decide_resp_stale = client.post(
        "/api/v1/production/commands/allocation/decide",
        json={
            "request_id": "req-decide-period-stale",
            "reason": "Approve new period with stale revision",
            "expected_revision": 0,
            "proposal_id": proposal_id,
            "decision": "APPROVE",
            "proposal_hash": proposal_hash,
        },
    )
    assert decide_resp_stale.status_code == 409
