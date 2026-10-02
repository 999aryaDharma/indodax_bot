"""The experiment API must not hand host filesystem paths to the browser."""

from __future__ import annotations

import json
from typing import Any

from indodax_lab.web.research_services import DurableExperimentAdapter

HOST_PATH = r"C:\Users\someone\AppData\Local\Temp\research\experiments\exp_1\results\abc.json"


class Dumpable:
    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data
        for key, value in data.items():
            setattr(self, key, value)

    def model_dump(self, mode: str = "python") -> dict[str, Any]:
        return json.loads(json.dumps(self._data))


class FakeService:
    def get(self, experiment_id: str) -> Dumpable:
        return Dumpable(
            {
                "experiment_id": experiment_id,
                "status": "SUCCESS",
                "result": {
                    "experiment_id": experiment_id,
                    "status": "SUCCESS",
                    "result_digest": "d" * 64,
                    "artifact_path": HOST_PATH,
                    "artifact_sha256": "a" * 64,
                    "children": [],
                },
            }
        )

    def result(self, experiment_id: str) -> Dumpable:
        return Dumpable(
            {
                "experiment_id": experiment_id,
                "status": "SUCCESS",
                "result_digest": "d" * 64,
                "artifact_path": HOST_PATH,
                "artifact_sha256": "a" * 64,
                "children": [],
            }
        )


def test_experiment_record_has_no_host_path() -> None:
    record = DurableExperimentAdapter(service=FakeService()).get("exp_1")

    assert "artifact_path" not in record["result"]
    assert record["result"]["artifact_sha256"] == "a" * 64
    assert "Users" not in json.dumps(record)


def test_results_payload_has_no_host_path_but_keeps_the_checksum() -> None:
    results = DurableExperimentAdapter(service=FakeService()).results("exp_1")

    assert "artifact_path" not in results
    assert results["artifact_sha256"] == "a" * 64
    assert results["result_digest"] == "d" * 64
    assert "Users" not in json.dumps(results)
