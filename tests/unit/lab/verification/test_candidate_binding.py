"""GAP-3.4 candidate binding: final hashes + thresholds + cost + release provenance."""

from __future__ import annotations

import pytest

from indodax_lab.verification.candidate_binding import (
    CandidateBindingError,
    bind_candidate,
    bind_release_candidates,
    create_sandbox_adoption_record,
    is_activatable,
)


def _payloads(**overrides: object) -> dict:
    base: dict = {
        "model_payload": b"model-bytes-final-v1",
        "feature_payload": b"feature-schema-final-v1",
        "scaler_payload": b"scaler-final-v1",
        "calibrator_payload": b"calibrator-final-v1",
        "threshold_payload": b'{"enter": 0.6, "veto": 0.4}',
        "cost_payload": b"cost-policy-final-v1",
    }
    base.update(overrides)
    return base


def test_bound_candidate_carries_all_final_digests() -> None:
    binding = bind_candidate("BTC-C07", **_payloads())
    assert binding.status == "BOUND"
    assert binding.candidate_id == "BTC-C07"
    for digest in (
        binding.model_digest,
        binding.feature_digest,
        binding.scaler_digest,
        binding.calibrator_digest,
        binding.threshold_digest,
        binding.cost_digest,
    ):
        assert isinstance(digest, str) and len(digest) == 64
    assert is_activatable(binding) is True


def test_missing_scaler_evidence_is_unbound_never_defaults() -> None:
    binding = bind_candidate("ETH-C02", **_payloads(scaler_payload=None))
    assert binding.status == "UNBOUND"
    assert binding.scaler_digest == ""
    assert any("SCALER_IDENTITY_MISSING" in r for r in binding.reasons)
    assert is_activatable(binding) is False
    with pytest.raises(CandidateBindingError, match="UNBOUND"):
        binding.require_bound()


def test_missing_calibrator_evidence_is_unbound() -> None:
    binding = bind_candidate("SOL-C02", **_payloads(calibrator_payload=b""))
    assert binding.status == "UNBOUND"
    assert is_activatable(binding) is False


def test_release_binding_reuses_production_manifest() -> None:
    bound, manifest = bind_release_candidates(
        {"BTC-C07": _payloads(), "ETH-C02": _payloads(), "SOL-C02": _payloads()},
        release_id="rel-gap34-001",
        git_sha="f" * 40,
        author="operator_test",
    )
    assert set(bound) == {"BTC-C07", "ETH-C02", "SOL-C02"}
    assert all(b.status == "BOUND" for b in bound.values())
    assert manifest.release_id == "rel-gap34-001"
    assert set(manifest.candidate_ids) == {"BTC-C07", "ETH-C02", "SOL-C02"}
    assert manifest.pair_owner_map == {
        "BTC/IDR": "BTC-C07",
        "ETH/IDR": "ETH-C02",
        "SOL/IDR": "SOL-C02",
    }


def test_release_binding_with_unbound_candidate_refuses_manifest() -> None:
    with pytest.raises(CandidateBindingError, match="UNBOUND"):
        bind_release_candidates(
            {"BTC-C07": _payloads(scaler_payload=None)},
            release_id="rel-gap34-bad",
            git_sha="f" * 40,
            author="operator_test",
        )


def test_sandbox_adoption_record_only() -> None:
    bound, manifest = bind_release_candidates(
        {"BTC-C07": _payloads()},
        release_id="rel-gap34-adopt",
        git_sha="f" * 40,
        author="operator_test",
    )
    record = create_sandbox_adoption_record(
        bindings=bound,
        manifest=manifest,
        actor="operator_test",
        reason="adopt existing sandbox assets",
        request_origin="sandbox",
    )
    assert record.release_ref == "rel-gap34-adopt"
    assert record.status == "APPROVED"
    with pytest.raises(CandidateBindingError, match="SANDBOX_ONLY"):
        create_sandbox_adoption_record(
            bindings=bound,
            manifest=manifest,
            actor="operator_test",
            reason="no production adoption here",
            request_origin="production",
        )
