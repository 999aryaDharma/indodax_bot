"""The Models catalog says, per artifact on disk, what it is and exactly why it can or cannot run."""

from __future__ import annotations

from pathlib import Path

import pytest

from indodax_lab.web.catalog_reader import read_model_catalog

ARTIFACTS = Path(__file__).resolve().parents[4] / "models" / "artifacts"


def _row(rows, artifact):
    return next(r for r in rows if r["artifact"] == artifact)


def test_a_converted_xgboost_artifact_is_runnable_when_registered_and_its_library_is_present() -> None:
    rows = read_model_catalog(ARTIFACTS, {"M02_btc_idr"}, runnable_model_ids={"M02_btc_idr"})
    row = _row(rows, "m02_xgboost_btc_idr_v2")
    assert row["state"] == "RUNNABLE" and row["reason"] is None


def test_a_registered_model_whose_runtime_requirement_is_unmet_says_so() -> None:
    rows = read_model_catalog(ARTIFACTS, {"M02_btc_idr"}, runnable_model_ids=set())
    row = _row(rows, "m02_xgboost_btc_idr_v2")
    assert row["state"] == "REGISTERED_NOT_RUNNABLE" and "runtime" in row["reason"].lower()


def test_an_unregistered_xgboost_artifact_points_at_the_conversion() -> None:
    rows = read_model_catalog(ARTIFACTS, set(), runnable_model_ids=set())
    row = _row(rows, "m02_xgboost_eth_idr_v2")
    assert row["state"] == "CONVERTIBLE_NOT_REGISTERED"
    assert "train_first_models.py" in row["reason"]


def test_the_v2_deep_checkpoints_are_not_converted_and_the_reason_is_specific() -> None:
    rows = read_model_catalog(ARTIFACTS, set(), runnable_model_ids=set())
    for artifact in ("d03_resnet_lstm_btc_idr_v2", "d04_itransformer_btc_idr_v2"):
        row = _row(rows, artifact) if any(r["artifact"] == artifact for r in rows) else None
        if row is None:  # the pair checkpoints have no sidecar json, so they are listed by weights
            rows = read_model_catalog(ARTIFACTS, set(), runnable_model_ids=set())
    names = {r["artifact"] for r in rows}
    assert "d03_resnet_lstm_btc_idr_v2" in names
    row = _row(rows, "d03_resnet_lstm_btc_idr_v2")
    assert row["state"] == "NOT_CONVERTED"
    assert "architecture" in row["reason"] and "replicat" in row["reason"]


def test_pickled_checkpoints_are_never_loaded_and_say_so() -> None:
    rows = read_model_catalog(ARTIFACTS, set(), runnable_model_ids=set())
    row = _row(rows, "d03_resnet_lstm_btc_1h_v1")
    assert row["state"] == "NOT_CONVERTED" and "pickle" in row["reason"].lower()


def test_a_registered_model_is_never_assumed_runnable() -> None:
    with pytest.raises(TypeError):
        read_model_catalog(ARTIFACTS, {"M02_sol_idr"})  # type: ignore[call-arg]
    rows = read_model_catalog(ARTIFACTS, {"M02_sol_idr"}, runnable_model_ids=set())
    assert _row(rows, "m02_xgboost_sol_idr_v2")["state"] == "REGISTERED_NOT_RUNNABLE"
