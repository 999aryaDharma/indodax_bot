"""Submit one idempotent research DAG job (JOB-03 interface).

Thin submitter only: cadence window + snapshot + recipe -> deterministic
job_id -> one queue row. Repeat/permission decisions belong to the evaluator
and admission policy at claim/run time (`orchestration/dag.py`, JOB-02);
this module never reopens HARD_FAIL, retries INVALID_RUN, or versions
NEAR_MISS by itself.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

from indodax_lab.data.manifest import canonical_json_bytes
from indodax_lab.orchestration.jobs import JobDefinition
from indodax_lab.orchestration.queue import SqliteJobQueue


def derive_job_id(
    job_type: str,
    recipe_hash: str,
    input_ids: list[str],
    cadence_window: str | None,
    parameters: dict[str, Any],
) -> str:
    """Deterministic job identity: same inputs -> same id (idempotent submit)."""
    canonical = canonical_json_bytes(
        {
            "job_type": job_type,
            "recipe_hash": recipe_hash,
            "input_ids": sorted(input_ids),
            "cadence_window": cadence_window,
            "parameters": parameters,
        }
    )
    return "sched_" + hashlib.sha256(canonical).hexdigest()[:32]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue-db", type=Path, required=True)
    parser.add_argument("--job-type", required=True)
    parser.add_argument("--recipe-hash", required=True)
    parser.add_argument("--input-ids", default="")
    parser.add_argument("--cadence-window", default=None)
    parser.add_argument("--parameters-json", default="{}")
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--lease-duration-seconds", type=int, default=60)
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None, *, stdout: TextIO = sys.stdout) -> int:
    parser = _parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if exc.code is not None else 3

    try:
        parameters = json.loads(args.parameters_json)
    except (json.JSONDecodeError, UnicodeDecodeError):
        stdout.write(json.dumps({"ok": False, "error": "PARAMETERS_JSON_INVALID"}) + "\n")
        return 2
    if not isinstance(parameters, dict):
        stdout.write(json.dumps({"ok": False, "error": "PARAMETERS_JSON_INVALID"}) + "\n")
        return 2
    input_ids = [part.strip() for part in args.input_ids.split(",") if part.strip()]

    job_id = derive_job_id(
        args.job_type, args.recipe_hash, input_ids, args.cadence_window, parameters
    )
    if args.dry_run:
        stdout.write(
            json.dumps({"ok": True, "dry_run": True, "job_id": job_id}) + "\n"
        )
        return 0

    try:
        definition = JobDefinition(
            job_id=job_id,
            job_type=args.job_type,
            recipe_hash=args.recipe_hash,
            input_ids=input_ids,
            cadence_window=args.cadence_window,
            parameters=parameters,
            max_attempts=args.max_attempts,
            lease_duration_seconds=args.lease_duration_seconds,
            created_at=datetime.now(UTC),
        )
    except ValueError:
        stdout.write(json.dumps({"ok": False, "error": "INVALID_JOB_DEFINITION"}) + "\n")
        return 2

    queue: SqliteJobQueue
    try:
        queue = SqliteJobQueue(args.queue_db)
        queue.submit_job(definition)
    except sqlite3.IntegrityError:
        stdout.write(
            json.dumps(
                {"ok": True, "submitted": False, "reason": "ALREADY_SUBMITTED",
                 "job_id": job_id}
            )
            + "\n"
        )
        return 0
    except sqlite3.Error:
        stdout.write(
            json.dumps({"ok": False, "error": "SQLITE_QUEUE_ERROR"}) + "\n"
        )
        return 1
    stdout.write(
        json.dumps({"ok": True, "submitted": True, "job_id": job_id}) + "\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
