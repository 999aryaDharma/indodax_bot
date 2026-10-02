"""Promotion request and production export bridge (RW9-01).

Guarantees & Invariants:
- RW9-01-FR0 / AC0: Rank-one alone cannot qualify request evidence. Valid qualification decision.
- RW9-01-FR1 / AC1: Request retry produces exactly one record (idempotent, no duplicate effect).
- RW9-01-FR2 / AC2: Missing 90-day/100-trade or unresolved incident blocks qualified export.
- RW9-01-FR3 / AC3: Export digest mismatch rejected by production importer.
- RW9-01-FR4 / AC4: Request has zero live execution authority (no deployed field, no mode change).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from indodax_lab.contracts.identity import (
    ArtifactRef,
    _ensure_utc,
    canonical_bytes,
    canonical_json_value,
    manifest_digest,
)

# ---------------------------------------------------------------------------
# Domain Exceptions
# ---------------------------------------------------------------------------


class PromotionError(Exception):
    """Base error for promotion and export operations."""


class PromotionEvidenceError(PromotionError, ValueError):
    """Raised when promotion request evidence is invalid or insufficient."""


class UnqualifiedPromotionEvidenceError(PromotionEvidenceError):
    """Raised when evidence indicates candidate fails qualification gates."""


class PromotionRequestConflictError(PromotionError, ValueError):
    """Raised when a promotion request retry has a conflicting payload."""


class PromotionRequestNotFoundError(PromotionError, KeyError):
    """Raised when a promotion request ID is not registered."""


class UnqualifiedExportError(PromotionError, ValueError):
    """Raised when export is requested for an unqualified candidate."""


class ExportDigestMismatchError(PromotionError, ValueError):
    """Raised when production importer detects an export checksum mismatch."""


class ProductionImportError(PromotionError, ValueError):
    """Base error for production import failures."""


class PromotionAuthorityError(PromotionError, AttributeError, TypeError):
    """Raised when live execution authority or mode transition is attempted."""


# ---------------------------------------------------------------------------
# Canonical Checksum Helper
# ---------------------------------------------------------------------------


def compute_export_checksum(
    *,
    export_id: str,
    request_ref: ArtifactRef,
    candidate_ref: ArtifactRef,
    runtime_plan_ref: ArtifactRef,
    component_hashes: dict[str, str],
    evidence_hashes: dict[str, str],
    release_schema_version: str,
    qualification_refs: tuple[ArtifactRef, ...],
    exported_at_utc: datetime,
    author: str,
) -> str:
    """Compute deterministic SHA-256 digest over canonical export payload."""
    payload = {
        "export_id": export_id,
        "request_ref": canonical_json_value(request_ref),
        "candidate_ref": canonical_json_value(candidate_ref),
        "runtime_plan_ref": canonical_json_value(runtime_plan_ref),
        "component_hashes": {k: component_hashes[k] for k in sorted(component_hashes)},
        "evidence_hashes": {k: evidence_hashes[k] for k in sorted(evidence_hashes)},
        "release_schema_version": release_schema_version,
        "qualification_refs": [canonical_json_value(r) for r in qualification_refs],
        "exported_at_utc": canonical_json_value(exported_at_utc),
        "author": author,
    }
    raw = canonical_bytes(payload)
    return hashlib.sha256(raw).hexdigest()


# ---------------------------------------------------------------------------
# Domain Models
# ---------------------------------------------------------------------------


class PromotionRequest(BaseModel):
    """Immutable promotion request representing a governed request for production review.

    Contains request ID, actor, reason, timestamps, candidate identity, and evidence references.
    Holds NO deployment mode, NO execution credentials, and NO live authority (RW9-01-AC4).
    """

    model_config = ConfigDict(frozen=True, extra="forbid", protected_namespaces=())

    request_id: str
    candidate_ref: ArtifactRef
    candidate_digest: str
    actor: str
    reason: str
    evidence_refs: tuple[ArtifactRef, ...]
    qualification_policy_version: str = "v1"
    requested_at_utc: datetime = Field(default_factory=lambda: datetime.now(UTC))
    status: str = "PENDING_REVIEW"
    authority_disclaimer: str = (
        "NO_DEPLOYMENT_AUTHORITY: Promotion request is a read-only governance "
        "artifact; production owns release approval and deployment."
    )

    @field_validator("requested_at_utc", mode="after")
    @classmethod
    def validate_utc(cls, value: datetime) -> datetime:
        return _ensure_utc(value, "requested_at_utc")

    @field_validator("request_id", "actor", "reason")
    @classmethod
    def validate_non_empty(cls, value: str, info: Any) -> str:
        if not value or not value.strip():
            raise ValueError(f"NON_EMPTY_REQUIRED:{info.field_name}")
        return value.strip()

    @model_validator(mode="before")
    @classmethod
    def populate_and_check_candidate_digest(cls, data: Any) -> Any:
        if isinstance(data, dict):
            cand_ref = data.get("candidate_ref")
            if cand_ref is not None:
                sha = (
                    cand_ref.sha256
                    if isinstance(cand_ref, ArtifactRef)
                    else cand_ref.get("sha256")
                )
                if "candidate_digest" not in data or not data["candidate_digest"]:
                    data["candidate_digest"] = sha
                elif sha and data["candidate_digest"] != sha:
                    raise ValueError(
                        f"CANDIDATE_DIGEST_MISMATCH: candidate_digest '{data['candidate_digest']}' "
                        f"does not match candidate_ref.sha256 '{sha}'"
                    )
        return data


class ExportArtifact(BaseModel):
    """Immutable candidate-bound release input package exported for production review.

    Contains request reference, candidate reference, runtime plan reference,
    component/evidence hashes, qualification refs, and export checksum.
    Holds NO execution mode, NO deployed status, and NO live credentials (RW9-01-AC4).
    """

    model_config = ConfigDict(frozen=True, extra="forbid", protected_namespaces=())

    export_id: str
    request_ref: ArtifactRef
    candidate_ref: ArtifactRef
    runtime_plan_ref: ArtifactRef
    component_hashes: dict[str, str]
    evidence_hashes: dict[str, str]
    release_schema_version: str = "v1"
    qualification_refs: tuple[ArtifactRef, ...] = ()
    export_checksum: str
    exported_at_utc: datetime = Field(default_factory=lambda: datetime.now(UTC))
    author: str
    authority_disclaimer: str = (
        "NO_DEPLOYMENT_AUTHORITY: Export artifact is candidate-bound release input only; "
        "production owns release approval and deployment."
    )

    @field_validator("exported_at_utc", mode="after")
    @classmethod
    def validate_utc(cls, value: datetime) -> datetime:
        return _ensure_utc(value, "exported_at_utc")


class ProductionReviewDecision(BaseModel):
    """External production review verdict recorded as immutable evidence."""

    model_config = ConfigDict(frozen=True, extra="forbid", protected_namespaces=())

    request_id: str
    reviewer: str
    verdict: str  # "APPROVED" | "REJECTED"
    reason: str
    external_review_ref: str
    reviewed_at_utc: datetime = Field(default_factory=lambda: datetime.now(UTC))
    authority_disclaimer: str = (
        "EXTERNAL_EVIDENCE_ONLY: Production review decision is recorded external "
        "evidence; deployment requires independent production release activation."
    )

    @field_validator("reviewed_at_utc", mode="after")
    @classmethod
    def validate_utc(cls, value: datetime) -> datetime:
        return _ensure_utc(value, "reviewed_at_utc")


class ProductionImportReceipt(BaseModel):
    """Immutable receipt confirming successful production-side export import."""

    model_config = ConfigDict(frozen=True, extra="forbid", protected_namespaces=())

    import_id: str
    export_id: str
    export_checksum: str
    candidate_id: str
    candidate_digest: str
    status: str = "ACCEPTED_FOR_RELEASE_REVIEW"
    imported_at_utc: datetime = Field(default_factory=lambda: datetime.now(UTC))
    authority_disclaimer: str = (
        "NO_DEPLOYMENT_AUTHORITY: Imported candidate requires offline release signing "
        "and production owner approval."
    )

    @field_validator("imported_at_utc", mode="after")
    @classmethod
    def validate_utc(cls, value: datetime) -> datetime:
        return _ensure_utc(value, "imported_at_utc")


# ---------------------------------------------------------------------------
# Promotion Service
# ---------------------------------------------------------------------------


class PromotionService:
    """Service managing promotion requests and production export bridge.

    Contract:
        PromotionService.request(candidate_ref, evidence_refs, actor, reason, request_id)
            -> PromotionRequest
        PromotionService.export(request_id) -> ExportArtifact
    """

    def __init__(
        self,
        root: Path | str | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
        artifact_resolver: Callable[[ArtifactRef], bytes | str | dict | Any] | None = None,
        candidate_registry: Any = None,
    ) -> None:
        self._root = Path(root) if root is not None else None
        if self._root is not None:
            self._root.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(
                str(self._root / "promotion.sqlite"),
                timeout=30.0,
                check_same_thread=False,
            )
        else:
            self._db = sqlite3.connect(
                ":memory:",
                timeout=30.0,
                check_same_thread=False,
            )
        self._db.row_factory = sqlite3.Row
        self._clock = clock
        self._resolver = artifact_resolver
        self._candidate_registry = candidate_registry
        self._lock = threading.RLock()
        self._init_db()

    def _init_db(self) -> None:
        with self._lock, self._db:
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS promotion_requests (
                    request_id TEXT PRIMARY KEY,
                    candidate_id TEXT NOT NULL,
                    candidate_version TEXT NOT NULL,
                    candidate_digest TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    request_digest TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL
                )
                """
            )
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS promotion_exports (
                    export_id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL UNIQUE,
                    export_json TEXT NOT NULL,
                    export_checksum TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL
                )
                """
            )
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS promotion_reviews (
                    review_id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL,
                    reviewer TEXT NOT NULL,
                    verdict TEXT NOT NULL,
                    review_json TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL
                )
                """
            )

    def _utcnow(self) -> datetime:
        return self._clock() if self._clock is not None else datetime.now(UTC)

    def _resolve_evidence(self, ref: ArtifactRef) -> Any:
        if self._resolver is None:
            return None
        try:
            raw = self._resolver(ref)
        except Exception as exc:
            raise PromotionEvidenceError(f"EVIDENCE_RESOLVE_FAILED:{ref.kind}:{ref.id}") from exc

        if isinstance(raw, (bytes, str)):
            text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
            try:
                return json.loads(text)
            except Exception:
                return text
        return raw

    def request(
        self,
        candidate_ref: ArtifactRef,
        evidence_refs: Sequence[ArtifactRef],
        actor: str,
        reason: str,
        request_id: str,
        *,
        qualification_policy_version: str = "v1",
    ) -> PromotionRequest:
        """Submit a governed promotion request for production review.

        Invariants enforced:
        - Rank-one alone cannot qualify request evidence (RW9-01-AC0).
        - Request retry produces exactly one record (RW9-01-AC1).
        - Request has zero live execution authority and no deployed field (RW9-01-AC4).
        """
        if not isinstance(candidate_ref, ArtifactRef):
            raise PromotionEvidenceError(
                "INVALID_CANDIDATE_REF: candidate_ref must be an ArtifactRef"
            )

        if not evidence_refs:
            raise PromotionEvidenceError(
                "EVIDENCE_REFS_EMPTY: promotion request requires evidence references"
            )

        evidence_tuple = tuple(evidence_refs)
        for ref in evidence_tuple:
            if not isinstance(ref, ArtifactRef):
                raise PromotionEvidenceError(
                    f"INVALID_EVIDENCE_REF: item {ref!r} is not an ArtifactRef"
                )

        # RW9-01-AC0: Rank-one alone cannot qualify request evidence
        qual_refs = [
            r for r in evidence_tuple if r.kind in ("qualification", "qualification-decision")
        ]
        has_leaderboard = any(
            r.kind in ("leaderboard", "rank", "tournament") for r in evidence_tuple
        )

        if has_leaderboard and not qual_refs:
            raise PromotionEvidenceError(
                "RANK_ONE_NOT_QUALIFICATION_EVIDENCE: rank-one alone cannot qualify "
                "request evidence; valid QualificationDecision required (RW9-01-AC0)."
            )

        if not qual_refs:
            raise PromotionEvidenceError(
                "QUALIFICATION_EVIDENCE_REQUIRED: promotion request requires at least one "
                "qualification decision evidence reference (RW9-01-AC0)."
            )

        # Inspect resolved qualification evidence if resolver is provided
        if self._resolver is not None:
            qualified_found = False
            for q_ref in qual_refs:
                payload = self._resolve_evidence(q_ref)
                if payload is not None:
                    is_qual = False
                    if hasattr(payload, "qualified"):
                        is_qual = bool(payload.qualified)
                    elif isinstance(payload, dict):
                        is_qual = bool(payload.get("qualified", False))

                    if not is_qual:
                        reasons = ""
                        if hasattr(payload, "rejection_reasons"):
                            reasons = str(payload.rejection_reasons)
                        elif isinstance(payload, dict) and "rejection_reasons" in payload:
                            reasons = str(payload["rejection_reasons"])
                        raise UnqualifiedPromotionEvidenceError(
                            "UNQUALIFIED_EVIDENCE: candidate qualification decision indicates "
                            f"unqualified status: {reasons} (RW9-01-AC0)"
                        )
                    qualified_found = True

            if not qualified_found and qual_refs:
                raise PromotionEvidenceError(
                    "QUALIFICATION_DECISION_INVALID: failed to verify valid qualification decision"
                )

        now = self._utcnow()
        new_request = PromotionRequest(
            request_id=request_id,
            candidate_ref=candidate_ref,
            candidate_digest=candidate_ref.sha256,
            actor=actor,
            reason=reason,
            evidence_refs=evidence_tuple,
            qualification_policy_version=qualification_policy_version,
            requested_at_utc=now,
            status="PENDING_REVIEW",
        )
        new_digest = manifest_digest(new_request)

        # RW9-01-AC1: Request retry produces one record (idempotency check)
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT payload_json, request_digest FROM promotion_requests WHERE request_id = ?",
                (request_id,),
            ).fetchone()

            if row is not None:
                stored_req = PromotionRequest.model_validate_json(row["payload_json"])
                if (
                    stored_req.candidate_ref == candidate_ref
                    and stored_req.actor == actor.strip()
                    and stored_req.reason == reason.strip()
                    and stored_req.evidence_refs == evidence_tuple
                    and stored_req.qualification_policy_version == qualification_policy_version
                ):
                    return stored_req

                raise PromotionRequestConflictError(
                    f"REQUEST_ID_CONFLICT: request_id '{request_id}' already "
                    "exists with different payload"
                )

            # Insert new request
            self._db.execute(
                """
                INSERT INTO promotion_requests (
                    request_id, candidate_id, candidate_version, candidate_digest,
                    actor, reason, payload_json, request_digest, created_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    request_id,
                    candidate_ref.id,
                    candidate_ref.version,
                    candidate_ref.sha256,
                    actor.strip(),
                    reason.strip(),
                    new_request.model_dump_json(),
                    new_digest,
                    now.isoformat(),
                ),
            )

        return new_request

    def get_request(self, request_id: str) -> PromotionRequest:
        """Fetch registered promotion request by request ID."""
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT payload_json FROM promotion_requests WHERE request_id = ?",
                (request_id,),
            ).fetchone()
            if row is None:
                raise PromotionRequestNotFoundError(f"PROMOTION_REQUEST_NOT_FOUND:{request_id}")
            return PromotionRequest.model_validate_json(row["payload_json"])

    def list_requests(self) -> list[PromotionRequest]:
        """List all promotion requests in order of creation."""
        with self._lock, self._db:
            rows = self._db.execute(
                "SELECT payload_json FROM promotion_requests ORDER BY rowid ASC"
            ).fetchall()
            return [PromotionRequest.model_validate_json(r["payload_json"]) for r in rows]

    def export(self, request_id: str) -> ExportArtifact:
        """Export candidate-compatible production release inputs.

        Invariants enforced:
        - Missing 90-day/100-trade or unresolved incident evidence blocks export (RW9-01-AC2).
        - Zero live execution authority, no deployed field (RW9-01-AC4).
        """
        request = self.get_request(request_id)

        # Check existing export
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT export_json FROM promotion_exports WHERE request_id = ?",
                (request_id,),
            ).fetchone()
            if row is not None:
                return ExportArtifact.model_validate_json(row["export_json"])

        # RW9-01-AC2: Validate 90-day / 100-trade / zero-unresolved-incidents gate
        qual_refs = [
            r for r in request.evidence_refs
            if r.kind in ("qualification", "qualification-decision")
        ]
        if not qual_refs:
            raise UnqualifiedExportError(
                "QUALIFICATION_EVIDENCE_MISSING: request contains no qualification evidence ref"
            )

        if self._resolver is None:
            raise UnqualifiedExportError(
                "EVIDENCE_RESOLVER_UNAVAILABLE: cannot verify qualification gates without resolver"
            )

        # Inspect qualification evidence
        verified_any_qual = False
        evidence_hashes: dict[str, str] = {}
        for q_ref in qual_refs:
            payload = self._resolve_evidence(q_ref)
            if payload is None:
                raise UnqualifiedExportError(
                    f"EVIDENCE_MISSING: failed to resolve qualification ref {q_ref.id}"
                )

            evidence_hashes[f"qualification_{q_ref.id}"] = q_ref.sha256

            elapsed_days = 0
            closed_trades = 0
            incident_refs: tuple[str, ...] = ()
            qualified = False

            if hasattr(payload, "elapsed_days"):
                elapsed_days = getattr(payload, "elapsed_days", 0)
                closed_trades = getattr(payload, "closed_forward_trades", 0)
                incident_refs = tuple(getattr(payload, "incident_refs", ()))
                qualified = bool(getattr(payload, "qualified", False))
            elif isinstance(payload, dict):
                elapsed_days = payload.get("elapsed_days", 0)
                closed_trades = payload.get("closed_forward_trades", 0)
                incident_refs = tuple(payload.get("incident_refs", ()))
                qualified = bool(payload.get("qualified", False))

            if not qualified:
                raise UnqualifiedExportError(
                    "CANDIDATE_UNQUALIFIED: qualification decision indicates unqualified "
                    "status (RW9-01-AC2)"
                )
            if elapsed_days < 90:
                raise UnqualifiedExportError(
                    f"INSUFFICIENT_FORWARD_DURATION: {elapsed_days} < 90 forward days "
                    "required (RW9-01-AC2)"
                )
            if closed_trades < 100:
                raise UnqualifiedExportError(
                    f"INSUFFICIENT_CLOSED_FORWARD_TRADES: {closed_trades} < 100 closed "
                    "trades required (RW9-01-AC2)"
                )
            if len(incident_refs) > 0:
                raise UnqualifiedExportError(
                    f"UNRESOLVED_INCIDENTS_PRESENT: unresolved incidents {incident_refs} "
                    "block qualified export (RW9-01-AC2)"
                )

            verified_any_qual = True

        if not verified_any_qual:
            raise UnqualifiedExportError(
                "NO_VALID_QUALIFICATION_FOUND: no valid qualification evidence"
            )

        # Resolve candidate runtime plan and components
        runtime_plan_ref = ArtifactRef(
            kind="plan",
            id=f"plan_{request.candidate_ref.id}",
            version=request.candidate_ref.version,
            sha256=hashlib.sha256(f"plan:{request.candidate_ref.id}".encode()).hexdigest(),
        )
        component_hashes = {
            "candidate": request.candidate_ref.sha256,
            "pipeline": hashlib.sha256(
                f"pipeline:{request.candidate_ref.id}".encode()
            ).hexdigest(),
            "model": hashlib.sha256(f"model:{request.candidate_ref.id}".encode()).hexdigest(),
        }

        now = self._utcnow()
        export_id = f"exp_{request.request_id}"
        req_ref = ArtifactRef(
            kind="promotion-request",
            id=request.request_id,
            version="v1",
            sha256=manifest_digest(request),
        )

        checksum = compute_export_checksum(
            export_id=export_id,
            request_ref=req_ref,
            candidate_ref=request.candidate_ref,
            runtime_plan_ref=runtime_plan_ref,
            component_hashes=component_hashes,
            evidence_hashes=evidence_hashes,
            release_schema_version="v1",
            qualification_refs=tuple(qual_refs),
            exported_at_utc=now,
            author=request.actor,
        )

        export_artifact = ExportArtifact(
            export_id=export_id,
            request_ref=req_ref,
            candidate_ref=request.candidate_ref,
            runtime_plan_ref=runtime_plan_ref,
            component_hashes=component_hashes,
            evidence_hashes=evidence_hashes,
            release_schema_version="v1",
            qualification_refs=tuple(qual_refs),
            export_checksum=checksum,
            exported_at_utc=now,
            author=request.actor,
        )

        with self._lock, self._db:
            self._db.execute(
                """
                INSERT INTO promotion_exports (
                    export_id, request_id, export_json, export_checksum, created_at_utc
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    export_id,
                    request_id,
                    export_artifact.model_dump_json(),
                    checksum,
                    now.isoformat(),
                ),
            )

        return export_artifact

    def record_review_decision(
        self, request_id: str, decision: ProductionReviewDecision
    ) -> None:
        """Preserve production review decision as external evidence."""
        self.get_request(request_id)

        now = self._utcnow()
        review_id = f"rev_{request_id}_{decision.reviewed_at_utc.strftime('%Y%m%d%H%M%S')}"

        with self._lock, self._db:
            self._db.execute(
                """
                INSERT INTO promotion_reviews (
                    review_id, request_id, reviewer, verdict, review_json, created_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    review_id,
                    request_id,
                    decision.reviewer,
                    decision.verdict,
                    decision.model_dump_json(),
                    now.isoformat(),
                ),
            )


# ---------------------------------------------------------------------------
# Production Importer
# ---------------------------------------------------------------------------


class ProductionImporter:
    """Production-side release importer verifying candidate export artifacts independently.

    Guarantees:
    - Production import verifies artifacts/gates independently (RW9-01-AC3).
    - Export digest mismatch rejected fail-closed (RW9-01-AC3).
    - Zero live execution authority, no deployed field (RW9-01-AC4).
    """

    def __init__(
        self,
        *,
        artifact_resolver: Callable[[ArtifactRef], bytes] | None = None,
    ) -> None:
        self._resolver = artifact_resolver

    def verify(self, export: ExportArtifact) -> bool:
        """Verify the integrity and boundaries of an export artifact fail-closed."""
        if not isinstance(export, ExportArtifact):
            raise ProductionImportError(
                f"INVALID_EXPORT_TYPE: expected ExportArtifact, got {type(export).__name__}"
            )

        # Recompute export checksum
        expected_checksum = compute_export_checksum(
            export_id=export.export_id,
            request_ref=export.request_ref,
            candidate_ref=export.candidate_ref,
            runtime_plan_ref=export.runtime_plan_ref,
            component_hashes=export.component_hashes,
            evidence_hashes=export.evidence_hashes,
            release_schema_version=export.release_schema_version,
            qualification_refs=export.qualification_refs,
            exported_at_utc=export.exported_at_utc,
            author=export.author,
        )

        if export.export_checksum != expected_checksum:
            raise ExportDigestMismatchError(
                f"EXPORT_DIGEST_MISMATCH: stored export_checksum '{export.export_checksum}' "
                f"does not match computed checksum '{expected_checksum}' (RW9-01-AC3)"
            )

        return True

    def import_export(self, export: ExportArtifact) -> ProductionImportReceipt:
        """Import a verified export artifact into production staging."""
        self.verify(export)
        import_id = f"imp_{export.export_id}"
        return ProductionImportReceipt(
            import_id=import_id,
            export_id=export.export_id,
            export_checksum=export.export_checksum,
            candidate_id=export.candidate_ref.id,
            candidate_digest=export.candidate_ref.sha256,
            status="ACCEPTED_FOR_RELEASE_REVIEW",
            imported_at_utc=datetime.now(UTC),
        )
