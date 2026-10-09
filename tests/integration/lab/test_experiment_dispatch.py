"""APP-07 dispatch boundaries: real temp queue/kernel, explicit fixture inputs."""

import threading
from datetime import timedelta
from decimal import Decimal

import pytest
from test_experiment_lifecycle import (
    NOW,
    PLAN_SEED_DIGEST,
    _events,
    _manifest,
    _ref,
    _service,
    _stub_candidate_factory,
    _test_plan,
)

from indodax_lab.evaluation.experiment_service import ExperimentService, ResolvedDataset
from indodax_lab.orchestration.jobs import JobDefinition


def _validated(service, manifest=None):
    record = service.create(manifest or _manifest())
    assert service.validate(record.experiment_id).valid
    return record.experiment_id


def test_queue_only_reopen_and_explicit_execution(tmp_path):
    calls = []
    factory = _stub_candidate_factory(PLAN_SEED_DIGEST)

    def candidate(plan, pair):
        calls.append(pair)
        return factory(plan, pair)

    service, _ = _service(tmp_path, candidate_factory=candidate)
    experiment_id = _validated(service)
    service.event_source = lambda pair: pytest.fail("queue resolved events")
    job = service.queue_backtest(experiment_id)
    assert job.status == "PENDING"
    assert job.attempts == job.generation == 0
    assert service.get(experiment_id).status == "QUEUED"
    assert service.get(experiment_id).job_id == job.job_id
    assert service.queue_backtest(experiment_id) == job
    assert calls == []
    assert not (tmp_path / "runs" / experiment_id).exists()

    reopened, _ = _service(tmp_path, candidate_factory=candidate)
    reopened.event_source = lambda pair: _events(pair, ["100"])
    executed = reopened.run_queued_backtest(experiment_id)
    assert executed.job_id == job.job_id
    assert executed.status == "SUCCESS"
    assert executed.attempts == 1
    assert calls == ["btc_idr"]
    result = reopened.result(experiment_id)
    assert result.children[0].child_id == f"{experiment_id}:btc_idr"
    assert reopened.run_backtest(experiment_id).attempts == 1


def test_explicit_runner_cannot_submit_missing_job(tmp_path):
    service, _ = _service(tmp_path)
    experiment_id = _validated(service)
    with pytest.raises(ValueError, match="RUN_JOB_MISSING"):
        service.run_queued_backtest(experiment_id)
    assert service.get(experiment_id).status == "VALIDATED"
    with pytest.raises(KeyError):
        service.queue.get_job(f"rw3_{experiment_id}")


@pytest.mark.parametrize("operation", ["edit", "clone"])
@pytest.mark.parametrize("changes", [
    {"name": ""}, {"capital": Decimal("0")}, {"capital": Decimal("NaN")},
    {"capital": Decimal("Infinity")}, {"seed": -1}, {"seed": 1.5},
    {"dataset_ref": {"kind": "dataset", "id": "../outside", "version": "v1", "sha256": "ab" * 32}},
    {"pipeline_ref": {"kind": "pipeline", "id": "p1", "version": "v1", "sha256": "bad"}},
    {"dataset_ref": _ref().model_copy(update={"sha256": "bad"})},
    {"pairs": ()}, {"pairs": ("btc_idr", "btc_idr")}, {"pairs": ("BTC/IDR",)},
])
def test_invalid_mutations_leave_rows_unchanged(tmp_path, operation, changes):
    service, _ = _service(tmp_path)
    original = service.create(_manifest())
    with pytest.raises(ValueError):
        if operation == "edit":
            service.edit(original.experiment_id, **changes)
        else:
            service.clone(original.experiment_id, changes)
    assert service.get(original.experiment_id) == original
    assert service.list_experiments() == [original]


@pytest.mark.parametrize("race", ["cancel", "edit"])
@pytest.mark.parametrize("valid", [True, False])
def test_validation_cannot_publish_over_changed_state_or_inputs(tmp_path, race, valid):
    started, release = threading.Event(), threading.Event()

    def dataset(ref):
        started.set()
        assert release.wait(10)
        if not valid:
            raise ValueError("unresolved fixture")
        return ResolvedDataset(snapshot_id="fixture", content_hash="ab" * 32)

    service, _ = _service(tmp_path)
    service._dataset_resolver = dataset
    original = service.create(_manifest())
    errors = []

    def validate():
        try:
            service.validate(original.experiment_id)
        except ValueError as exc:
            errors.append(str(exc))

    thread = threading.Thread(target=validate)
    thread.start()
    assert started.wait(10)
    if race == "cancel":
        expected = service.cancel(original.experiment_id, "cancel-validation")
    else:
        expected = service.edit(original.experiment_id, dataset_ref=_ref(ident="ds2"))
    release.set()
    thread.join(10)
    assert not thread.is_alive()
    assert service.get(original.experiment_id) == expected
    assert errors == ["VALIDATION_STATE_CHANGED"]


def test_manifest_event_resolver_binds_each_dataset(tmp_path):
    seen = []
    factory = _stub_candidate_factory(PLAN_SEED_DIGEST)

    def candidate(plan, pair):
        runtime = factory(plan, pair)
        evaluate = runtime.evaluate
        runtime.evaluate = lambda event, state: tuple(
            intent.model_copy(update={"limit_price": event.observation.close})
            for intent in evaluate(event, state)
        )
        return runtime

    def events(manifest, pair):
        seen.append((manifest.dataset_ref.id, pair))
        return _events(pair, ["100" if manifest.dataset_ref.id == "ds1" else "110"] * 2)

    service = ExperimentService(
        run_root=tmp_path / "runs", queue_path=tmp_path / "jobs.sqlite",
        clock=lambda: NOW,
        dataset_resolver=lambda ref: ResolvedDataset(snapshot_id=ref.id, content_hash=ref.sha256),
        pipeline_resolver=lambda ref: _test_plan(),
        candidate_factory=candidate,
        policy_versions={"risk-v1"}, event_resolver=events,
        risk_stage_factory=lambda _cash: lambda intents, _state: tuple(intents),
    )
    service.event_source = lambda pair: pytest.fail("legacy source overrides manifest resolver")
    first = _validated(service)
    second_manifest = _manifest().model_copy(update={"dataset_ref": _ref(ident="ds2")})
    second = _validated(service, second_manifest)
    service.queue_backtest(first)
    service.queue_backtest(second)
    assert seen == []
    assert service.run_queued_backtest(first).status == "SUCCESS"
    assert service.run_queued_backtest(second).status == "SUCCESS"
    assert seen == [("ds1", "btc_idr"), ("ds2", "btc_idr")]
    assert service.result(first).result_digest != service.result(second).result_digest


@pytest.mark.parametrize("failure", ["before_submit", "after_submit"])
def test_submission_failure_recovers_one_job_without_claim(tmp_path, monkeypatch, failure):
    service, _ = _service(tmp_path)
    experiment_id = _validated(service)
    real_submit = service.queue.submit_job

    def interrupted(definition):
        if failure == "after_submit":
            real_submit(definition)
        raise RuntimeError("fixture submit interruption")

    monkeypatch.setattr(service.queue, "submit_job", interrupted)
    with pytest.raises(RuntimeError, match="submit interruption"):
        service.queue_backtest(experiment_id)
    assert service.get(experiment_id).status == "VALIDATED"
    reopened, _ = _service(tmp_path)
    job = reopened.queue_backtest(experiment_id)
    assert job.attempts == job.generation == 0
    assert reopened.get(experiment_id).status == "QUEUED"
    assert reopened.queue_backtest(experiment_id) == job


@pytest.mark.parametrize("when", ["before_insert", "after_insert"])
def test_cancel_racing_submission_fences_orphan_job(tmp_path, monkeypatch, when):
    service, _ = _service(tmp_path)
    experiment_id = _validated(service)
    real_submit = service.queue.submit_job

    def cancelled_submission(definition):
        if when == "after_insert":
            job = real_submit(definition)
        service.cancel(experiment_id, "cancel-submit")
        return job if when == "after_insert" else real_submit(definition)

    monkeypatch.setattr(service.queue, "submit_job", cancelled_submission)
    assert service.queue_backtest(experiment_id) is None
    assert service.get(experiment_id).status == "CANCELLED"
    job = service.queue.get_job(f"rw3_{experiment_id}")
    assert job.status == "CANCELLED"
    assert job.attempts == 0
    with pytest.raises(ValueError, match="RUN_CANCELLED"):
        service.run_queued_backtest(experiment_id)


def test_cancel_after_unpublished_submission_fences_job(tmp_path, monkeypatch):
    service, _ = _service(tmp_path)
    experiment_id = _validated(service)
    real_put = service._experiments.put

    def interrupted(*args, **kwargs):
        raise RuntimeError("catalog interruption")

    monkeypatch.setattr(service._experiments, "put", interrupted)
    with pytest.raises(RuntimeError, match="catalog interruption"):
        service.queue_backtest(experiment_id)
    monkeypatch.setattr(service._experiments, "put", real_put)
    assert service.get(experiment_id).job_id is None
    service.cancel(experiment_id, "cancel-unpublished")
    assert service.queue.get_job(f"rw3_{experiment_id}").status == "CANCELLED"


def test_explicit_runner_preserves_foreign_lease(tmp_path):
    service, now = _service(tmp_path)
    experiment_id = _validated(service)
    job = service.queue_backtest(experiment_id)
    claimed = service.queue.claim_job("foreign-runner", as_of=now[0], only_job_id=job.job_id)
    assert service.run_queued_backtest(experiment_id) == claimed
    assert service.get(experiment_id).status == "QUEUED"
    assert service.queue.get_job(job.job_id) == claimed


def test_dispatch_rejects_foreign_job_identity(tmp_path):
    service, _ = _service(tmp_path)
    experiment_id = _validated(service)
    service.queue.submit_job(JobDefinition(
        job_id=f"rw3_{experiment_id}", job_type="other", recipe_hash="other",
        input_ids=[], parameters={"experiment_id": "other"}, created_at=NOW,
    ))
    with pytest.raises(ValueError, match="RUN_JOB_IDENTITY_MISMATCH"):
        service.queue_backtest(experiment_id)
    assert service.get(experiment_id).status == "VALIDATED"
    assert service.queue.get_job(f"rw3_{experiment_id}").attempts == 0


def test_explicit_runner_retry_retains_child_identity_and_attempts(tmp_path):
    service, now = _service(tmp_path, candidate_factory=_stub_candidate_factory(PLAN_SEED_DIGEST))
    experiment_id = _validated(service)
    job = service.queue_backtest(experiment_id)
    service.event_source = lambda pair: []
    failed = service.run_queued_backtest(experiment_id)
    assert failed.status == "FAILED_RETRYABLE"
    first = service.result(experiment_id)
    now[0] += timedelta(seconds=300)
    service.event_source = lambda pair: _events(pair, ["100"])
    assert service.queue_backtest(experiment_id).job_id == job.job_id
    success = service.run_queued_backtest(experiment_id)
    assert success.status == "SUCCESS"
    assert success.attempts == 2
    assert service.result(experiment_id).children[0].child_id == first.children[0].child_id


def test_cancel_racing_catalog_queue_publication_finishes_cancel(tmp_path, monkeypatch):
    service, _ = _service(tmp_path)
    experiment_id = _validated(service)
    real_put = service._experiments.put
    raced = False

    def publish_before_cancel(record, *args, **kwargs):
        nonlocal raced
        if record.status == "CANCELLED" and not raced:
            raced = True
            service.queue_backtest(experiment_id)
        return real_put(record, *args, **kwargs)

    monkeypatch.setattr(service._experiments, "put", publish_before_cancel)
    assert service.cancel(experiment_id, "race-catalog").status == "CANCELLED"
    assert service.cancel(experiment_id, "race-catalog").status == "CANCELLED"
    assert service.queue.get_job(f"rw3_{experiment_id}").status == "CANCELLED"


def test_explicit_execution_cancel_fences_publication(tmp_path):
    service, _ = _service(tmp_path, candidate_factory=_stub_candidate_factory(PLAN_SEED_DIGEST))
    experiment_id = _validated(service)
    job = service.queue_backtest(experiment_id)
    started, release = threading.Event(), threading.Event()

    def events(pair):
        started.set()
        assert release.wait(10)
        return _events(pair, ["100"])

    service.event_source = events
    results = []
    thread = threading.Thread(
        target=lambda: results.append(service.run_queued_backtest(experiment_id))
    )
    thread.start()
    assert started.wait(10)
    service.cancel(experiment_id, "cancel-execution")
    release.set()
    thread.join(10)
    assert not thread.is_alive()
    assert results == [None]
    assert service.get(experiment_id).status == "CANCELLED"
    assert service.queue.get_job(job.job_id).status == "CANCELLED"
    assert not (tmp_path / "runs" / experiment_id / "results").exists()


def test_recover_queue_publication_without_reexecuting(tmp_path, monkeypatch):
    service, _ = _service(tmp_path, candidate_factory=_stub_candidate_factory(PLAN_SEED_DIGEST))
    experiment_id = _validated(service)
    job = service.queue_backtest(experiment_id)
    service.event_source = lambda pair: _events(pair, ["100"])

    def interrupted_catalog(*args, **kwargs):
        raise RuntimeError("fixture catalog publication crash")

    monkeypatch.setattr(service, "_store_result", interrupted_catalog)
    assert service.run_queued_backtest(experiment_id) is None
    published = service.queue.get_job(job.job_id)
    assert published.status == "SUCCESS"
    assert service.get(experiment_id).status == "RUNNING"
    reopened, _ = _service(tmp_path)
    reopened.event_source = lambda pair: pytest.fail("recovery reexecuted trial")
    assert reopened.run_queued_backtest(experiment_id) == published
    assert reopened.result(experiment_id).artifact_path == published.result_artifact_path
    assert reopened.get(experiment_id).status == "SUCCESS"


@pytest.mark.parametrize("interruption", ["queue_fence", "catalog_write"])
@pytest.mark.parametrize("running", [False, True])
def test_cancel_same_key_reopen_resumes_interrupted_effects(
    tmp_path, monkeypatch, interruption, running
):
    service, _ = _service(tmp_path)
    experiment_id = _validated(service)
    submitted = service.queue_backtest(experiment_id)
    if running:
        before = service.queue.claim_job(
            "fixture-runner", as_of=NOW, only_job_id=submitted.job_id
        )
    else:
        before = submitted

    def interrupted(*args, **kwargs):
        raise RuntimeError("fixture cancellation persistence interruption")

    if interruption == "queue_fence":
        monkeypatch.setattr(service.queue, "cancel_job", interrupted)
    else:
        monkeypatch.setattr(service._experiments, "put", interrupted)
    with pytest.raises(RuntimeError, match="cancellation persistence interruption"):
        service.cancel(experiment_id, "durable-cancel-request")
    assert service.get(experiment_id).status == "QUEUED"
    halfway = service.queue.get_job(submitted.job_id)
    assert halfway.status == (before.status if interruption == "queue_fence" else "CANCELLED")

    reopened, _ = _service(tmp_path)
    cancelled = reopened.cancel(experiment_id, "durable-cancel-request")
    assert cancelled.status == "CANCELLED"
    fenced = reopened.queue.get_job(submitted.job_id)
    assert fenced.status == "CANCELLED"
    assert fenced.attempts == before.attempts
    assert fenced.generation == before.generation + int(running)
    assert reopened.cancel(experiment_id, "durable-cancel-request") == cancelled
    assert reopened.queue.get_job(submitted.job_id) == fenced
    assert sum(item["status"] == "CANCELLED" for item in cancelled.history) == 1
    with pytest.raises(ValueError, match="RUN_CANCELLED"):
        reopened.run_queued_backtest(experiment_id)


@pytest.mark.parametrize("catalog_complete", [True, False])
def test_cancel_same_key_never_undoes_success_publication(tmp_path, monkeypatch, catalog_complete):
    service, _ = _service(tmp_path, candidate_factory=_stub_candidate_factory(PLAN_SEED_DIGEST))
    experiment_id = _validated(service)
    service.event_source = lambda pair: _events(pair, ["100"])
    if not catalog_complete:
        def interrupted(*args, **kwargs):
            raise RuntimeError("fixture catalog publication crash")

        monkeypatch.setattr(service, "_store_result", interrupted)
    service.run_backtest(experiment_id)
    published = service.queue.get_job(f"rw3_{experiment_id}")
    assert published.status == "SUCCESS"
    with pytest.raises(ValueError, match="TERMINAL_CANCEL_REJECTED"):
        service.cancel(experiment_id, "rejected-terminal-request")
    reopened, _ = _service(tmp_path)
    with pytest.raises(ValueError, match="TERMINAL_CANCEL_REJECTED"):
        reopened.cancel(experiment_id, "rejected-terminal-request")
    assert reopened.get(experiment_id).status == ("SUCCESS" if catalog_complete else "RUNNING")
    assert reopened.queue.get_job(published.job_id) == published


def test_cancel_same_key_cannot_cancel_different_experiment(tmp_path):
    service, _ = _service(tmp_path)
    first, second = _validated(service), _validated(service)
    service.queue_backtest(first)
    untouched = service.queue_backtest(second)
    service.cancel(first, "exclusive-cancel-request")
    reopened, _ = _service(tmp_path)
    with pytest.raises(ValueError, match="REQUEST_ID_CONFLICT"):
        reopened.cancel(second, "exclusive-cancel-request")
    assert reopened.get(second).status == "QUEUED"
    assert reopened.queue.get_job(untouched.job_id) == untouched
