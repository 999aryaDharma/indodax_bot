"""Worker entry point (`python -m indodax_lab.orchestration.worker`, L4).

TDD for Task 2.1: the module must have a `__main__` entry point that exits
cleanly, never reports SUCCESS for work it did not execute, refuses training
jobs on the ASUS profile, refuses unknown job types without mutating them,
and stops promptly when asked (partial artifacts never SUCCESS).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest

from indodax_lab.orchestration.jobs import JobDefinition, JobRecord, JobStatus
from indodax_lab.orchestration.queue import SqliteJobQueue

REPO_SRC = Path(__file__).resolve().parents[4] / "src"


def _job_def(job_id: str = "job_w1", job_type: str = "backtest_replay") -> JobDefinition:
    return JobDefinition(
        job_id=job_id,
        job_type=job_type,
        recipe_hash="recipe_hash_abc",
        input_ids=["dataset_v1"],
        cadence_window="daily_2025_06_01",
        parameters={},
        max_attempts=3,
        lease_duration_seconds=60,
        created_at=datetime(2025, 6, 1, 12, 0, tzinfo=UTC),
    )


def _base_argv(tmp_path: Path, job_id: str, profile: str = "LENOVO") -> list[str]:
    return [
        "--queue-db",
        str(tmp_path / "queue.db"),
        "--checkpoint-dir",
        str(tmp_path / "checkpoints"),
        "--worker-id",
        "worker_test",
        "--host-profile",
        profile,
        "--job-id",
        job_id,
    ]


def test_worker_module_has_main_entry_point() -> None:
    """L4: `python -m indodax_lab.orchestration.worker --help` exits cleanly."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_SRC) + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, "-m", "indodax_lab.orchestration.worker", "--help"],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    assert "--job-id" in proc.stdout


def test_worker_refuses_unknown_job_type_without_mutation(tmp_path: Path) -> None:
    """Fail-closed: unregistered job_type exits non-zero; the job stays PENDING."""
    from indodax_lab.orchestration import worker as worker_mod

    queue = SqliteJobQueue(tmp_path / "queue.db")
    queue.submit_job(_job_def("job_unknown", job_type="future_exotic_type"))

    out = io.StringIO()
    code = worker_mod.main(_base_argv(tmp_path, "job_unknown"), stdout=out)
    assert code == 2
    assert "NO_EXECUTOR_FOR_JOB_TYPE" in out.getvalue()

    record = queue.get_job("job_unknown")
    assert record.status == JobStatus.PENDING
    assert record.owner_id is None


def test_worker_missing_job_is_not_found(tmp_path: Path) -> None:
    from indodax_lab.orchestration import worker as worker_mod

    SqliteJobQueue(tmp_path / "queue.db")
    out = io.StringIO()
    code = worker_mod.main(_base_argv(tmp_path, "job_nope"), stdout=out)
    assert code == 2
    assert "JOB_NOT_FOUND" in out.getvalue()


def test_worker_asus_refuses_training_job_without_mutation(tmp_path: Path) -> None:
    """ASUS profile never imports or runs training (JOB-02-AC3)."""
    from indodax_lab.orchestration import worker as worker_mod

    queue = SqliteJobQueue(tmp_path / "queue.db")
    queue.submit_job(_job_def("job_train", job_type="train_model"))

    out = io.StringIO()
    code = worker_mod.main(_base_argv(tmp_path, "job_train", profile="ASUS"), stdout=out)
    assert code == 2
    assert "ASUS" in out.getvalue()

    record = queue.get_job("job_train")
    assert record.status == JobStatus.PENDING
    assert record.owner_id is None


class _TwoStepExecutor:
    """Minimal test executor: two steps, then a real result artifact."""

    def __init__(self, tmp_path: Path) -> None:
        self._tmp = tmp_path
        self.steps_run: list[int] = []

    def total_steps(self, job: JobRecord) -> int:
        assert job.job_id
        return 2

    def step(
        self, job: JobRecord, index: int, stop: threading.Event
    ) -> dict[str, object] | None:
        assert not stop.is_set()
        self.steps_run.append(index)
        return {"index": index}

    def result_artifact(self, job: JobRecord, result: object) -> tuple[Path, str] | None:
        del result
        content = json.dumps({"job_id": job.job_id, "ok": True}).encode()
        path = self._tmp / f"{job.job_id}_result.json"
        path.write_bytes(content)
        return path, hashlib.sha256(content).hexdigest()


def test_worker_runs_registered_executor_to_success(tmp_path: Path) -> None:
    from indodax_lab.orchestration import worker as worker_mod

    queue = SqliteJobQueue(tmp_path / "queue.db")
    queue.submit_job(_job_def("job_ok"))
    executor = _TwoStepExecutor(tmp_path)

    out = io.StringIO()
    code = worker_mod.main(
        _base_argv(tmp_path, "job_ok"),
        stdout=out,
        executors={"backtest_replay": lambda job: executor},
    )
    assert code == 0, out.getvalue()
    assert executor.steps_run == [0, 1]
    assert queue.get_job("job_ok").status == JobStatus.SUCCESS


def test_worker_stop_request_exits_clean_without_success(tmp_path: Path) -> None:
    """A stop request ends the run promptly; partial work is never SUCCESS."""
    from indodax_lab.orchestration import worker as worker_mod

    queue = SqliteJobQueue(tmp_path / "queue.db")
    queue.submit_job(_job_def("job_stop"))
    executor = _TwoStepExecutor(tmp_path)
    stop = threading.Event()
    stop.set()

    out = io.StringIO()
    code = worker_mod.main(
        _base_argv(tmp_path, "job_stop"),
        stdout=out,
        executors={"backtest_replay": lambda job: executor},
        stop_event=stop,
    )
    assert code == 0
    assert "STOP_REQUESTED" in out.getvalue()
    assert executor.steps_run == []
    assert queue.get_job("job_stop").status != JobStatus.SUCCESS


def test_worker_success_without_artifact_never_completes(tmp_path: Path) -> None:
    """Partial/absent artifacts can never transition a job to SUCCESS."""

    class _NoArtifact:
        def total_steps(self, job: JobRecord) -> int:
            return 1

        def step(
            self, job: JobRecord, index: int, stop: threading.Event
        ) -> dict[str, object] | None:
            return {"index": index}

        def result_artifact(
            self, job: JobRecord, result: object
        ) -> tuple[Path, str] | None:
            del job, result
            return None

    from indodax_lab.orchestration import worker as worker_mod

    queue = SqliteJobQueue(tmp_path / "queue.db")
    queue.submit_job(_job_def("job_noartifact"))

    out = io.StringIO()
    code = worker_mod.main(
        _base_argv(tmp_path, "job_noartifact"),
        stdout=out,
        executors={"backtest_replay": lambda job: _NoArtifact()},
    )
    assert code != 0
    assert "ARTIFACT" in out.getvalue()
    assert queue.get_job("job_noartifact").status != JobStatus.SUCCESS


def test_worker_step_error_is_recorded_retryable(tmp_path: Path) -> None:
    """R1: an executor step error is a recorded retryable failure, not SUCCESS."""

    class _Boom:
        def total_steps(self, job: JobRecord) -> int:
            return 2

        def step(
            self, job: JobRecord, index: int, stop: threading.Event
        ) -> dict[str, object] | None:
            raise RuntimeError("boom-on-step")

        def result_artifact(
            self, job: JobRecord, result: object
        ) -> tuple[Path, str] | None:
            del job, result
            raise AssertionError("must never be called")

    from indodax_lab.orchestration import worker as worker_mod

    queue = SqliteJobQueue(tmp_path / "queue.db")
    queue.submit_job(_job_def("job_boom"))

    out = io.StringIO()
    code = worker_mod.main(
        _base_argv(tmp_path, "job_boom"),
        stdout=out,
        executors={"backtest_replay": lambda job: _Boom()},
    )
    assert code == 1
    payload = json.loads(out.getvalue())
    assert payload["error"] == "EXECUTION_FAILED"
    assert payload["failure_recorded"] is True
    record = queue.get_job("job_boom")
    assert record.status == JobStatus.FAILED_RETRYABLE
    assert record.status != JobStatus.SUCCESS


def test_worker_corrupt_checkpoint_is_refused(tmp_path: Path) -> None:
    """R1: an untrustworthy on-disk checkpoint refuses resume, records failure."""
    from indodax_lab.orchestration import worker as worker_mod

    queue = SqliteJobQueue(tmp_path / "queue.db")
    queue.submit_job(_job_def("job_badckpt"))
    checkpoint_dir = tmp_path / "checkpoints"
    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    (checkpoint_dir / "job_badckpt_checkpoint.json").write_text(
        "{corrupt-json", encoding="utf-8"
    )

    out = io.StringIO()
    code = worker_mod.main(
        _base_argv(tmp_path, "job_badckpt"),
        stdout=out,
        executors={"backtest_replay": lambda job: _TwoStepExecutor(tmp_path)},
    )
    assert code == 1
    assert json.loads(out.getvalue())["error"] == "EXECUTION_FAILED"
    assert queue.get_job("job_badckpt").status == JobStatus.FAILED_RETRYABLE


def test_worker_zero_total_steps_is_refused(tmp_path: Path) -> None:
    """R4: total_steps<1 can never report work-done SUCCESS."""

    class _Zero:
        def total_steps(self, job: JobRecord) -> int:
            return 0

        def step(
            self, job: JobRecord, index: int, stop: threading.Event
        ) -> dict[str, object] | None:
            raise AssertionError("must never run")

        def result_artifact(
            self, job: JobRecord, result: object
        ) -> tuple[Path, str] | None:
            del job, result
            return None

    from indodax_lab.orchestration import worker as worker_mod

    queue = SqliteJobQueue(tmp_path / "queue.db")
    queue.submit_job(_job_def("job_zero"))

    out = io.StringIO()
    code = worker_mod.main(
        _base_argv(tmp_path, "job_zero"),
        stdout=out,
        executors={"backtest_replay": lambda job: _Zero()},
    )
    assert code == 1
    assert json.loads(out.getvalue())["error"] == "EXECUTOR_SETUP_FAILED"
    assert queue.get_job("job_zero").status != JobStatus.SUCCESS


def test_record_failure_reports_unrecorded_on_stale_lease(tmp_path: Path) -> None:
    """R2: a fenced fail_job is reported, never raised through the envelope."""
    from indodax_lab.orchestration import worker as worker_mod

    queue = SqliteJobQueue(tmp_path / "queue.db")
    queue.submit_job(_job_def("job_fenced"))
    claimed = queue.claim_job("worker_test", only_job_id="job_fenced")
    assert claimed is not None
    queue.cancel_job("job_fenced", reason="test-takes-ownership")

    assert (
        worker_mod._record_failure(queue, "worker_test", claimed, "X") is False
    )
    """Losing a claim race is not an error (only_job_id fencing)."""
    from indodax_lab.orchestration import worker as worker_mod

    queue = SqliteJobQueue(tmp_path / "queue.db")
    queue.submit_job(_job_def("job_race"))
    claimed = queue.claim_job("other_worker", only_job_id="job_race")
    assert claimed is not None

    out = io.StringIO()
    code = worker_mod.main(
        _base_argv(tmp_path, "job_race"),
        stdout=out,
        executors={"backtest_replay": lambda job: _TwoStepExecutor(tmp_path)},
    )
    assert code == 0
    assert "ALREADY_CLAIMED" in out.getvalue()


def test_worker_never_prints_secrets(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """Failure paths must not echo secret-looking values."""
    from indodax_lab.orchestration import worker as worker_mod

    queue = SqliteJobQueue(tmp_path / "queue.db")
    queue.submit_job(_job_def("job_secret"))
    sentinel = "SECRET_SENTINEL_9f8e7d6c5b4a"

    out = io.StringIO()
    worker_mod.main(
        _base_argv(tmp_path, "job_secret") + ["--worker-id", sentinel], stdout=out
    )
    captured = capsys.readouterr()
    assert sentinel not in out.getvalue()
    assert sentinel not in captured.out
    assert sentinel not in captured.err


def test_worker_success_path_never_prints_worker_id(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """R6: the claim/run/complete path echoes identities, never the worker id."""
    from indodax_lab.orchestration import worker as worker_mod

    queue = SqliteJobQueue(tmp_path / "queue.db")
    queue.submit_job(_job_def("job_oksecret"))
    sentinel = "WORKER_SENTINEL_1a2b3c4d5e6f"
    executor = _TwoStepExecutor(tmp_path)

    argv = _base_argv(tmp_path, "job_oksecret")
    argv[argv.index("--worker-id") + 1] = sentinel
    out = io.StringIO()
    code = worker_mod.main(
        argv,
        stdout=out,
        executors={"backtest_replay": lambda job: executor},
    )
    assert code == 0
    captured = capsys.readouterr()
    assert sentinel not in out.getvalue()
    assert sentinel not in captured.out
    assert sentinel not in captured.err
