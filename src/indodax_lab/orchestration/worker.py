"""Resource-aware research worker with checkpoint pause and idle guards (JOB-02).

Contract:
- AC terputus memicu checkpoint pause.
- ASUS profile tidak mengimpor atau menjalankan training.
- Checkpoint enables deterministic resume without duplicating prior steps.
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Thread
from typing import Any, Protocol, TextIO

from pydantic import BaseModel, ConfigDict, Field

from indodax_lab.orchestration.jobs import (
    JobRecord,
    LeaseFencingError,
    PartialArtifactError,
)
from indodax_lab.orchestration.queue import SqliteJobQueue
from indodax_lab.orchestration.resources import (
    AdmissionPolicy,
    HostProfile,
    ResourceProbe,
    StaticResourceProbe,
    SystemResourceReading,
    guard_asus_training_import,
    is_training_job,
)


class CheckpointIntegrityError(RuntimeError):
    """Raised when a persisted checkpoint cannot be trusted to resume from.

    A checkpoint drives both which step is resumed at and whether the workload is
    already complete. Unvalidated on-disk state can therefore fabricate a
    SUCCESS that never ran the work, or replay step indices that do not exist, so
    an untrustworthy checkpoint must be refused rather than acted on.
    """


class WorkerConfig(BaseModel):
    """Configuration for an execution worker process."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    worker_id: str
    host_profile: HostProfile
    checkpoint_dir: Path
    poll_interval_seconds: float = Field(default=1.0, gt=0)


class ExecutionResult(BaseModel):
    """Execution status and checkpoint information from a worker run."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: str
    reason: str | None = None
    last_completed_step: int = -1
    checkpoint_path: Path | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)


class ResearchWorker:
    """Worker engine that executes staged multi-step research workloads."""

    def __init__(
        self,
        config: WorkerConfig,
        queue: SqliteJobQueue,
        probe: ResourceProbe,
        policy: AdmissionPolicy | None = None,
    ) -> None:
        self.config = config
        self.queue = queue
        self.probe = probe
        self.policy = policy or AdmissionPolicy()
        self.checkpoint_dir = Path(config.checkpoint_dir)
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)

    def get_checkpoint_path(self, job_id: str) -> Path:
        """Derive the deterministic checkpoint file path for a job."""
        return self.checkpoint_dir / f"{job_id}_checkpoint.json"

    def execute_steps(
        self,
        job: JobRecord,
        total_steps: int,
        step_fn: Callable[[int], dict[str, Any] | None],
        start_step: int = 0,
    ) -> ExecutionResult:
        """Execute a staged sequence of steps, checking for AC disconnect at each boundary.

        If AC power is disconnected:
        - Saves current progress into a checkpoint JSON file.
        - Immediately pauses execution with status PAUSED and a checkpoint
          reason (AC_POWER_DISCONNECTED_CHECKPOINT_SAVED).
        """
        # Guard: ASUS profile strictly cannot import or execute training (JOB-02-AC3)
        if self.config.host_profile == HostProfile.ASUS and is_training_job(job):
            guard_asus_training_import(self.config.host_profile)

        # A persisted worker must keep its queue lease alive while a step runs.
        # Heartbeats use the queue's fresh UTC clock, never a timestamp captured
        # before a potentially long computation.
        self.queue.heartbeat(job.job_id, self.config.worker_id, job.generation)
        heartbeat_stop = Event()
        heartbeat_errors: list[Exception] = []
        heartbeat_interval = min(
            self.config.poll_interval_seconds,
            job.lease_duration_seconds / 3,
        )

        def maintain_lease() -> None:
            while not heartbeat_stop.wait(heartbeat_interval):
                try:
                    self.queue.heartbeat(job.job_id, self.config.worker_id, job.generation)
                except Exception as exc:
                    heartbeat_errors.append(exc)
                    heartbeat_stop.set()

        heartbeat_thread = Thread(target=maintain_lease, daemon=True)
        heartbeat_thread.start()
        last_completed_step = start_step - 1
        last_state: dict[str, Any] | None = None

        try:
            for step_idx in range(start_step, total_steps):
                if heartbeat_errors:
                    raise heartbeat_errors[0]
                reading = self.probe.read()
                if reading.ac_power_connected is False:
                    self.queue.heartbeat(job.job_id, self.config.worker_id, job.generation)
                    return self._trigger_checkpoint_pause(
                        job.job_id, last_completed_step, last_state
                    )

                last_state = step_fn(step_idx)
                last_completed_step = step_idx

                if heartbeat_errors:
                    raise heartbeat_errors[0]
                post_reading = self.probe.read()
                if post_reading.ac_power_connected is False:
                    self.queue.heartbeat(job.job_id, self.config.worker_id, job.generation)
                    return self._trigger_checkpoint_pause(
                        job.job_id, last_completed_step, last_state
                    )

            return ExecutionResult(
                status="SUCCESS",
                reason=None,
                last_completed_step=last_completed_step,
                checkpoint_path=None,
                metrics={"total_completed_steps": total_steps},
            )
        finally:
            heartbeat_stop.set()
            heartbeat_thread.join()
            if heartbeat_errors:
                raise heartbeat_errors[0]

    def _trigger_checkpoint_pause(
        self,
        job_id: str,
        last_completed_step: int,
        last_state: dict[str, Any] | None,
    ) -> ExecutionResult:
        """Save durable checkpoint to disk and emit pause status."""
        checkpoint_path = self.get_checkpoint_path(job_id)
        checkpoint_data = {
            "job_id": job_id,
            "last_completed_step": last_completed_step,
            "state": last_state,
            "saved_at": datetime.now(UTC).isoformat(),
            "reason": "AC_POWER_DISCONNECTED",
        }
        checkpoint_path.write_text(json.dumps(checkpoint_data, indent=2), encoding="utf-8")
        return ExecutionResult(
            status="PAUSED",
            reason="AC_POWER_DISCONNECTED_CHECKPOINT_SAVED",
            last_completed_step=last_completed_step,
            checkpoint_path=checkpoint_path,
        )

    def _load_verified_checkpoint(self, job_id: str, total_steps: int) -> dict[str, Any]:
        """Load a checkpoint and refuse to resume from untrustworthy state.

        A checkpoint decides both which step runs next and whether the workload is
        already finished, so fabricated or stale on-disk state would report a
        SUCCESS that never executed the work or replay step indices that do not
        exist. Anything unprovable is refused rather than acted on.
        """
        checkpoint_path = self.get_checkpoint_path(job_id)
        try:
            data = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CheckpointIntegrityError(
                f"CHECKPOINT_UNREADABLE: {checkpoint_path} cannot be parsed: {exc}"
            ) from exc

        if not isinstance(data, dict):
            raise CheckpointIntegrityError(
                f"CHECKPOINT_UNREADABLE: {checkpoint_path} is not a checkpoint object: "
                f"{type(data).__name__}"
            )

        recorded_job_id = data.get("job_id")
        if recorded_job_id != job_id:
            raise CheckpointIntegrityError(
                f"CHECKPOINT_JOB_ID_MISMATCH: {checkpoint_path} belongs to "
                f"{recorded_job_id!r}, not {job_id!r}"
            )

        last_completed_step = data.get("last_completed_step")
        if isinstance(last_completed_step, bool) or not isinstance(last_completed_step, int):
            raise CheckpointIntegrityError(
                f"CHECKPOINT_STEP_OUT_OF_RANGE: {checkpoint_path} recorded "
                f"last_completed_step={last_completed_step!r} which is not an integer"
            )
        if not -1 <= last_completed_step <= total_steps - 1:
            raise CheckpointIntegrityError(
                f"CHECKPOINT_STEP_OUT_OF_RANGE: {checkpoint_path} recorded "
                f"last_completed_step={last_completed_step} outside "
                f"[-1, {total_steps - 1}] for total_steps={total_steps}"
            )

        return data

    def resume_from_checkpoint(
        self,
        job: JobRecord,
        total_steps: int,
        step_fn: Callable[[int], dict[str, Any] | None],
    ) -> ExecutionResult:
        """Resume execution from the last persisted checkpoint.

        Raises:
            CheckpointIntegrityError: if the persisted checkpoint is unreadable,
                belongs to another job, or records progress outside the workload.
        """
        checkpoint_path = self.get_checkpoint_path(job.job_id)
        if not checkpoint_path.exists():
            return self.execute_steps(job, total_steps, step_fn, start_step=0)

        data = self._load_verified_checkpoint(job.job_id, total_steps)
        next_step = data["last_completed_step"] + 1

        if next_step >= total_steps:
            self.queue.heartbeat(job.job_id, self.config.worker_id, job.generation)
            return ExecutionResult(
                status="SUCCESS",
                reason="ALREADY_COMPLETED",
                last_completed_step=data["last_completed_step"],
                checkpoint_path=checkpoint_path,
            )

        return self.execute_steps(job, total_steps, step_fn, start_step=next_step)


class StepExecutor(Protocol):
    """Pluggable step execution for one claimed job (L4 entry point).

    The worker engine owns leases, heartbeats, checkpoints and fencing; the
    executor owns domain work. No executor is registered by default, so the
    entry point refuses unknown job types instead of inventing execution.
    """

    def total_steps(self, job: JobRecord) -> int:
        ...

    def step(
        self, job: JobRecord, index: int, stop: threading.Event
    ) -> dict[str, Any] | None:
        ...

    def result_artifact(
        self, job: JobRecord, result: ExecutionResult
    ) -> tuple[Path, str] | None:
        """Return (artifact_path, sha256) for a SUCCESS, else None.

        Returning None for a SUCCESS means the run produced no publishable
        artifact, so the job must not complete (fail-closed).
        """


StepExecutorFactory = Callable[[JobRecord], StepExecutor]

_STEP_EXECUTORS: dict[str, StepExecutorFactory] = {}


def register_step_executor(job_type: str, factory: StepExecutorFactory) -> None:
    """Register the executor for one job_type (a future dispatcher sprint)."""
    _STEP_EXECUTORS[job_type] = factory


class _WorkerStopRequested(Exception):
    """Raised when the operator (SIGTERM/SIGINT) stops the run at a boundary."""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run one explicitly claimed research job (L4 worker entry point)."
    )
    parser.add_argument("--queue-db", type=Path, required=True)
    parser.add_argument("--checkpoint-dir", type=Path, required=True)
    parser.add_argument("--worker-id", required=True)
    parser.add_argument("--host-profile", default="LENOVO")
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--poll-interval-seconds", type=float, default=1.0)
    parser.add_argument(
        "--ac-power",
        choices=("connected", "disconnected", "unknown"),
        default="unknown",
        help="operator-declared mains state (no live sensor exists yet; "
        "disconnected pauses at the step boundary with a durable checkpoint)",
    )
    return parser


def _emit(stdout: TextIO, payload: dict[str, Any]) -> None:
    stdout.write(json.dumps(payload) + "\n")


def _record_failure(
    queue: SqliteJobQueue, worker_id: str, job: JobRecord, reason: str
) -> bool:
    """Best-effort FAILED_RETRYABLE marking (R2: never let fail_job break the envelope).

    Returns True when the failure was recorded. A stale/fenced lease means
    another owner already took the job, so losing the marking is reported
    instead of raising.
    """
    try:
        queue.fail_job(job.job_id, worker_id, job.generation, reason, retryable=True)
        return True
    except Exception:
        return False


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO = sys.stdout,
    executors: dict[str, StepExecutorFactory] | None = None,
    stop_event: threading.Event | None = None,
) -> int:
    """Run one explicitly claimed job; never invent execution or SUCCESS."""
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if exc.code is not None else 3

    try:
        profile = HostProfile.parse(args.host_profile)
    except ValueError:
        _emit(stdout, {"ok": False, "error": "UNKNOWN_HOST_PROFILE"})
        return 2

    ac_power = {"connected": True, "disconnected": False, "unknown": None}[
        args.ac_power
    ]
    try:
        queue = SqliteJobQueue(args.queue_db)
        worker = ResearchWorker(
            WorkerConfig(
                worker_id=args.worker_id,
                host_profile=profile,
                checkpoint_dir=args.checkpoint_dir,
                poll_interval_seconds=args.poll_interval_seconds,
            ),
            queue,
            StaticResourceProbe(SystemResourceReading(ac_power_connected=ac_power)),
        )
    except ValueError:
        _emit(stdout, {"ok": False, "error": "INVALID_WORKER_CONFIG"})
        return 2

    try:
        record = queue.get_job(args.job_id)
    except KeyError:
        _emit(stdout, {"ok": False, "error": "JOB_NOT_FOUND"})
        return 2
    except ValueError:
        _emit(stdout, {"ok": False, "error": "JOB_PARAMETERS_CORRUPT"})
        return 2

    if profile == HostProfile.ASUS and is_training_job(record):
        _emit(
            stdout,
            {
                "ok": False,
                "error": "ASUS_TRAINING_PROHIBITED",
                "job_id": record.job_id,
                "job_type": record.job_type,
            },
        )
        return 2

    registry = executors if executors is not None else _STEP_EXECUTORS
    factory = registry.get(record.job_type)
    if factory is None:
        _emit(
            stdout,
            {
                "ok": False,
                "error": f"NO_EXECUTOR_FOR_JOB_TYPE:{record.job_type}",
                "job_id": record.job_id,
            },
        )
        return 2

    claimed = queue.claim_job(args.worker_id, only_job_id=args.job_id)
    if claimed is None:
        _emit(
            stdout,
            {"ok": True, "claimed": False, "reason": "ALREADY_CLAIMED"},
        )
        return 0

    try:
        executor = factory(claimed)
        total_steps = executor.total_steps(claimed)
    except Exception:
        _record_failure(
            queue, args.worker_id, claimed, "EXECUTOR_SETUP_FAILED:factory"
        )
        _emit(stdout, {"ok": False, "error": "EXECUTOR_SETUP_FAILED"})
        return 1
    if (
        isinstance(total_steps, bool)
        or not isinstance(total_steps, int)
        or total_steps < 1
    ):
        _record_failure(
            queue, args.worker_id, claimed, "EXECUTOR_SETUP_FAILED:total_steps"
        )
        _emit(stdout, {"ok": False, "error": "EXECUTOR_SETUP_FAILED"})
        return 1

    stop = stop_event if stop_event is not None else threading.Event()
    try:
        signal.signal(signal.SIGINT, lambda *_: stop.set())
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
    except (ValueError, OSError):
        pass  # not the main thread (tests); an injected stop event still works

    def step_fn(index: int) -> dict[str, Any] | None:
        if stop.is_set():
            raise _WorkerStopRequested()
        return executor.step(claimed, index, stop)

    try:
        result = worker.resume_from_checkpoint(claimed, total_steps, step_fn)
    except _WorkerStopRequested:
        _emit(
            stdout,
            {
                "ok": True,
                "stopped": True,
                "reason": "STOP_REQUESTED",
                "job_id": claimed.job_id,
            },
        )
        return 0
    except Exception as exc:
        # R1: executor errors, corrupt checkpoints and stale-lease heartbeats
        # must all land here as a recorded retryable failure, never as a
        # traceback and never as SUCCESS.
        recorded = _record_failure(
            queue, args.worker_id, claimed, f"EXECUTION_FAILED:{type(exc).__name__}"
        )
        _emit(
            stdout,
            {
                "ok": False,
                "error": "EXECUTION_FAILED",
                "failure_recorded": recorded,
            },
        )
        return 1

    if result.status == "PAUSED":
        _emit(
            stdout,
            {
                "ok": True,
                "paused": True,
                "reason": result.reason,
                "job_id": claimed.job_id,
                "last_completed_step": result.last_completed_step,
            },
        )
        return 0

    if result.status != "SUCCESS":
        _record_failure(
            queue, args.worker_id, claimed,
            f"EXECUTOR_STATUS_NOT_SUCCESS:{result.status}:{result.reason}",
        )
        _emit(stdout, {"ok": False, "error": "EXECUTOR_STATUS_NOT_SUCCESS"})
        return 1

    try:
        artifact = executor.result_artifact(claimed, result)
    except Exception:
        artifact = None
    if artifact is None:
        _record_failure(
            queue, args.worker_id, claimed, "ARTIFACT_MISSING_FROM_EXECUTOR"
        )
        _emit(stdout, {"ok": False, "error": "ARTIFACT_MISSING_FROM_EXECUTOR"})
        return 1

    artifact_path, artifact_hash = artifact
    try:
        queue.complete_job(
            claimed.job_id, args.worker_id, claimed.generation,
            artifact_path=artifact_path, expected_hash=artifact_hash,
        )
    except LeaseFencingError:
        _emit(stdout, {"ok": False, "error": "STALE_LEASE_FENCED"})
        return 1
    except PartialArtifactError:
        _emit(stdout, {"ok": False, "error": "ARTIFACT_PUBLISH_REFUSED"})
        return 1
    except Exception:
        _emit(stdout, {"ok": False, "error": "COMPLETE_FAILED"})
        return 1

    _emit(
        stdout,
        {
            "ok": True,
            "completed": True,
            "job_id": claimed.job_id,
            "steps": result.metrics.get("total_completed_steps", total_steps),
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
