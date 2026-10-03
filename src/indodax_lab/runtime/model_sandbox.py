"""Run a model's inference in a separate process under a per-call deadline and a memory ceiling (ADR-015).

A veto model can stall (a native library hang), balloon (a bad graph) or crash its interpreter.
In the shared process any of those would take the decision loop down with it. Here the model lives in
a worker process of its own: the parent sends one feature frame, waits at most ``deadline_ms`` and
watches the worker's resident memory while it waits. A breach kills the worker, and the gate turns
that into a named block (no entry), never a silent technical-only entry. A killed worker is not
restarted for ``cooldown_s``, so a model that keeps failing costs nothing per bar.

What is enforced, and what is not:
- Deadline: always (high-resolution monotonic clock, worker killed on expiry).
- Memory: resident-set size of the worker, sampled every ~25 ms while a call runs and once after it,
  from `psutil` or `/proc`. A host that offers neither reports ``memory_enforced = False`` instead
  of pretending. Address-space rlimits are deliberately not used: ONNX Runtime and numpy reserve far
  more virtual memory than they touch.
- The worker is a fresh interpreter (`spawn`): it inherits no open files, locks or state from the
  parent, and it loads the model through the same verified registry path (hash, loader allowlist,
  parity vectors) as the parent would.
"""

from __future__ import annotations

import importlib
import multiprocessing
import os
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.models.registry import FeatureFrame, ModelRegistry, ProbabilityVector

DEFAULT_FACTORY = "indodax_lab.runtime.model_sandbox:registry_factory"
_SAMPLE_SECONDS = 0.025


@dataclass(frozen=True)
class IsolationPolicy:
    deadline_ms: float = 250.0
    memory_mb: int = 512
    start_timeout_s: float = 120.0
    cooldown_s: float = 30.0

    def __post_init__(self) -> None:
        if self.deadline_ms <= 0 or self.memory_mb <= 0 or self.start_timeout_s <= 0 or self.cooldown_s < 0:
            raise ValueError("ISOLATION_POLICY_INVALID")


def policy_from_env(environ: Any) -> IsolationPolicy | None:
    """The isolation in force for long-lived agents, or None when switched off (`MODEL_ISOLATION=off`).

    Defaults to a subprocess with a 250 ms deadline and a 512 MiB ceiling; an unreadable override
    falls back to the defaults rather than silently dropping the isolation.
    """
    if str(environ.get("MODEL_ISOLATION") or "subprocess").strip().lower() in {"off", "0", "false", "none"}:
        return None
    try:
        return IsolationPolicy(
            deadline_ms=float(environ.get("MODEL_DEADLINE_MS") or 250),
            memory_mb=int(environ.get("MODEL_MEMORY_MB") or 512),
        )
    except ValueError:
        return IsolationPolicy()


class SandboxError(RuntimeError):
    code = "RUNTIME_MODEL_SANDBOX"

    def __init__(self, detail: str) -> None:
        super().__init__(f"{self.code}: {detail}")


class ModelDeadlineError(SandboxError):
    code = "RUNTIME_MODEL_DEADLINE"


class ModelMemoryError(SandboxError):
    code = "RUNTIME_MODEL_MEMORY"


class ModelUnavailableError(SandboxError):
    code = "RUNTIME_MODEL_UNAVAILABLE"


def rss_mb(pid: int) -> float | None:
    """Resident memory of a process in MiB, or None when this host cannot tell."""
    try:
        import psutil

        return psutil.Process(pid).memory_info().rss / (1024 * 1024)
    except Exception:  # noqa: BLE001 - absent psutil or a vanished process
        pass
    try:
        with open(f"/proc/{pid}/statm", encoding="ascii") as handle:
            resident_pages = int(handle.read().split()[1])
        return resident_pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024)
    except Exception:  # noqa: BLE001
        return None


# -- worker side -------------------------------------------------------------------------------


def registry_factory(spec: dict[str, Any]) -> Any:
    """Load the registered model exactly as the in-process path does (verified, parity-replayed)."""
    registry = ModelRegistry(Path(spec["registry_root"]))
    ref = ArtifactRef.model_validate(spec["ref"])
    predictor = registry.load_verified(ref)

    class _Handle:
        meta = {
            "sequence_length": predictor.sequence_length,
            "latency_ms": predictor.latency_ms,
            "veto_capable": predictor.veto_capable,
            "feature_set": getattr(predictor._bundle, "feature_set", None),  # noqa: SLF001
        }

        @staticmethod
        def predict(names: Sequence[str], rows: Sequence[Sequence[float]]) -> list[float]:
            frame = FeatureFrame(
                feature_names=tuple(names), rows=tuple(tuple(float(v) for v in row) for row in rows)
            )
            return list(predictor.predict_proba(frame).probabilities)

    return _Handle()


def _worker(conn: Any, factory_path: str, spec: dict[str, Any]) -> None:
    try:
        module_name, _, function = factory_path.partition(":")
        handle = getattr(importlib.import_module(module_name), function)(spec)
        conn.send(("ready", dict(handle.meta)))
    except BaseException as exc:  # noqa: BLE001 - the parent needs the reason, not a dead pipe
        conn.send(("failed", f"{type(exc).__name__}: {exc}"[:300]))
        return
    while True:
        try:
            message = conn.recv()
        except EOFError:
            return
        if message is None:
            return
        names, rows = message
        try:
            conn.send(("ok", [float(p) for p in handle.predict(names, rows)]))
        except BaseException as exc:  # noqa: BLE001
            conn.send(("error", type(exc).__name__))


# -- parent side -------------------------------------------------------------------------------


class SandboxedPredictor:
    """Drop-in for `ModelPredictor` in the gate; inference happens in the worker process."""

    def __init__(
        self,
        *,
        manifest: Any,
        model_ref: ArtifactRef,
        loader_id: str,
        spec: dict[str, Any],
        policy: IsolationPolicy,
        factory: str = DEFAULT_FACTORY,
    ) -> None:
        self._manifest = manifest
        self._model_ref = model_ref
        self._loader_id = loader_id
        self._spec = spec
        self._policy = policy
        self._factory = factory
        self._lock = threading.Lock()
        self._process: Any = None
        self._conn: Any = None
        self._blocked_until = 0.0
        self._closed = False
        self._restarter: threading.Thread | None = None
        self._latencies: list[float] = []
        self._stats = {"calls": 0, "starts": 0, "deadline_kills": 0, "memory_kills": 0, "errors": 0}
        self._peak_rss = 0.0
        self.memory_enforced = rss_mb(os.getpid()) is not None
        self._meta: dict[str, Any] = {}
        self._start()
        # Gate code reads the bundle's feature set through this attribute.
        self._bundle = SimpleNamespace(feature_set=self._meta.get("feature_set"))

    # -- the ModelPredictor surface the gate uses ----------------------------------------------
    @property
    def manifest(self) -> Any:
        return self._manifest

    @property
    def model_ref(self) -> ArtifactRef:
        return self._model_ref

    @property
    def model_id(self) -> str:
        return self._manifest.model_id

    @property
    def loader_id(self) -> str:
        return self._loader_id

    @property
    def sequence_length(self) -> int:
        return int(self._meta.get("sequence_length", 1))

    @property
    def latency_ms(self) -> float:
        return float(self._meta.get("latency_ms", 0.0))

    @property
    def veto_capable(self) -> bool:
        return bool(self._meta.get("veto_capable", True))

    # -- lifecycle -----------------------------------------------------------------------------
    def _spawn(self) -> tuple[Any, Any, dict[str, Any]]:
        """Start a worker and wait for its model to load; kills it and raises on any failure."""
        context = multiprocessing.get_context("spawn")
        parent, child = context.Pipe()
        process = context.Process(
            target=_worker, args=(child, self._factory, self._spec), daemon=True, name="model-sandbox"
        )
        process.start()
        child.close()
        deadline = time.perf_counter() + self._policy.start_timeout_s
        while not parent.poll(0.05):
            if not process.is_alive() or time.perf_counter() > deadline:
                self._kill(process, parent)
                raise ModelUnavailableError(
                    f"{self._manifest.model_id} did not start within {self._policy.start_timeout_s:g} s"
                )
        try:
            kind, payload = parent.recv()
        except (EOFError, OSError):
            self._kill(process, parent)
            raise ModelUnavailableError(f"{self._manifest.model_id} worker died while loading") from None
        if kind != "ready":
            self._kill(process, parent)
            raise ModelUnavailableError(f"{self._manifest.model_id} failed to load: {payload}")
        return process, parent, payload

    def _install(self, process: Any, conn: Any, meta: dict[str, Any]) -> None:
        self._process, self._conn, self._meta = process, conn, meta
        self._stats["starts"] += 1
        self._sample_memory()

    def _start(self) -> None:
        self._install(*self._spawn())

    def _restart_in_background(self) -> None:
        """Bring the worker back without stalling a decision: the caller vetoes until it is ready."""
        try:
            process, conn, meta = self._spawn()
        except Exception:  # noqa: BLE001 - a failed restart costs one cooldown, not one spawn per bar
            with self._lock:
                self._stats["errors"] += 1
                self._blocked_until = time.perf_counter() + self._policy.cooldown_s
            return
        with self._lock:
            if self._closed:
                self._kill(process, conn)
            else:
                self._install(process, conn, meta)

    @staticmethod
    def _kill(process: Any, conn: Any) -> None:
        try:
            if process.is_alive():
                process.kill()
            process.join(timeout=5)
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    def _drop_worker(self) -> None:
        if self._process is not None:
            self._kill(self._process, self._conn)
        self._process = self._conn = None
        self._blocked_until = time.perf_counter() + self._policy.cooldown_s

    def _sample_memory(self) -> float | None:
        if self._process is None:
            return None
        value = rss_mb(self._process.pid)
        if value is not None:
            self._peak_rss = max(self._peak_rss, value)
        return value

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._conn is not None:
                try:
                    self._conn.send(None)
                except Exception:  # noqa: BLE001
                    pass
            self._drop_worker()
            self._blocked_until = float("inf")

    # -- inference -----------------------------------------------------------------------------
    def predict_proba(self, frame: FeatureFrame) -> ProbabilityVector:
        expected = tuple(self._manifest.ordered_feature_schema)
        if tuple(frame.feature_names) != expected:
            from indodax_lab.models.registry import FeatureSchemaMismatchError

            raise FeatureSchemaMismatchError(
                f"frame feature order/schema {tuple(frame.feature_names)} does not match "
                f"manifest schema {expected}"
            )
        with self._lock:
            if self._process is None:
                if time.perf_counter() < self._blocked_until:
                    raise ModelUnavailableError(f"{self.model_id} is cooling down after a failure")
                if self._restarter is None or not self._restarter.is_alive():
                    self._restarter = threading.Thread(
                        target=self._restart_in_background, name="model-sandbox-restart", daemon=True
                    )
                    self._restarter.start()
                raise ModelUnavailableError(f"{self.model_id} is restarting after a failure")
            started = time.perf_counter()
            self._stats["calls"] += 1
            try:
                self._conn.send((list(frame.feature_names), [list(row) for row in frame.rows]))
            except Exception as exc:  # noqa: BLE001 - a dead worker
                self._drop_worker()
                raise ModelUnavailableError(f"{self.model_id} worker is gone ({type(exc).__name__})") from exc
            deadline = started + self._policy.deadline_ms / 1000.0
            next_sample = started
            while not self._poll(min(_SAMPLE_SECONDS, max(0.0, deadline - time.perf_counter()))):
                now = time.perf_counter()
                if not self._process.is_alive():
                    self._drop_worker()
                    raise ModelUnavailableError(f"{self.model_id} worker died during inference")
                if now >= deadline:
                    self._stats["deadline_kills"] += 1
                    self._drop_worker()
                    raise ModelDeadlineError(
                        f"{self.model_id} exceeded the {self._policy.deadline_ms:g} ms deadline"
                    )
                if now >= next_sample:
                    next_sample = now + _SAMPLE_SECONDS
                    self._check_memory()
            try:
                kind, payload = self._conn.recv()
            except (EOFError, OSError) as exc:  # the worker died with its answer unsent
                self._drop_worker()
                raise ModelUnavailableError(f"{self.model_id} worker died during inference") from exc
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            self._latencies.append(elapsed_ms)
            if elapsed_ms > self._policy.deadline_ms:
                # The answer arrived, but late: a late answer is not used (the poll above can win a race).
                self._stats["deadline_kills"] += 1
                self._drop_worker()
                raise ModelDeadlineError(
                    f"{self.model_id} answered in {elapsed_ms:.1f} ms, over the "
                    f"{self._policy.deadline_ms:g} ms deadline"
                )
            self._check_memory()
            if kind != "ok":
                self._stats["errors"] += 1
                raise SandboxError(f"{self.model_id} failed in the worker: {payload}")
            return ProbabilityVector(model_id=self.model_id, probabilities=tuple(payload))

    def _poll(self, timeout: float) -> bool:
        try:
            return bool(self._conn.poll(timeout))
        except (OSError, EOFError):  # Windows raises when the worker died with the pipe open
            self._drop_worker()
            raise ModelUnavailableError(f"{self.model_id} worker died during inference") from None

    def _check_memory(self) -> None:
        value = self._sample_memory()
        if value is not None and value > self._policy.memory_mb:
            self._stats["memory_kills"] += 1
            self._drop_worker()
            raise ModelMemoryError(
                f"{self.model_id} used {value:.0f} MiB, over the {self._policy.memory_mb} MiB ceiling"
            )

    # -- evidence ------------------------------------------------------------------------------
    def describe(self) -> dict[str, Any]:
        ordered = sorted(self._latencies)

        def pick(q: float) -> float | None:
            return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 3) if ordered else None

        return {
            "model": self.model_id,
            "deadline_ms": self._policy.deadline_ms,
            "memory_mb": self._policy.memory_mb,
            "memory_enforced": self.memory_enforced,
            "round_trip_ms": {"p50": pick(0.5), "p95": pick(0.95), "max": pick(1.0)},
            "peak_worker_rss_mb": round(self._peak_rss, 1) if self._peak_rss else None,
            **self._stats,
        }


def isolate(
    registry: ModelRegistry, ref: ArtifactRef, policy: IsolationPolicy, *, factory: str = DEFAULT_FACTORY
) -> SandboxedPredictor:
    """A sandboxed handle on a registered model; the parent never loads the bundle itself."""
    manifest, manifest_ref, loader_id = registry.verified_manifest(ref)
    return SandboxedPredictor(
        manifest=manifest,
        model_ref=manifest_ref,
        loader_id=loader_id,
        spec={"registry_root": str(registry.root), "ref": ref.model_dump(mode="json")},
        policy=policy,
        factory=factory,
    )
