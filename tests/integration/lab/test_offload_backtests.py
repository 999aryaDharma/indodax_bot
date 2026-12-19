"""Backtests finished on the laptop are added to the ASUS Research root, never over it."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from indodax_lab.evaluation.experiment_service import ExperimentService, ResolvedDataset
from scripts import offload_backtests as offload
from tests.integration.lab.test_experiment_lifecycle import (
    _events,
    _manifest,
    _stub_candidate_factory,
    _test_plan,
)


def _service(root: Path) -> ExperimentService:
    (root / "runtime_plans").mkdir(parents=True, exist_ok=True)
    (root / ".namespace").write_text("research\n", encoding="utf-8")
    plan = _test_plan()
    return ExperimentService(
        run_root=root / "experiments",
        queue_path=root / "exp_queue.sqlite",
        clock=lambda: datetime(2026, 1, 1, tzinfo=UTC),
        dataset_resolver=lambda ref: ResolvedDataset(snapshot_id="snap", content_hash="ab" * 32),
        event_resolver=lambda manifest, pair: _events(pair, ["100"] * 3),
        pipeline_resolver=lambda ref: plan,
        candidate_factory=_stub_candidate_factory(plan.plan_digest),
        policy_versions={"risk-v1"},
        risk_stage_factory=lambda _cash: lambda intents, _state: tuple(intents),
    )


def _finished(service: ExperimentService, seed: int) -> str:
    manifest = _manifest(capital=Decimal("10000000"), seed=seed)
    experiment_id = service.create(manifest).experiment_id
    assert service.validate(experiment_id).valid, service.get(experiment_id)
    service.run_backtest(experiment_id)
    assert service.get(experiment_id).status.value == "SUCCESS", service.get(experiment_id)
    return experiment_id


@pytest.fixture
def hosts(tmp_path: Path):  # noqa: ANN201
    laptop, asus = tmp_path / "laptop", tmp_path / "asus"
    there, here = _service(laptop), _service(asus)
    (laptop / "runtime_plans" / "pipe1.json").write_text("{}", encoding="utf-8")
    kept, moved = _finished(here, 1), _finished(there, 2)
    bundle = tmp_path / "bundle"
    offload.pack(laptop, bundle, [moved])
    return asus, bundle, kept, moved


def test_a_finished_run_is_added_and_readable_and_the_rest_is_untouched(hosts) -> None:
    asus, bundle, kept, moved = hosts
    before = _service(asus).get(kept)

    offload.merge(asus, bundle)
    offload.merge(asus, bundle)  # the same bundle again changes nothing

    service = _service(asus)
    assert service.get(kept) == before
    assert service.result(moved).result_digest
    # The stored path itself: packaging a candidate reads it without looking in this root.
    assert Path(service.get(moved).result.artifact_path).is_relative_to(asus)
    assert service.queue.read_result_artifact(f"rw3_{moved}")
    assert (asus / "runtime_plans" / "pipe1.json").is_file()


def test_a_damaged_bundle_or_a_conflict_writes_nothing(hosts) -> None:
    asus, bundle, _kept, moved = hosts
    (asus / "runtime_plans" / "pipe1.json").write_text('{"other": 1}', encoding="utf-8")
    with pytest.raises(SystemExit, match="PLAN_CONFLICT"):
        offload.merge(asus, bundle)

    (asus / "runtime_plans" / "pipe1.json").unlink()
    next((bundle / "experiments" / moved / "results").iterdir()).write_text("{}", encoding="utf-8")
    with pytest.raises(Exception, match="CHECKSUM_MISMATCH"):
        offload.merge(asus, bundle)

    assert not (asus / "experiments" / moved).exists()
    with closing(sqlite3.connect(asus / "experiments" / "experiments.sqlite")) as db:
        assert db.execute("SELECT count(*) FROM experiments").fetchone() == (1,)
