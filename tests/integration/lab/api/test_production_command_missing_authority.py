"""APP-10: absent authority must never authorize Production state changes."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from time import sleep
from types import SimpleNamespace

import pytest
from test_production_commands import FakeReconciliationService, FakeReleaseManager, make_client

from indodax_lab.api.auth import ActorClass, Principal
from indodax_lab.api.capabilities import Capability
from indodax_lab.api.routers.production_commands import ProductionCommandStore
from indodax_lab.control.mode import DurableModeStore, ExecutionMode
from indodax_lab.execution.state_store import ExecutionStateStore
from indodax_lab.portfolio.allocation import AllocationPolicy, AllocationStore, FloorBreachIntent
from indodax_lab.portfolio.lifecycle import StrategyLifecycleManager, StrategyLifecycleStore
from indodax_lab.risk.engine import RiskEngine


def operator():
    return Principal(
        subject="sandbox-operator",
        actor_class=ActorClass.OPERATOR,
        capabilities=frozenset({Capability.PRODUCTION_CONTROL}),
    )


def canonical_client(tmp_path):
    client = make_client(
        operator(),
        tmp_path=tmp_path,
        mode_store=DurableModeStore(tmp_path / "mode.json", initial_mode=ExecutionMode.SHADOW),
        risk_engine=RiskEngine(),
        release_manager=FakeReleaseManager(release_id="release-sandbox"),
        reconciliation_service=FakeReconciliationService(),
        execution_store=ExecutionStateStore(
            tmp_path / "execution.db", namespace="production_main", initial_cash=Decimal("1145000")
        ),
    )
    client.app.state.command_store = store = ProductionCommandStore()
    store.set_entries_paused(True)
    return client, client.app.state.resolve_production_service(), store


def resume(client):
    return client.post(
        "/api/v1/production/commands/resume",
        json={
            "request_id": "missing-resume",
            "reason": "Sandbox resume",
            "expected_revision": 1,
        },
    )


def assert_preserved(store):
    assert store.is_entries_paused()
    assert store.get_revision() == 1


@pytest.mark.parametrize(
    "authority",
    ["mode_store", "risk_engine", "release_reader", "reconciliation_reader", "execution_store"],
)
def test_resume_missing_authority_preserves_pause_and_revision(tmp_path: Path, authority):
    client, service, store = canonical_client(tmp_path)
    setattr(
        service
        if authority.endswith("reader") or authority == "execution_store"
        else client.app.state,
        authority,
        None,
    )
    response = resume(client)
    assert response.status_code == 409
    assert_preserved(store)


def approve(client, draft=None):
    proposal = client.post(
        "/api/v1/production/commands/allocation/propose",
        json={
            "request_id": "proposal",
            "reason": "Sandbox renewal",
            "expected_revision": 1,
            "purpose": "NEW_RISK_PERIOD",
            "incident_review_ref": "incident-sandbox",
            "release_ref": "release-sandbox",
            "new_initial_equity": "1145000",
            "policy_draft": draft
            or {
                "max_risk_per_trade": "4000",
                "max_daily_loss": "15000",
                "absolute_drawdown_allowance": "100000",
                "capital_ceiling": "1145000",
            },
        },
    ).json()["data"]
    return client.post(
        "/api/v1/production/commands/allocation/decide",
        json={
            "request_id": "renewal",
            "reason": "Sandbox approval",
            "expected_revision": 1,
            "proposal_id": proposal["proposal_id"],
            "proposal_hash": proposal["proposal_hash"],
            "decision": "APPROVE",
        },
    )


def bind_lifecycle(client, tmp_path):
    allocation = AllocationStore(tmp_path / "allocation.db")
    allocation.activate_policy(
        AllocationPolicy(
            policy_id="qualified-actual-policy",
            version="1",
            is_qualified=True,
            cash_flow_rule_reviewed=True,
            capital_ceiling=Decimal("1145000"),
        ),
        actor="sandbox",
        reason="Qualified fixture",
        request_id="policy-init",
    )
    prior = allocation.create_risk_period(
        initial_equity=Decimal("1250000"),
        policy_id="qualified-actual-policy",
        release_ref="prior-release",
        predecessor_period_id=None,
        actor="sandbox",
        reason="Initial fixture",
        request_id="period-init",
        revision=1,
    )
    lifecycle = StrategyLifecycleManager(
        store=StrategyLifecycleStore(tmp_path / "lifecycle.db"),
        allocation_store=allocation,
    )
    breach = FloorBreachIntent(
        breach_id="sandbox-breach",
        period_id=prior.period_id,
        portfolio_revision=1,
        adjusted_peak_equity=Decimal("1250000"),
        active_floor=Decimal("1150000"),
        evaluated_equity=Decimal("1140000"),
        drawdown_amount=Decimal("110000"),
        breached_at_utc=datetime.now(UTC),
        reason="Sandbox breach",
        status="ACTIVE",
    )
    closeout = lifecycle.initiate_controlled_closeout(breach)
    lifecycle.mark_closeout_completed(
        closeout_id=closeout.closeout_id,
        terminal_equity=Decimal("1145000"),
        realized_loss=Decimal("105000"),
        fill_links=(),
        now=datetime.now(UTC),
    )
    client.app.state.lifecycle_manager = lifecycle
    client.app.state.allocation_store = allocation
    return allocation, prior, lifecycle


def test_renewal_without_owners_cannot_manufacture_period(tmp_path: Path):
    client = make_client(operator(), tmp_path=tmp_path)
    client.app.state.command_store = store = ProductionCommandStore()
    store.set_entries_paused(True)
    response = approve(client)
    assert response.status_code == 200
    assert response.json()["status"] == "BLOCKED"
    assert "new_period_id" not in response.json()["data"]
    assert store.get_revision() == 1
    assert store.is_entries_paused()


@pytest.mark.parametrize("command", ["resume", "renewal"])
@pytest.mark.parametrize(
    "problem", ["missing", "malformed", "stale", "future", "naive", "issue", "throwing"]
)
def test_reconciliation_invalid_blocks_without_mutation(tmp_path, command, problem):
    client, service, store = canonical_client(tmp_path)
    allocation, prior, lifecycle = bind_lifecycle(client, tmp_path)
    view = service.reconciliation_reader()
    if problem == "missing":
        view = None
    elif problem == "malformed":
        view = SimpleNamespace(healthy=True)
    elif problem == "stale":
        view = view.model_copy(
            update={
                "evidence": view.evidence.model_copy(
                    update={
                        "source_updated_at": datetime.now(UTC) - timedelta(seconds=121),
                    }
                )
            }
        )
    elif problem == "future":
        view = view.model_copy(
            update={
                "evidence": view.evidence.model_copy(
                    update={
                        "source_updated_at": datetime.now(UTC) + timedelta(seconds=1),
                    }
                )
            }
        )
    elif problem == "naive":
        view = view.model_copy(
            update={
                "evidence": view.evidence.model_copy(
                    update={
                        "source_updated_at": datetime.now(),
                    }
                )
            }
        )
    elif problem == "issue":
        view = view.model_copy(update={"mismatch_count": 1})

    def read_report():
        if problem == "throwing":
            raise RuntimeError("private payload")
        return view

    service.reconciliation_reader = read_report
    response = resume(client) if command == "resume" else approve(client)
    assert response.status_code == (409 if command == "resume" else 200)
    if command == "renewal":
        assert response.json()["status"] == "BLOCKED"
    assert "private payload" not in response.text
    assert_preserved(store)
    assert allocation.get_active_risk_period() == prior
    assert lifecycle.store.get_terminal_period_record(prior.period_id) is None


@pytest.mark.parametrize("command", ["resume", "renewal"])
@pytest.mark.parametrize("problem", ["UNKNOWN", "missing-state", "wrong-namespace", "halted"])
def test_execution_invalid_blocks_even_with_healthy_reconciliation(tmp_path, command, problem):
    client, service, store = canonical_client(tmp_path)
    allocation, prior, lifecycle = bind_lifecycle(client, tmp_path)
    snapshot = service.execution_store.restore(read_only=True)
    if problem in {"UNKNOWN", "missing-state"}:
        snapshot = replace(
            snapshot,
            orders={"sandbox-order": ({"state": "UNKNOWN"} if problem == "UNKNOWN" else {})},
        )
    elif problem == "wrong-namespace":
        snapshot = replace(snapshot, namespace="research")
    else:
        snapshot = replace(snapshot, halted=True)
    service.execution_store = SimpleNamespace(restore=lambda *, read_only: snapshot)
    response = resume(client) if command == "resume" else approve(client)
    assert response.status_code == (409 if command == "resume" else 200)
    if command == "renewal":
        assert response.json()["status"] == "BLOCKED"
    assert_preserved(store)
    assert allocation.get_active_risk_period() == prior
    assert lifecycle.store.get_terminal_period_record(prior.period_id) is None


@pytest.mark.parametrize(
    "problem",
    [
        "positions",
        "orders",
        "reservations",
        "missing-position",
        "allocation-only",
        "unqualified-policy",
        "draft-mismatch",
        "equity-mismatch",
    ],
)
def test_renewal_cannot_bypass_real_state_and_policy(tmp_path, problem):
    client, service, store = canonical_client(tmp_path)
    allocation, prior, lifecycle = bind_lifecycle(client, tmp_path)
    snapshot = service.execution_store.restore(read_only=True)
    draft = None
    if problem == "positions":
        snapshot = replace(
            snapshot,
            positions={
                "btc_idr": {
                    "base_qty": Decimal("0.01"),
                    "cost_basis": Decimal("500000"),
                }
            },
        )
    elif problem == "missing-position":
        snapshot = replace(snapshot, positions={"btc_idr": {}})
    elif problem == "orders":
        snapshot = replace(snapshot, orders={"sandbox-order": {"state": "ACKNOWLEDGED"}})
    elif problem == "reservations":
        snapshot = replace(snapshot, reservations={"sandbox-order": Decimal("10000")})
    elif problem == "allocation-only":
        client.app.state.lifecycle_manager = None
    elif problem == "unqualified-policy":
        allocation.get_active_policy = lambda: AllocationPolicy(
            policy_id=prior.policy_id,
            version="1",
            is_qualified=False,
        )
    elif problem == "equity-mismatch":
        snapshot = replace(snapshot, cash=Decimal("1144999"))
    else:
        draft = {
            "max_risk_per_trade": "5000",
            "max_daily_loss": "15000",
            "absolute_drawdown_allowance": "100000",
            "capital_ceiling": "1145000",
        }
    service.execution_store = SimpleNamespace(restore=lambda *, read_only: snapshot)
    response = approve(client, draft)
    assert response.json()["status"] == "BLOCKED"
    assert_preserved(store)
    assert allocation.get_active_risk_period() == prior
    assert lifecycle.store.get_terminal_period_record(prior.period_id) is None


def test_real_operational_owners_cannot_resume_without_floor_and_daily_authority(tmp_path):
    client, service, store = canonical_client(tmp_path)
    allocation, prior, lifecycle = bind_lifecycle(client, tmp_path)
    response = resume(client)
    assert response.status_code == 409
    assert "RISK_VALUATION_AUTHORITY_UNAVAILABLE" in response.json()["detail"]["failed_gates"]
    assert client.app.state.mode_store.get_effective_mode() == ExecutionMode.SHADOW
    assert_preserved(store)
    assert resume(client).json() == response.json()
    assert allocation.get_active_risk_period() == prior
    assert lifecycle.store.get_terminal_period_record(prior.period_id) is None


def test_real_lifecycle_renewal_uses_actual_policy_and_preserves_pause(tmp_path):
    client, service, store = canonical_client(tmp_path)
    allocation, prior, lifecycle = bind_lifecycle(client, tmp_path)
    response = approve(client)
    assert response.json()["status"] == "APPLIED"
    active = allocation.get_active_risk_period()
    assert active.predecessor_period_id == prior.period_id
    assert active.policy_id == "qualified-actual-policy"
    assert active.initial_equity == Decimal("1145000")
    assert store.is_entries_paused()
    assert client.app.state.mode_store.get_effective_mode() == ExecutionMode.SHADOW
    assert store.get_revision() == 2
    assert lifecycle.store.get_terminal_period_record(prior.period_id).terminal_peak_equity == (
        Decimal("1250000")
    )


def test_renewal_accepts_current_evidence_published_during_read(tmp_path):
    client, service, store = canonical_client(tmp_path)
    bind_lifecycle(client, tmp_path)
    reader = service.reconciliation_reader

    def read():
        sleep(0.02)
        return reader()

    service.reconciliation_reader = read
    response = approve(client)
    assert response.json()["status"] == "APPLIED"
    assert store.is_entries_paused()


def test_mode_transition_exception_does_not_unpause(tmp_path):
    client, service, store = canonical_client(tmp_path)

    def fail(*args, **kwargs):
        raise RuntimeError("private payload")

    client.app.state.mode_store.transition_to = fail
    response = resume(client)
    assert response.status_code == 409
    assert "private payload" not in response.text
    assert_preserved(store)


@pytest.mark.parametrize("owner", ["mode_store", "risk_engine"])
@pytest.mark.parametrize("problem", ["noncallable", "malformed", "throwing"])
def test_resume_malformed_operational_gate_has_specific_rejection(tmp_path, owner, problem):
    client, service, store = canonical_client(tmp_path)
    authority = getattr(client.app.state, owner)
    method = "verify_journal_integrity" if owner == "mode_store" else "verify_risk_state_integrity"

    def read():
        if problem == "throwing":
            raise RuntimeError("private payload")
        return 1  # Truthy is not a verified boolean.

    setattr(authority, method, None if problem == "noncallable" else read)
    response = resume(client)
    assert response.status_code == 409
    assert ("RECOVERY_GATE_FAILED" if owner == "mode_store" else "RISK_GATE_FAILED") in (
        response.json()["detail"]["failed_gates"]
    )
    assert "private payload" not in response.text
    assert_preserved(store)


@pytest.mark.parametrize("reader", ["release_reader", "reconciliation_reader"])
@pytest.mark.parametrize(
    "problem", ["UNKNOWN", "STALE", "future", "wrong-source", "malformed", "throwing"]
)
def test_renewal_canonical_source_evidence_must_be_known_fresh(tmp_path, reader, problem):
    client, service, store = canonical_client(tmp_path)
    allocation, prior, lifecycle = bind_lifecycle(client, tmp_path)
    view = getattr(service, reader)()
    updates = {}
    if problem == "UNKNOWN":
        updates["status"] = "UNKNOWN"
    elif problem == "STALE":
        updates["freshness"] = "STALE"
    elif problem == "future":
        updates["as_of"] = datetime.now(UTC) + timedelta(seconds=1)
    elif problem == "wrong-source":
        updates["source"] = "research.reconciliation"
    view = view.model_copy(update={"evidence": view.evidence.model_copy(update=updates)})

    def read():
        if problem == "throwing":
            raise RuntimeError("private payload")
        return SimpleNamespace(healthy=True) if problem == "malformed" else view

    setattr(service, reader, read)
    response = approve(client)
    assert response.json()["status"] == "BLOCKED"
    assert "private payload" not in response.text
    assert_preserved(store)
    assert allocation.get_active_risk_period() == prior
    assert lifecycle.store.get_terminal_period_record(prior.period_id) is None
