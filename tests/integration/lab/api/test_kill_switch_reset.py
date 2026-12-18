"""Kill-switch reset: needs fresh healthy reconciliation, no unknown orders, a single-use token."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from adoption_support import OPERATOR, VIEWER, FakeVenue, evidence
from fastapi.testclient import TestClient

from indodax_lab.api.app import create_app
from indodax_lab.api.contracts.production import ReconciliationView
from indodax_lab.execution.state_store import ExecutionSnapshot
from indodax_lab.risk.engine import RiskEngine

RESET = "/api/v1/production/commands/kill-switch/reset"
NAMESPACE = "production_main"


class Store:
    namespace = NAMESPACE

    def __init__(self, root: Path, orders: dict | None = None, halted: bool = False) -> None:
        self.db_path = root / "production.sqlite3"
        self.orders = orders or {}
        self.halted = halted

    def restore(self, **_kwargs):
        return ExecutionSnapshot(
            namespace=NAMESPACE,
            revision=1,
            feed_cursor=None,
            cash=Decimal("1"),
            positions={},
            orders=self.orders,
            reservations={},
            last_transaction_id=None,
            halted=self.halted,
        )


class ModeStore:
    def __init__(self, ok: bool = True) -> None:
        self.ok = ok

    def verify_journal_integrity(self) -> bool:
        return self.ok


def build(
    tmp_path: Path, *, healthy=True, stale=False, orders=None, mode_ok=True, secret=b"k",
    halted=False,
):
    engine = RiskEngine(
        kill_switch_path=tmp_path / "kill.sentinel", reset_confirmation_secret=secret
    )
    engine.trigger_kill_switch("test halt")

    def reconciliation() -> ReconciliationView:
        view = evidence("production.reconciliation")
        if stale:
            old = datetime.now(UTC) - timedelta(hours=2)
            view = view.model_copy(update={"as_of": old, "source_updated_at": old})
        return ReconciliationView(
            evidence=view, healthy=healthy, mismatch_count=0 if healthy else 2
        )

    app = create_app(
        production_namespace=NAMESPACE,
        production_state_root=tmp_path,
        venue_account_source=FakeVenue(),
        risk_engine=engine,
        mode_store=ModeStore(mode_ok),
        execution_store=Store(tmp_path, orders, halted),
        reconciliation_reader=reconciliation,
        enable_commands=True,
    )
    app.state.principal_resolver = lambda request: OPERATOR
    return TestClient(app), engine


def body(request_id="rst-1", revision=1, **extra):
    return {
        "request_id": request_id,
        "reason": "Reconciled and reviewed",
        "expected_revision": revision,
        **extra,
    }


def test_reset_disarms_the_kill_switch_when_every_gate_passes(tmp_path: Path) -> None:
    client, engine = build(tmp_path)
    assert engine.is_kill_switch_active

    receipt = client.post(RESET, json=body()).json()

    assert receipt["status"] == "APPLIED", receipt
    assert not engine.is_kill_switch_active
    assert not (tmp_path / "kill.sentinel").exists()
    assert receipt["audit_event_id"]
    assert receipt["data"]["kill_switch_active"] is False
    assert "resume" in receipt["data"]["next_step"].lower()


def test_reset_works_when_the_execution_snapshot_reports_the_halt(tmp_path: Path) -> None:
    # The live trader's snapshot sets halted=True while the kill switch is engaged
    # (runtimes/production/live.py); the reset must not require the halt it clears.
    client, engine = build(tmp_path, halted=True)

    receipt = client.post(RESET, json=body()).json()

    assert receipt["status"] == "APPLIED", receipt
    assert not engine.is_kill_switch_active


def test_reset_does_not_resume_trading(tmp_path: Path) -> None:
    client, _ = build(tmp_path)
    client.post(
        "/api/v1/production/commands/pause-entry",
        json={"request_id": "p", "reason": "pause", "expected_revision": 1},
    )
    client.post(RESET, json=body(revision=2))
    assert client.get("/api/v1/production/command-state").json()["data"]["entries_paused"] is True


def test_unhealthy_reconciliation_blocks_the_reset_and_names_the_gate(tmp_path: Path) -> None:
    client, engine = build(tmp_path, healthy=False)
    receipt = client.post(RESET, json=body()).json()
    assert receipt["status"] == "BLOCKED"
    assert "RECONCILIATION_GATE_FAILED" in receipt["validation_issues"]
    assert engine.is_kill_switch_active


def test_stale_reconciliation_evidence_blocks_the_reset(tmp_path: Path) -> None:
    client, engine = build(tmp_path, stale=True)
    receipt = client.post(RESET, json=body()).json()
    assert receipt["status"] == "BLOCKED"
    assert "RECONCILIATION_GATE_FAILED" in receipt["validation_issues"]
    assert engine.is_kill_switch_active


def test_unknown_orders_block_the_reset(tmp_path: Path) -> None:
    orders = {
        "o1": {
            "pair": "btc_idr",
            "side": "buy",
            "desired_qty": Decimal("1"),
            "filled_qty": Decimal("0"),
            "state": "UNKNOWN",
        }
    }
    # halted=True as on the live trader (the 2026-12-13 ETH incident): the UNKNOWN gate must hold.
    client, engine = build(tmp_path, orders=orders, halted=True)
    receipt = client.post(RESET, json=body()).json()
    assert receipt["status"] == "BLOCKED"
    assert "UNKNOWN_ORDERS_EXIST" in receipt["validation_issues"]
    assert engine.is_kill_switch_active


def test_an_unverified_mode_journal_blocks_the_reset(tmp_path: Path) -> None:
    client, engine = build(tmp_path, mode_ok=False)
    receipt = client.post(RESET, json=body()).json()
    assert receipt["status"] == "BLOCKED"
    assert "MODE_JOURNAL_UNVERIFIED" in receipt["validation_issues"]
    assert engine.is_kill_switch_active


def test_every_failed_gate_is_reported_together(tmp_path: Path) -> None:
    client, _ = build(tmp_path, healthy=False, mode_ok=False)
    issues = client.post(RESET, json=body()).json()["validation_issues"]
    assert {"RECONCILIATION_GATE_FAILED", "MODE_JOURNAL_UNVERIFIED"} <= set(issues)


def test_resetting_a_switch_that_is_not_engaged_is_blocked(tmp_path: Path) -> None:
    client, engine = build(tmp_path)
    client.post(RESET, json=body())
    receipt = client.post(RESET, json=body("rst-2", revision=2)).json()
    assert receipt["status"] == "BLOCKED"
    assert "KILL_SWITCH_NOT_ACTIVE" in receipt["validation_issues"]


def test_stale_revision_is_rejected_and_the_switch_stays_engaged(tmp_path: Path) -> None:
    client, engine = build(tmp_path)
    response = client.post(RESET, json=body(revision=99))
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "STALE_REVISION"
    assert engine.is_kill_switch_active


def test_the_same_request_is_idempotent(tmp_path: Path) -> None:
    client, _ = build(tmp_path)
    first = client.post(RESET, json=body()).json()
    again = client.post(RESET, json=body()).json()
    assert again == first


def test_viewers_cannot_reset(tmp_path: Path) -> None:
    client, engine = build(tmp_path)
    client.app.state.principal_resolver = lambda request: VIEWER
    assert client.post(RESET, json=body()).status_code in {401, 403}
    assert engine.is_kill_switch_active


def test_without_a_risk_engine_the_reset_is_blocked(tmp_path: Path) -> None:
    app = create_app(
        production_namespace=NAMESPACE,
        production_state_root=tmp_path,
        venue_account_source=FakeVenue(),
        enable_commands=True,
    )
    app.state.principal_resolver = lambda request: OPERATOR
    receipt = TestClient(app).post(RESET, json=body()).json()
    assert receipt["status"] == "BLOCKED"
    assert "RISK_AUTHORITY_UNAVAILABLE" in receipt["validation_issues"]


def test_works_for_an_engine_without_a_signing_secret(tmp_path: Path) -> None:
    client, engine = build(tmp_path, secret=None)
    assert client.post(RESET, json=body()).json()["status"] == "APPLIED"
    assert not engine.is_kill_switch_active


def test_reset_audits_its_intent_first_and_is_blocked_when_the_audit_sink_is_down(
    tmp_path: Path,
) -> None:
    events: list[tuple[str, str]] = []

    def good(*, request_id, command_type, status, reason):
        events.append((command_type, status))

    client, engine = build(tmp_path)
    client.app.state.command_audit_sink = good
    assert client.post(RESET, json=body()).json()["status"] == "APPLIED"
    assert events == [("kill-switch/reset", "INTENT"), ("kill-switch/reset", "APPLIED")]

    client2, engine2 = build(tmp_path / "b")

    def down(*, request_id, command_type, status, reason):
        raise RuntimeError("sink down")

    client2.app.state.command_audit_sink = down
    response = client2.post(RESET, json=body())
    assert response.status_code == 500
    assert engine2.is_kill_switch_active  # nothing was disarmed without a trail
