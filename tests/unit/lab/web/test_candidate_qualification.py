"""A candidate is never reported qualified without a qualification decision (M3, 2026-12-10)."""

from types import SimpleNamespace

import pytest

from indodax_lab.web import research_services
from indodax_lab.web.research_services import DurableCandidateAdapter


class _Dumpable(SimpleNamespace):
    def model_dump(self, **_: object) -> dict:
        return dict(vars(self))


class _Registry:
    def __init__(self, lifecycle: str) -> None:
        self.lifecycle = lifecycle

    def record(self, candidate_id: str, version: str) -> SimpleNamespace:
        return SimpleNamespace(lifecycle=self.lifecycle, events=())


@pytest.mark.parametrize("lifecycle", ["REGISTERED", "SHADOW_REGISTER", "NOTE", "RETIRE"])
def test_candidate_lifecycle_alone_never_qualifies(monkeypatch, lifecycle: str) -> None:
    monkeypatch.setattr(research_services, "manifest_digest", lambda _: "d" * 64)
    ref = _Dumpable(id="x")
    manifest = _Dumpable(
        candidate_id="cand", version="v1", runtime_plan_ref=ref, pipeline_ref=ref,
        completed_experiment_ref=ref,
    )
    row = DurableCandidateAdapter(_Registry(lifecycle))._manifest_to_dict(manifest)
    assert row["is_qualified"] is False
