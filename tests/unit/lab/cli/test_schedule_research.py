"""`cli.schedule_research` (JOB-03): idempotent DAG job submission.

TDD for Task 2.1 (JOB-03 decision): the CLI is a thin submitter only —
cadence window + snapshot + recipe -> deterministic job_id -> one queue row.
Evaluator/ admission gates apply at claim/run time (dag.py, JOB-02), never
here; this module makes no repeat/permission decision.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

from indodax_lab.cli import schedule_research
from indodax_lab.orchestration.jobs import JobStatus
from indodax_lab.orchestration.queue import SqliteJobQueue


def _argv(tmp_path: Path, extra: list[str] | None = None) -> list[str]:
    base = [
        "--queue-db",
        str(tmp_path / "queue.db"),
        "--job-type",
        "backtest_replay",
        "--recipe-hash",
        "recipe_abc123",
        "--input-ids",
        "dataset_v1,features_v1",
        "--cadence-window",
        "daily_2025_06_01",
        "--parameters-json",
        '{"learning_rate": 0.01}',
    ]
    return base + (extra or [])


def test_submit_creates_one_pending_job(tmp_path: Path) -> None:
    out = io.StringIO()
    code = schedule_research.main(_argv(tmp_path), stdout=out)
    assert code == 0, out.getvalue()
    payload = json.loads(out.getvalue())
    assert payload["ok"] is True
    assert payload["submitted"] is True
    job_id = payload["job_id"]

    record = SqliteJobQueue(tmp_path / "queue.db").get_job(job_id)
    assert record.status == JobStatus.PENDING
    assert record.job_type == "backtest_replay"
    assert record.max_attempts == 3


def test_submit_is_idempotent_for_same_inputs(tmp_path: Path) -> None:
    out1, out2 = io.StringIO(), io.StringIO()
    assert schedule_research.main(_argv(tmp_path), stdout=out1) == 0
    assert schedule_research.main(_argv(tmp_path), stdout=out2) == 0
    first = json.loads(out1.getvalue())
    second = json.loads(out2.getvalue())
    assert first["job_id"] == second["job_id"]
    assert second["submitted"] is False
    assert second["reason"] == "ALREADY_SUBMITTED"


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    out = io.StringIO()
    code = schedule_research.main(_argv(tmp_path, ["--dry-run"]), stdout=out)
    assert code == 0, out.getvalue()
    payload = json.loads(out.getvalue())
    assert payload["ok"] is True
    assert payload["dry_run"] is True
    assert payload["job_id"]
    assert not (tmp_path / "queue.db").exists()


def test_missing_required_arg_fails(tmp_path: Path) -> None:
    argv = _argv(tmp_path)
    argv.remove("--recipe-hash")
    out = io.StringIO()
    code = schedule_research.main(argv, stdout=out)
    assert code == 2


def test_malformed_parameters_rejected(tmp_path: Path) -> None:
    out = io.StringIO()
    code = schedule_research.main(
        _argv(tmp_path, ["--parameters-json", "{not-json}"]), stdout=out
    )
    assert code == 2
    assert "PARAMETERS" in out.getvalue().upper()
