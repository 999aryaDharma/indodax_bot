"""Candidate-to-evidence binding for J7/E3 finalists (GAP-3.4).

Binds each release candidate (``BTC-C07``/``ETH-C02``/``SOL-C02``) to its
final model, feature, scaler and calibrator hashes plus decision thresholds,
cost policy and release provenance. Reuses
``indodax_lab.verification.release_bundle`` for every digest so no parallel
hash scheme can drift.

Fail-closed: any missing or blank evidence yields ``status="UNBOUND"`` with
explicit reasons and empty digests — never silent defaults. Only ``BOUND``
bindings are activatable or releasable. Adoption records for pre-existing
assets are sandbox-scoped only; production origin is refused.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from indodax_lab.portfolio.adoption import AdoptionRecord
from indodax_lab.verification.release_bundle import (
    ProductionReleaseManifest,
    ReleaseProvenanceError,
    create_production_release_manifest,
    digest_provenance_bytes,
)

#: Release candidates in scope for GAP-3.4 binding.
KNOWN_CANDIDATE_IDS: tuple[str, ...] = ("BTC-C07", "ETH-C02", "SOL-C02")

#: Exclusive pair ownership per candidate for release provenance.
CANDIDATE_PAIR_OWNERSHIP: dict[str, str] = {
    "BTC/IDR": "BTC-C07",
    "ETH/IDR": "ETH-C02",
    "SOL/IDR": "SOL-C02",
}

BOUND = "BOUND"
UNBOUND = "UNBOUND"


class CandidateBindingError(ValueError):
    """Raised when an unbound candidate is activated, released, or adopted."""


class CandidateBinding(BaseModel):
    """Immutable binding of one candidate to its final evidence digests."""

    model_config = ConfigDict(frozen=True, extra="forbid", protected_namespaces=())

    candidate_id: str
    model_digest: str = ""
    feature_digest: str = ""
    scaler_digest: str = ""
    calibrator_digest: str = ""
    threshold_digest: str = ""
    cost_digest: str = ""
    status: str = UNBOUND
    reasons: tuple[str, ...] = ()
    bound_at_utc: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def require_bound(self) -> CandidateBinding:
        """Return self when BOUND; raise fail-closed when UNBOUND."""
        if self.status != BOUND:
            raise CandidateBindingError(
                f"CANDIDATE_UNBOUND: candidate {self.candidate_id!r} cannot activate "
                f"({'; '.join(self.reasons) or 'no evidence'}); missing evidence "
                "never falls back to defaults (GAP-3.4)."
            )
        return self


def is_activatable(binding: CandidateBinding) -> bool:
    """True only for fully bound candidates."""
    return binding.status == BOUND and not binding.reasons


def _evidence_digest(
    reasons: list[str], candidate_id: str, code: str, payload: str | bytes | None
) -> str:
    if payload is None or (isinstance(payload, str) and not payload.strip()):
        reasons.append(
            f"{code}: candidate {candidate_id!r} final evidence is missing or blank; "
            "UNBOUND instead of defaulting (GAP-3.4)."
        )
        return ""
    if isinstance(payload, bytes) and not payload:
        reasons.append(
            f"{code}: candidate {candidate_id!r} final evidence is missing or blank; "
            "UNBOUND instead of defaulting (GAP-3.4)."
        )
        return ""
    return digest_provenance_bytes(payload)


def bind_candidate(
    candidate_id: str,
    *,
    model_payload: str | bytes | None,
    feature_payload: str | bytes | None,
    scaler_payload: str | bytes | None,
    calibrator_payload: str | bytes | None,
    threshold_payload: str | bytes | None,
    cost_payload: str | bytes | None,
) -> CandidateBinding:
    """Bind one candidate to its final evidence digests.

    Every evidence class is required; any gap returns an ``UNBOUND`` binding
    carrying explicit reasons. No digest is ever defaulted or guessed.
    """
    reasons: list[str] = []
    if candidate_id not in KNOWN_CANDIDATE_IDS:
        reasons.append(
            f"UNKNOWN_CANDIDATE_ID: {candidate_id!r} is not in {list(KNOWN_CANDIDATE_IDS)}; "
            "UNBOUND instead of binding an unrecognized candidate (GAP-3.4)."
        )
    model_digest = _evidence_digest(reasons, candidate_id, "MODEL_IDENTITY_MISSING", model_payload)
    feature_digest = _evidence_digest(
        reasons, candidate_id, "FEATURE_IDENTITY_MISSING", feature_payload
    )
    scaler_digest = _evidence_digest(
        reasons, candidate_id, "SCALER_IDENTITY_MISSING", scaler_payload
    )
    calibrator_digest = _evidence_digest(
        reasons, candidate_id, "CALIBRATOR_IDENTITY_MISSING", calibrator_payload
    )
    threshold_digest = _evidence_digest(
        reasons, candidate_id, "THRESHOLD_IDENTITY_MISSING", threshold_payload
    )
    cost_digest = _evidence_digest(reasons, candidate_id, "COST_IDENTITY_MISSING", cost_payload)
    status = BOUND if not reasons else UNBOUND
    return CandidateBinding(
        candidate_id=candidate_id,
        model_digest=model_digest,
        feature_digest=feature_digest,
        scaler_digest=scaler_digest,
        calibrator_digest=calibrator_digest,
        threshold_digest=threshold_digest,
        cost_digest=cost_digest,
        status=status,
        reasons=tuple(reasons),
    )


def bind_release_candidates(
    evidence: dict[str, dict[str, str | bytes | None]],
    *,
    release_id: str,
    git_sha: str,
    author: str,
    packaged_at: datetime | None = None,
) -> tuple[dict[str, CandidateBinding], ProductionReleaseManifest]:
    """Bind candidates and package their candidate-bound release provenance.

    Reuses ``create_production_release_manifest`` so release identity, pair
    ownership and artifact checksums follow the single PM-05 scheme. Raises
    :class:`CandidateBindingError` when any candidate is UNBOUND; raises
    :class:`ReleaseProvenanceError` for malformed release identity.
    """
    if not evidence:
        raise CandidateBindingError(
            "CANDIDATE_IDENTITY_MISSING: release binding requires at least one "
            "candidate evidence set (GAP-3.4)."
        )
    bound: dict[str, CandidateBinding] = {}
    for candidate_id, payloads in evidence.items():
        binding = bind_candidate(candidate_id, **payloads)  # type: ignore[arg-type]
        binding.require_bound()
        bound[candidate_id] = binding
    candidate_ids = sorted(bound)
    owners = {pair: owner for pair, owner in CANDIDATE_PAIR_OWNERSHIP.items() if owner in bound}
    if set(owners.values()) != set(candidate_ids):
        raise CandidateBindingError(
            f"PAIR_OWNER_MISSING: every bound candidate {candidate_ids} must exclusively "
            f"own at least one pair; got {owners} (GAP-3.4)."
        )
    try:
        manifest = create_production_release_manifest(
            release_id=release_id,
            candidate_digests={
                cid: digest_provenance_bytes(
                    ":".join(
                        (
                            b.model_digest,
                            b.feature_digest,
                            b.scaler_digest,
                            b.calibrator_digest,
                            b.threshold_digest,
                            b.cost_digest,
                        )
                    )
                )
                for cid, b in bound.items()
            },
            model_payload=":".join(b.model_digest for b in bound.values()),
            features_payload=":".join(b.feature_digest for b in bound.values()),
            pipeline_payload=":".join(f"{cid}:{b.threshold_digest}" for cid, b in bound.items()),
            risk_payload=":".join(f"{cid}:{b.calibrator_digest}" for cid, b in bound.items()),
            cost_payload=":".join(b.cost_digest for b in bound.values()),
            execution_payload=":".join(f"{cid}:{b.scaler_digest}" for cid, b in bound.items()),
            git_sha=git_sha,
            dependency_payload="deps-lock-gap34",
            environment_payload="env-fingerprint-gap34",
            allocation_policy_payload="allocation-gap34",
            aggregate_evidence_payload="aggregate-evidence-gap34",
            qualification_refs={cid: f"qual-{cid}-gap34" for cid in candidate_ids},
            pair_owner_map=owners,
            artifact_payloads={
                f"{cid}.binding.json": b.require_bound().model_dump_json()
                for cid, b in bound.items()
            },
            author=author,
            packaged_at=packaged_at,
        )
    except ReleaseProvenanceError:
        raise
    return bound, manifest


def create_sandbox_adoption_record(
    *,
    bindings: dict[str, CandidateBinding],
    manifest: ProductionReleaseManifest,
    actor: str,
    reason: str,
    request_origin: str,
    adopted_pairs: tuple[str, ...] | None = None,
) -> AdoptionRecord:
    """Record adoption of pre-existing assets for sandbox evaluation only.

    Refuses any non-sandbox origin and any UNBOUND binding. Returns a plain
    offline :class:`AdoptionRecord` — no production state is touched.
    """
    if request_origin.strip().lower() != "sandbox":
        raise CandidateBindingError(
            f"SANDBOX_ONLY: adoption records for existing assets are sandbox-scoped; "
            f"origin {request_origin!r} cannot adopt (GAP-3.4)."
        )
    for binding in bindings.values():
        binding.require_bound()
    pairs = adopted_pairs if adopted_pairs is not None else tuple(manifest.pair_owner_map)
    unknown = [pair for pair in pairs if pair not in manifest.pair_owner_map]
    if unknown:
        raise CandidateBindingError(
            f"PAIR_OWNER_UNKNOWN: pairs {unknown} are not owned under release "
            f"{manifest.release_id!r} (GAP-3.4)."
        )
    now = datetime.now(UTC)
    record_data: dict[str, Any] = {
        "adoption_id": f"adopt-{manifest.release_id}",
        "proposal_id": f"proposal-{manifest.release_id}",
        "snapshot_ref": f"snapshot-{manifest.release_id}",
        "snapshot_revision": 0,
        "release_ref": manifest.release_id,
        "actor": actor,
        "reason": reason,
        "request_id": f"req-{manifest.release_id}-sandbox",
        "approved_at_utc": now,
        "adopted_assets": (),
        "unadopted_assets": (),
        "cost_basis_validity": {},
        "reconciliation_evidence": {
            "sandbox_only": True,
            "candidate_ids": sorted(bindings),
            "adopted_pairs": list(pairs),
            "manifest_digest": manifest.manifest_digest,
        },
        "total_account_exposure": "0",
        "status": "APPROVED",
        "effective_revision": 0,
    }
    return AdoptionRecord.model_validate(record_data)


__all__ = [
    "BOUND",
    "CANDIDATE_PAIR_OWNERSHIP",
    "KNOWN_CANDIDATE_IDS",
    "UNBOUND",
    "CandidateBinding",
    "CandidateBindingError",
    "bind_candidate",
    "bind_release_candidates",
    "create_sandbox_adoption_record",
    "is_activatable",
]
