"""Inference in a worker process: a deadline, a memory ceiling, isolation from crashes, named blocks."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.models.registry import FeatureFrame
from indodax_lab.runtime.model_sandbox import (
    IsolationPolicy,
    ModelDeadlineError,
    ModelMemoryError,
    ModelUnavailableError,
    SandboxedPredictor,
    SandboxError,
)

FACTORY = "indodax_lab.runtime.model_sandbox_testing:misbehaving_factory"
REF = ArtifactRef(kind="model", id="M_test", version="1.0.0", sha256="0" * 64)
MANIFEST = SimpleNamespace(model_id="M_test", version="1.0.0", ordered_feature_schema=("a", "b"))
FRAME = FeatureFrame(feature_names=("a", "b"), rows=((1.0, 2.0),))


def _predictor(policy: IsolationPolicy | None = None, **spec) -> SandboxedPredictor:
    return SandboxedPredictor(
        manifest=MANIFEST, model_ref=REF, loader_id="test", spec=spec, factory=FACTORY,
        policy=policy or IsolationPolicy(deadline_ms=2000, memory_mb=400, start_timeout_s=60, cooldown_s=0.2),
    )


@pytest.fixture()
def make():
    created: list[SandboxedPredictor] = []

    def build(policy=None, **spec):
        created.append(_predictor(policy, **spec))
        return created[-1]

    yield build
    for predictor in created:
        predictor.close()


def test_a_prediction_runs_in_another_process_and_reports_its_cost(make) -> None:
    predictor = make()
    assert predictor.predict_proba(FRAME).probabilities == (0.7,)
    report = predictor.describe()
    assert report["calls"] == 1 and report["round_trip_ms"]["p50"] is not None
    assert predictor._process.pid != __import__("os").getpid()  # noqa: SLF001


def test_a_call_over_the_deadline_is_killed_and_named(make) -> None:
    predictor = make(IsolationPolicy(deadline_ms=150, memory_mb=400, start_timeout_s=60, cooldown_s=0.2), delay_ms=1500)
    with pytest.raises(ModelDeadlineError, match="RUNTIME_MODEL_DEADLINE"):
        predictor.predict_proba(FRAME)
    assert predictor.describe()["deadline_kills"] == 1
    assert predictor._process is None  # noqa: SLF001 - the stalled worker is gone


def _wait_for_worker(predictor: SandboxedPredictor, seconds: float = 60.0) -> None:
    import time

    end = time.monotonic() + seconds
    while predictor._process is None and time.monotonic() < end:  # noqa: SLF001
        time.sleep(0.05)


def test_after_a_failure_the_model_cools_down_then_restarts_without_stalling_a_decision(make) -> None:
    import time

    predictor = make(IsolationPolicy(deadline_ms=150, memory_mb=400, start_timeout_s=60, cooldown_s=0.4), delay_ms=1500)
    with pytest.raises(ModelDeadlineError):
        predictor.predict_proba(FRAME)
    with pytest.raises(ModelUnavailableError, match="cooling down"):
        predictor.predict_proba(FRAME)  # no new process is started per bar while it cools down
    time.sleep(0.5)
    started = time.monotonic()
    with pytest.raises(ModelUnavailableError, match="restarting"):
        predictor.predict_proba(FRAME)  # the bar is vetoed at once; the worker comes back in the background
    assert time.monotonic() - started < 1.0
    _wait_for_worker(predictor)
    with pytest.raises(ModelDeadlineError):
        predictor.predict_proba(FRAME)  # restarted, and the same fault is caught again
    assert predictor.describe()["starts"] == 2


def test_a_restart_that_fails_costs_one_cooldown_not_one_spawn_per_bar(make, tmp_path) -> None:
    import time

    marker = tmp_path / "broken"
    predictor = make(
        IsolationPolicy(deadline_ms=2000, memory_mb=400, start_timeout_s=60, cooldown_s=1.0),
        crash=True, fail_load_path=str(marker),
    )
    with pytest.raises(ModelUnavailableError):
        predictor.predict_proba(FRAME)  # the worker crashes mid-call
    marker.write_text("x")  # from now on the model cannot load
    time.sleep(1.1)  # past the cooldown the crash started
    with pytest.raises(ModelUnavailableError, match="restarting"):
        predictor.predict_proba(FRAME)
    predictor._restarter.join(timeout=60)  # noqa: SLF001
    for _ in range(5):  # every bar inside the new cooldown is refused at once, with no process started
        with pytest.raises(ModelUnavailableError, match="cooling down"):
            predictor.predict_proba(FRAME)
    assert predictor.describe()["starts"] == 1


def test_a_late_answer_is_not_used(make) -> None:
    predictor = make(IsolationPolicy(deadline_ms=120, memory_mb=400, start_timeout_s=60, cooldown_s=0.2), delay_ms=400)
    with pytest.raises(ModelDeadlineError):
        predictor.predict_proba(FRAME)
    assert predictor.describe()["deadline_kills"] == 1


def test_a_worker_over_the_memory_ceiling_is_killed(make) -> None:
    predictor = make(IsolationPolicy(deadline_ms=5000, memory_mb=250, start_timeout_s=60, cooldown_s=0.2), alloc_mb=400)
    if not predictor.memory_enforced:
        pytest.skip("this host cannot read process memory")
    with pytest.raises(ModelMemoryError, match="RUNTIME_MODEL_MEMORY"):
        predictor.predict_proba(FRAME)
    assert predictor.describe()["memory_kills"] == 1


def test_a_crashing_model_does_not_take_the_caller_down(make) -> None:
    predictor = make(crash=True)
    with pytest.raises(ModelUnavailableError):
        predictor.predict_proba(FRAME)
    assert predictor._process is None  # noqa: SLF001


def test_a_model_exception_is_reported_not_swallowed(make) -> None:
    predictor = make(**{"raise": True})
    with pytest.raises(SandboxError, match="ValueError"):
        predictor.predict_proba(FRAME)
    assert predictor.describe()["errors"] == 1
    assert predictor._process is not None  # noqa: SLF001 - a model bug does not need a restart


def test_a_model_that_cannot_load_fails_at_construction() -> None:
    with pytest.raises(ModelUnavailableError, match="failed to load"):
        _predictor(fail_load=True)


def test_the_frame_must_match_the_manifest_schema(make) -> None:
    from indodax_lab.models.registry import FeatureSchemaMismatchError

    predictor = make()
    with pytest.raises(FeatureSchemaMismatchError):
        predictor.predict_proba(FeatureFrame(feature_names=("b", "a"), rows=((1.0, 2.0),)))


def test_policy_values_are_validated() -> None:
    for bad in ({"deadline_ms": 0}, {"memory_mb": 0}, {"cooldown_s": -1}):
        with pytest.raises(ValueError, match="ISOLATION_POLICY_INVALID"):
            IsolationPolicy(**bad)


def test_isolation_for_agents_defaults_on_and_can_be_switched_off_or_tuned() -> None:
    from indodax_lab.runtime.model_sandbox import policy_from_env

    assert policy_from_env({}) == IsolationPolicy()
    assert policy_from_env({"MODEL_ISOLATION": "off"}) is None
    tuned = policy_from_env({"MODEL_DEADLINE_MS": "80", "MODEL_MEMORY_MB": "300"})
    assert (tuned.deadline_ms, tuned.memory_mb) == (80.0, 300)
    assert policy_from_env({"MODEL_DEADLINE_MS": "abc"}) == IsolationPolicy()  # never silently dropped
