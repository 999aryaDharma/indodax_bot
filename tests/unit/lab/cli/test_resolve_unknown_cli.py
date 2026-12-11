"""Owner CLI that settles an UNKNOWN Production order (audit 2026-12-10, C2)."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.cli.resolve_unknown import main
from indodax_lab.execution.oms import OmsOrderState, OmsStateMachine, OmsStore

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
NO_LOCK = SimpleNamespace(release=lambda: None)


def _stuck(root: Path) -> OmsStore:
    store = OmsStore(root / "oms.sqlite3")
    order = OmsStateMachine.create(
        internal_order_id="o1", client_order_id="c1", pair="btc_idr", side=OrderSide.BUY,
        desired_qty=Decimal("0.0001"), limit_price=Decimal("1000000000"), created_at=NOW,
    )
    store.create_order(order, event_id="init")
    sub = OmsStateMachine.transition(order, OmsOrderState.SUBMITTING, at=NOW)
    store.apply_transition(order, sub, event_id="sub")
    store.apply_transition(
        sub, OmsStateMachine.transition(sub, OmsOrderState.UNKNOWN, at=NOW), event_id="unk"
    )
    return store


def _run(root: Path, reader, *argv: str) -> tuple[int, dict]:  # noqa: ANN001
    out = io.StringIO()
    code = main(["--state-root", str(root), *argv], stdout=out, env={},
                reader_factory=lambda _env: reader, lock=lambda _root: NO_LOCK,
                clock=lambda: NOW)
    return code, json.loads(out.getvalue())


class NotFound:
    def get_order_by_client_order_id(self, pair, client_order_id):  # noqa: ANN001
        raise RuntimeError("INDODAX: Order not found")


def test_marks_an_order_the_venue_does_not_have_as_rejected_with_an_audit(tmp_path) -> None:
    store = _stuck(tmp_path)
    code, out = _run(tmp_path, NotFound(), "inspect", "--order-id", "o1")
    assert code == 0 and out["venue"]["found"] is None
    args = ("mark", "--order-id", "o1", "--as", "REJECTED", "--reason", "not in history",
            "--operator", "owner")
    code, out = _run(tmp_path, NotFound(), *args)  # a "not found" text alone is not proof
    assert code == 2 and out["error"] == "VENUE_EVIDENCE_REQUIRED"
    code, out = _run(tmp_path, NotFound(), *args, "--venue-evidence", "absent in web history")
    assert code == 0, out
    assert store.load_order("o1").state == OmsOrderState.REJECTED
    [line] = (tmp_path / "operator_audit.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(line)["operator"] == "owner"


def test_refuses_to_reject_an_order_the_venue_still_shows(tmp_path) -> None:
    store = _stuck(tmp_path)
    venue = SimpleNamespace(get_order_by_client_order_id=lambda pair, cid: SimpleNamespace(
        order_id="v1", status="open", executed_qty=Decimal("0")))
    code, out = _run(tmp_path, venue, "mark", "--order-id", "o1", "--as", "REJECTED",
                     "--reason", "x", "--operator", "owner")
    assert code == 2 and out["error"] == "VENUE_HAS_THIS_ORDER"
    assert store.load_order("o1").state == OmsOrderState.UNKNOWN


def test_an_unreadable_venue_needs_the_owners_evidence(tmp_path) -> None:
    _stuck(tmp_path)
    down = SimpleNamespace(get_order_by_client_order_id=lambda pair, cid: (_ for _ in ()).throw(
        TimeoutError("read timeout")))
    args = ("mark", "--order-id", "o1", "--as", "REJECTED", "--reason", "x", "--operator", "o")
    code, out = _run(tmp_path, down, *args)
    assert code == 2 and out["error"] == "VENUE_EVIDENCE_REQUIRED"
    code, _ = _run(tmp_path, down, *args, "--venue-evidence", "not in web order history")
    assert code == 0


def test_a_credential_error_is_never_read_as_order_not_found(tmp_path) -> None:
    store = _stuck(tmp_path)
    expired = SimpleNamespace(get_order_by_client_order_id=lambda pair, cid: (_ for _ in ()).throw(
        RuntimeError("Invalid credentials. API not found or session has expired.")))
    code, out = _run(tmp_path, expired, "mark", "--order-id", "o1", "--as", "REJECTED",
                     "--reason", "x", "--operator", "owner")
    assert code == 2 and out["error"] == "VENUE_EVIDENCE_REQUIRED"
    assert store.load_order("o1").state == OmsOrderState.UNKNOWN
