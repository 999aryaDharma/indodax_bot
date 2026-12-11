"""Owner CLI for an UNKNOWN Production order the trader cannot resolve by itself (C2).

Run with the trader stopped (it takes the trader's single-writer lock):

    python -m indodax_lab.cli.resolve_unknown --state-root R inspect --order-id ID
    python -m indodax_lab.cli.resolve_unknown --state-root R mark --order-id ID \
        --as REJECTED --reason "not on Indodax order history" --operator owner

``inspect`` shows the OMS row and what the venue says (view key, read only). ``mark`` moves the
order to a terminal state only when the venue's answer agrees: REJECTED needs a zero fill and no
order at the venue, and always ``--venue-evidence`` (what the owner saw on Indodax: a venue
"not found" text alone is not proof); CANCELLED needs the venue to show it cancelled with the
same filled quantity. Nothing is ever sent to the venue. Every mark is written to the OMS event
log and to ``operator_audit.jsonl``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, TextIO

from indodax_lab.execution.oms import OmsOrderState, OmsStateMachine
from indodax_lab.execution.oms_store import OmsStore


def _view_reader(env: Mapping[str, str]) -> Any:
    from indodax_lab.execution.indodax_readonly import IndodaxReadOnlyClient

    return IndodaxReadOnlyClient(
        api_key=env["INDODAX_VIEW_API_KEY"], secret_key=env["INDODAX_VIEW_SECRET_KEY"]
    )


def _lock(root: Path) -> Any:
    from indodax_lab.runtimes.production.trader import SingleWriterLock

    return SingleWriterLock(root).acquire()


def _venue_view(reader: Any, order: Any) -> dict[str, Any]:
    try:
        if order.venue_order_id:
            found = reader.get_order(order.pair, order.venue_order_id)
        else:
            found = reader.get_order_by_client_order_id(order.pair, order.client_order_id)
    except Exception as exc:  # noqa: BLE001 - reported to the owner as the venue's answer
        return {"found": None, "error": f"{type(exc).__name__}:{exc}"[:300]}
    if found is None:
        return {"found": None, "error": "NO_ANSWER"}
    return {
        "found": True, "order_id": str(found.order_id), "status": str(found.status),
        "executed_qty": str(found.executed_qty),
    }


def _refusal(order: Any, target: str, venue: dict[str, Any], evidence: str | None) -> str | None:
    if order.state != OmsOrderState.UNKNOWN:
        return f"ORDER_NOT_UNKNOWN:{order.state.value}"
    if target == "REJECTED":
        if order.filled_qty > 0:
            return "ORDER_HAS_FILLS"
        if venue.get("found"):
            return "VENUE_HAS_THIS_ORDER"
        # A venue "not found" text is not proof (a credential error says "API not found"):
        # the owner states what Indodax shows.
        if not evidence or not evidence.strip():
            return "VENUE_EVIDENCE_REQUIRED"
        return None
    if not venue.get("found") or not order.venue_order_id:
        return "CANCELLED_NEEDS_THE_VENUE_ORDER"
    if not venue["status"].lower().startswith("cancel"):
        return f"VENUE_STATUS_NOT_CANCELLED:{venue['status']}"
    if Decimal(venue["executed_qty"]) != order.filled_qty:
        return "VENUE_FILLED_QTY_DIFFERS"
    return None


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO = sys.stdout,
    env: Mapping[str, str] | None = None,
    reader_factory: Callable[[Mapping[str, str]], Any] = _view_reader,
    lock: Callable[[Path], Any] = _lock,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> int:
    parser = argparse.ArgumentParser(description="Inspect or settle an UNKNOWN Production order")
    parser.add_argument("--state-root", type=Path, required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    inspect = sub.add_parser("inspect")
    inspect.add_argument("--order-id", required=True)
    mark = sub.add_parser("mark")
    mark.add_argument("--order-id", required=True)
    mark.add_argument("--as", dest="target", choices=("REJECTED", "CANCELLED"), required=True)
    mark.add_argument("--reason", required=True)
    mark.add_argument("--operator", required=True)
    mark.add_argument("--venue-evidence", default=None)
    args = parser.parse_args(argv)

    def emit(payload: dict[str, Any], code: int) -> int:
        stdout.write(json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n")
        return code

    root = args.state_root
    held = lock(root)
    try:
        oms = OmsStore(root / "oms.sqlite3")
        order = oms.load_order(args.order_id)
        if order is None:
            return emit({"ok": False, "error": f"ORDER_NOT_FOUND:{args.order_id}"}, 2)
        venue = _venue_view(reader_factory(env if env is not None else os.environ), order)
        row = order.model_dump(mode="json")
        if args.command == "inspect":
            return emit({"ok": True, "order": row, "venue": venue}, 0)
        if not args.reason.strip() or not args.operator.strip():
            return emit({"ok": False, "error": "REASON_AND_OPERATOR_REQUIRED"}, 2)
        refused = _refusal(order, args.target, venue, args.venue_evidence)
        if refused is not None:
            return emit({"ok": False, "error": refused, "order": row, "venue": venue}, 2)
        now = max(clock(), order.updated_at)
        audit = {
            "at": now.isoformat(), "action": "RESOLVE_UNKNOWN_ORDER", "order_id": args.order_id,
            "to": args.target, "operator": args.operator, "reason": args.reason,
            "venue": venue, "venue_evidence": args.venue_evidence,
        }
        settled = OmsStateMachine.transition(
            order, OmsOrderState(args.target), at=now,
            reason=f"OPERATOR_RESOLVED:{args.operator}:{args.reason}"[:300],
        )
        oms.apply_transition(
            order, settled, event_id=f"operator_{uuid.uuid4().hex}", event_payload=audit
        )
        with (root / "operator_audit.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(audit, sort_keys=True, default=str) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        return emit({"ok": True, "order": settled.model_dump(mode="json"), "audit": audit}, 0)
    finally:
        held.release()


if __name__ == "__main__":
    sys.exit(main())
