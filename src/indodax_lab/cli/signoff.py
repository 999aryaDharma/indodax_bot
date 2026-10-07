"""Operator CLI for the G0-G7 sign-off journal (K4). The console only reads this journal.

    python -m indodax_lab.cli.signoff --root <state-root> requirement --key G0.1 --met \
        --evidence ci/run-123 --by alice
    python -m indodax_lab.cli.signoff --root <state-root> gate --gate G0 --status PASS \
        --work-owner alice --reviewer bob
    python -m indodax_lab.cli.signoff --root <state-root> verify

Every refusal prints its reason code and exits 2. ``verify`` prints the chain head: store it
somewhere the journal's owner cannot rewrite, because tail truncation is not detectable from the
file alone. Nothing here touches trading, credentials or the network.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from indodax_lab.api.services.readiness_journal import (
    SignoffError,
    append_gate,
    append_requirement,
    derive_registry,
    load_journal,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="G0-G7 sign-off journal (append-only).")
    parser.add_argument("--root", type=Path, required=True, help="Directory holding the journal")
    sub = parser.add_subparsers(dest="command", required=True)

    req = sub.add_parser("requirement", help="Record a requirement fact")
    req.add_argument("--key", required=True)
    group = req.add_mutually_exclusive_group(required=True)
    group.add_argument("--met", action="store_true", help="Yes/no requirement is met")
    group.add_argument("--not-met", action="store_true", help="Yes/no requirement is not met")
    group.add_argument("--current", type=float, help="Numeric counter value")
    req.add_argument("--evidence", required=True, help="Evidence reference (path, run id, hash)")
    req.add_argument("--by", required=True, help="Who records this")

    gate = sub.add_parser("gate", help="Record a gate status")
    gate.add_argument("--gate", required=True)
    gate.add_argument("--status", required=True)
    gate.add_argument("--work-owner", default="")
    gate.add_argument("--reviewer", default="")
    gate.add_argument("--note", default="")

    sub.add_parser("verify", help="Verify the chain and print its head")
    sub.add_parser("show", help="Print the derived registry")
    return parser


def main(argv: Sequence[str] | None = None, stdout: TextIO | None = None) -> int:
    out = stdout or sys.stdout
    args = _parser().parse_args(list(argv) if argv is not None else None)
    try:
        if args.command == "requirement":
            entry = append_requirement(
                args.root,
                key=args.key,
                met=True if args.met else (False if args.not_met else None),
                current=args.current,
                evidence_ref=args.evidence,
                recorded_by=args.by,
            )
            print(json.dumps({"recorded": entry["key"], "hash": entry["hash"]}), file=out)
        elif args.command == "gate":
            entry = append_gate(
                args.root,
                gate=args.gate,
                status=args.status,
                work_owner=args.work_owner,
                reviewer=args.reviewer,
                note=args.note,
            )
            print(
                json.dumps(
                    {"gate": entry["gate"], "status": entry["status"], "hash": entry["hash"]}
                ),
                file=out,
            )
        elif args.command == "verify":
            entries = load_journal(args.root)
            head = derive_registry(args.root)["journal_head"]
            print(json.dumps({"entries": len(entries), "journal_head": head}), file=out)
        else:
            print(json.dumps(derive_registry(args.root), indent=2, sort_keys=True), file=out)
    except SignoffError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
