"""Guarded Production portfolio and lifecycle command routes (API-04)."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError

from indodax_lab.api.audit import CommandAuditError, record_command_audit
from indodax_lab.api.auth import PolicyContext
from indodax_lab.api.contracts.production import (
    AdoptionDecideRequest,
    AdoptionProposeRequest,
    AllocationDecideRequest,
    AllocationProposeRequest,
    ApprovalDecideRequest,
    CommandReceipt,
    DrainCommandRequest,
    KillSwitchRequest,
    NightPermissionRequest,
    PauseEntryRequest,
    ReconciliationView,
    ReleaseView,
    ResumeRequest,
)
from indodax_lab.api.dependencies import require_production_control
from indodax_lab.api.services.agents_approvals import approval_block_reason
from indodax_lab.api.services.production_read import ProductionReadService
from indodax_lab.backtest.ledger import Position
from indodax_lab.control.approval import (
    ManualApprovalStore,
    approval_binding_hash,
    generate_approval_token,
)
from indodax_lab.control.command_store import DurableCommandStore
from indodax_lab.control.command_store import IdempotencyConflictError as _IdempotencyConflictError
from indodax_lab.control.command_store import StaleRevisionError as _StaleRevisionError
from indodax_lab.control.mode import ExecutionMode, validate_mode_transition
from indodax_lab.execution.oms import TERMINAL_STATES, OmsOrderState
from indodax_lab.execution.reconciliation import ReconciliationReport, ReconciliationStatus
from indodax_lab.execution.state_store import ExecutionSnapshot
from indodax_lab.portfolio.adoption import (
    AdoptionError,
    AdoptionProposal,
    AdoptionStore,
    AssetAssignment,
    RevisionMismatchError,
    approve_adoption,
    proposal_binding_hash,
    propose_adoption,
)
from indodax_lab.portfolio.allocation import AllocationPolicy, RiskPeriod
from indodax_lab.portfolio.lifecycle import (
    MAX_RECONCILIATION_AGE_SECONDS,
    StrategyLifecycleManager,
)
from indodax_lab.risk.engine import HealthEvidence

router = APIRouter(prefix="/api/v1/production/commands", tags=["production_commands"])
Policy = Annotated[PolicyContext, Depends(require_production_control)]


class ProductionCommandStore:
    """Durable store for command idempotency, proposals, and revision fencing.

    File-backed SQLite when `path` is given (receipts, proposals, idempotency
    and the revision fence survive restart); in-memory SQLite otherwise.
    Mutating commits are single SQLite transactions: a kill mid-transaction
    rolls back, and retrying the same request-id applies exactly one effect.
    """

    def __init__(
        self, path: Path | str | None = None, _durable: DurableCommandStore | None = None
    ) -> None:
        self._durable = _durable if _durable is not None else DurableCommandStore(path)

    @property
    def is_durable(self) -> bool:
        return self._durable.is_durable

    def close(self) -> None:
        self._durable.close()

    def get_revision(self) -> int:
        return self._durable.get_revision()

    def increment_revision(self) -> int:
        current = self._durable.get_revision()
        return self._durable.commit_applied(
            request_id=f"__rev-bump-{uuid.uuid4().hex}",
            payload_hash="internal",
            receipt={"status": "INTERNAL", "effective_revision": current},
            expected_revision=current,
        )

    def get_idempotency(self, request_id: str) -> tuple[str, CommandReceipt] | None:
        # Compat reader: payload hash is unknown here, so replay via stored rows.
        payload_hash = self._durable.get_payload_hash(request_id)
        if payload_hash is None:
            return None
        receipt = self._durable.get_receipt(request_id)
        if receipt is None:  # pragma: no cover - row vanished mid-read
            return None
        return payload_hash, CommandReceipt.model_validate(receipt)

    def save_idempotency(self, request_id: str, payload_hash: str, receipt: CommandReceipt) -> None:
        self._durable.commit_record(
            request_id=request_id,
            payload_hash=payload_hash,
            receipt=receipt.model_dump(mode="json"),
            expected_revision=int(receipt.effective_revision or self._durable.get_revision()),
        )

    def commit_applied(
        self,
        request_id: str,
        payload_hash: str,
        receipt: CommandReceipt,
        expected_revision: int,
        meta_updates: dict[str, str] | None = None,
    ) -> int:
        """Atomically bump revision and persist receipt; replay returns stored revision."""
        return self._durable.commit_applied(
            request_id=request_id,
            payload_hash=payload_hash,
            receipt=receipt.model_dump(mode="json"),
            expected_revision=expected_revision,
            meta_updates=meta_updates,
        )

    def commit_record(
        self,
        request_id: str,
        payload_hash: str,
        receipt: CommandReceipt,
        expected_revision: int,
        proposal_id: str | None = None,
        proposal: dict[str, Any] | None = None,
    ) -> int:
        """Atomically persist a non-bumping receipt (and optional proposal)."""
        return self._durable.commit_record(
            request_id=request_id,
            payload_hash=payload_hash,
            receipt=receipt.model_dump(mode="json"),
            expected_revision=expected_revision,
            proposal_id=proposal_id,
            proposal=proposal,
        )

    def save_proposal(self, proposal_id: str, data: dict[str, Any]) -> None:
        self._durable.save_proposal(proposal_id, data)

    def get_proposal(self, proposal_id: str) -> dict[str, Any] | None:
        return self._durable.get_proposal(proposal_id)

    def set_entries_paused(self, paused: bool) -> None:
        self._durable.set_entries_paused(paused)

    def is_entries_paused(self) -> bool:
        return self._durable.is_entries_paused()


class CommandAuthorityError(ValueError):
    """Sanitized router-owned reason; upstream exception payloads stay private."""


def _get_command_store(request: Request) -> ProductionCommandStore:
    store = getattr(request.app.state, "command_store", None)
    if isinstance(store, ProductionCommandStore):
        return store
    if isinstance(store, DurableCommandStore):
        wrapped = ProductionCommandStore(_durable=store)
        request.app.state.command_store = wrapped
        return wrapped
    path = getattr(request.app.state, "command_store_path", None)
    wrapped = ProductionCommandStore(path=path)
    request.app.state.command_store = wrapped
    return wrapped


get_command_store = _get_command_store


def _compute_hash(data: Any) -> str:
    serialized = json.dumps(data, sort_keys=True, default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _production_authority(request: Request) -> ProductionReadService:
    resolver = request.app.state.resolve_production_service
    if not callable(resolver):
        raise CommandAuthorityError("PRODUCTION_AUTHORITY_UNAVAILABLE")
    service = resolver()
    if not isinstance(service, ProductionReadService):
        raise CommandAuthorityError("PRODUCTION_AUTHORITY_UNAVAILABLE")
    return service


def _fresh_utc(timestamp: datetime, now: datetime) -> bool:
    return (
        isinstance(timestamp, datetime)
        and timestamp.tzinfo is not None
        and timestamp.utcoffset() == timedelta(0)
        and 0 <= (now - timestamp).total_seconds() <= MAX_RECONCILIATION_AGE_SECONDS
    )


def _fresh_view(view: Any, source: str, now: datetime) -> bool:
    evidence = view.evidence
    return (
        evidence.status == "AVAILABLE"
        and evidence.source == source
        and bool(evidence.source_revision)
        and evidence.freshness == "FRESH"
        and _fresh_utc(evidence.as_of, now)
        and _fresh_utc(evidence.source_updated_at, now)
    )


def _release_authority(service: ProductionReadService) -> ReleaseView:
    if not callable(service.release_reader):
        raise CommandAuthorityError("RELEASE_AUTHORITY_UNAVAILABLE")
    view = service.release_reader()
    now = datetime.now(UTC)
    if (
        not isinstance(view, ReleaseView)
        or not _fresh_view(view, "production.release_registry", now)
        or view.status != "AVAILABLE"
        or view.verified is not True
        or not view.release_id
    ):
        raise CommandAuthorityError("RELEASE_AUTHORITY_UNAVAILABLE")
    return view


def _reconciliation_authority(service: ProductionReadService) -> ReconciliationReport:
    if not callable(service.reconciliation_reader):
        raise CommandAuthorityError("RECONCILIATION_AUTHORITY_UNAVAILABLE")
    view = service.reconciliation_reader()
    now = datetime.now(UTC)
    if (
        not isinstance(view, ReconciliationView)
        or not _fresh_view(view, "production.reconciliation", now)
        or view.healthy is not True
        or type(view.mismatch_count) is not int
        or view.mismatch_count != 0
    ):
        raise CommandAuthorityError("RECONCILIATION_AUTHORITY_UNAVAILABLE")
    # Translate the published canonical result, preserving the source's time.
    # Zero issues is established by the explicit healthy/zero-mismatch evidence.
    return ReconciliationReport(
        status=ReconciliationStatus.HEALTHY,
        evaluated_at=view.evidence.source_updated_at,
        issues=(),
    )


def _execution_authority(
    service: ProductionReadService, *, allow_halted: bool = False
) -> ExecutionSnapshot:
    restore = getattr(service.execution_store, "restore", None)
    if not callable(restore):
        raise CommandAuthorityError("EXECUTION_AUTHORITY_UNAVAILABLE")
    snapshot = restore(read_only=True)
    if (
        not isinstance(snapshot, ExecutionSnapshot)
        or snapshot.namespace != service.production_namespace
        or not isinstance(snapshot.halted, bool)
        or (snapshot.halted and not allow_halted)
        or not isinstance(snapshot.positions, dict)
        or not isinstance(snapshot.orders, dict)
        or not isinstance(snapshot.reservations, dict)
    ):
        raise CommandAuthorityError("EXECUTION_AUTHORITY_UNAVAILABLE")
    # Validate every order state; absent/unknown states cannot mean terminal.
    if any(
        OmsOrderState(order["state"]) == OmsOrderState.UNKNOWN for order in snapshot.orders.values()
    ):
        raise CommandAuthorityError("UNKNOWN_ORDERS_EXIST")
    return snapshot


def _check_idempotency_or_cached(
    store: ProductionCommandStore,
    request_id: str,
    payload_dict: dict[str, Any],
) -> tuple[str, CommandReceipt | None]:
    payload_hash = _compute_hash(payload_dict)
    cached = store.get_idempotency(request_id)
    if cached is not None:
        cached_hash, cached_receipt = cached
        if cached_hash != payload_hash:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "CONFLICTING_IDEMPOTENCY_PAYLOAD",
                    "request_id": request_id,
                    "message": "Same request_id submitted with conflicting payload",
                },
            )
        return payload_hash, cached_receipt
    return payload_hash, None


def _record_audit(
    request: Request,
    policy: PolicyContext,
    command_type: str,
    status: str,
    reason: str,
    expected_revision: int | str,
    effective_revision: int | str | None,
    payload_hash: str,
    details: dict[str, Any] | None = None,
) -> str:
    audit_sink = getattr(request.app.state, "command_audit_sink", None)
    try:
        return record_command_audit(
            request_id=policy.request_id,
            actor=policy.actor_class.value,
            actor_class=policy.actor_class.value,
            command_type=command_type,
            status=status,
            reason=reason,
            expected_revision=expected_revision,
            effective_revision=effective_revision,
            payload_hash=payload_hash,
            details=details,
            audit_sink=audit_sink,
        )
    except CommandAuditError as e:
        raise HTTPException(
            status_code=500,
            detail={
                "code": "COMMAND_AUDIT_FAILURE",
                "request_id": policy.request_id,
                "message": str(e),
            },
        ) from e


def _audit_intent(
    request: Request, policy: PolicyContext, command_type: str, body: Any, payload_hash: str
) -> str:
    """Record that an irreversible decision is about to happen. Raises HTTP 500 if it cannot."""
    return _record_audit(
        request,
        policy,
        command_type=command_type,
        status="INTENT",
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=None,
        payload_hash=payload_hash,
    )


def _audit_refusal(
    request: Request,
    policy: PolicyContext,
    command_type: str,
    body: Any,
    payload_hash: str,
    code: str,
) -> None:
    """Best effort: a refused or tampered attempt leaves a trail, but never masks the refusal."""
    try:
        _record_audit(
            request,
            policy,
            command_type=command_type,
            status="REFUSED",
            reason=f"{code}: {body.reason}",
            expected_revision=body.expected_revision,
            effective_revision=None,
            payload_hash=payload_hash,
        )
    except HTTPException:
        pass


@router.post("/pause-entry", response_model=CommandReceipt)
def pause_entry(
    request: Request,
    body: PauseEntryRequest,
    policy: Policy,
) -> CommandReceipt:
    store = _get_command_store(request)
    payload_dict = body.model_dump(mode="json")
    payload_hash, cached = _check_idempotency_or_cached(store, body.request_id, payload_dict)
    if cached is not None:
        return cached

    current_rev = store.get_revision()
    if body.expected_revision != current_rev:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "STALE_REVISION",
                "request_id": body.request_id,
                "message": f"Expected revision {body.expected_revision} != current {current_rev}",
            },
        )

    # Pre-write INTENT audit first (fail-closed): the decision is traceable
    # even if the commit below never lands. Its id links the receipt below
    # and the APPLIED record after, so no audit row ever claims an effect
    # whose receipt was not durably committed with it.
    intent_id = _audit_intent(request, policy, "pause-entry", body, payload_hash)

    receipt = CommandReceipt(
        request_id=body.request_id,
        command_type="pause-entry",
        status="APPLIED",
        actor=policy.actor_class.value,
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=body.expected_revision + 1,
        created_at_utc=datetime.now(UTC),
        data={"entries_paused": True},
        audit_event_id=intent_id,
    )
    # One atomic transaction: revision fence + paused flag + receipt. A kill
    # mid-commit rolls back; retry replays the stored receipt exactly once.
    new_rev = _commit_applied_or_stale(
        store,
        request_id=body.request_id,
        payload_hash=payload_hash,
        receipt=receipt,
        expected_revision=body.expected_revision,
        meta_updates={"entries_paused": "1"},
    )

    _record_audit(
        request,
        policy,
        command_type="pause-entry",
        status="APPLIED",
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=new_rev,
        payload_hash=payload_hash,
        details={"entries_paused": True, "intent_audit_event_id": intent_id},
    )
    return receipt


@router.post("/resume", response_model=CommandReceipt)
def resume(
    request: Request,
    body: ResumeRequest,
    policy: Policy,
) -> CommandReceipt:
    store = _get_command_store(request)
    payload_dict = body.model_dump(mode="json")
    payload_hash, cached = _check_idempotency_or_cached(store, body.request_id, payload_dict)
    if cached is not None:
        return cached

    current_rev = store.get_revision()
    if body.expected_revision != current_rev:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "STALE_REVISION",
                "request_id": body.request_id,
                "message": f"Expected revision {body.expected_revision} != current {current_rev}",
            },
        )

    # The live trader (CR-20261022) owns valuation and reconciliation: it runs every gate and
    # moves the mode; only then are entries unpaused, atomically with the receipt.
    authority = getattr(request.app.state, "resume_authority", None)
    if callable(authority):
        intent_id = _audit_intent(request, policy, "resume", body, payload_hash)
        failed = tuple(authority(actor=f"dashboard:{policy.actor_class.value}"))
        if failed:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "RESUME_GATES_FAILED",
                    "request_id": body.request_id,
                    "failed_gates": list(failed),
                },
            )
        receipt = CommandReceipt(
            request_id=body.request_id,
            command_type="resume",
            status="APPLIED",
            actor=policy.actor_class.value,
            reason=body.reason,
            expected_revision=body.expected_revision,
            effective_revision=body.expected_revision + 1,
            created_at_utc=datetime.now(UTC),
            data={"entries_paused": False, "mode": ExecutionMode.MANUAL_APPROVAL.value},
            audit_event_id=intent_id,
        )
        new_rev = _commit_applied_or_stale(
            store,
            request_id=body.request_id,
            payload_hash=payload_hash,
            receipt=receipt,
            expected_revision=body.expected_revision,
            meta_updates={"entries_paused": "0"},
        )
        _record_audit(
            request,
            policy,
            command_type="resume",
            status="APPLIED",
            reason=body.reason,
            expected_revision=body.expected_revision,
            effective_revision=new_rev,
            payload_hash=payload_hash,
            details={"entries_paused": False, "intent_audit_event_id": intent_id},
        )
        return receipt

    failed_gates: list[str] = []
    mode_store = getattr(request.app.state, "mode_store", None)
    try:
        if (
            not callable(getattr(mode_store, "verify_journal_integrity", None))
            or not callable(getattr(mode_store, "get_effective_mode", None))
            or not callable(getattr(mode_store, "transition_to", None))
            or mode_store.verify_journal_integrity() is not True
            or not isinstance(mode_store.get_effective_mode(), ExecutionMode)
            or not validate_mode_transition(
                mode_store.get_effective_mode(), ExecutionMode.MANUAL_APPROVAL
            )
        ):
            failed_gates.append("RECOVERY_GATE_FAILED")
    except Exception:
        failed_gates.append("RECOVERY_GATE_FAILED")

    risk_engine = getattr(request.app.state, "risk_engine", None)
    try:
        if (
            not callable(getattr(risk_engine, "verify_risk_state_integrity", None))
            or risk_engine.verify_risk_state_integrity() is not True
            or risk_engine.is_kill_switch_active is not False
        ):
            failed_gates.append("RISK_GATE_FAILED")
    except Exception:
        failed_gates.append("RISK_GATE_FAILED")

    try:
        _release_authority(_production_authority(request))
    except Exception:
        failed_gates.append("RELEASE_GATE_FAILED")
    try:
        service = _production_authority(request)
        _reconciliation_authority(service)
        _execution_authority(service)
    except Exception:
        failed_gates.append("RECONCILIATION_GATE_FAILED")

    # Current public bindings cannot provide fresh floor/daily-loss valuation.
    # Kill-switch integrity alone never authorizes entry. The owning risk reader
    # must be integrated before this command can transition mode or unpause.
    failed_gates.append("RISK_VALUATION_AUTHORITY_UNAVAILABLE")
    raise HTTPException(
        status_code=409,
        detail={
            "code": "RESUME_GATES_FAILED",
            "request_id": body.request_id,
            "failed_gates": failed_gates,
        },
    )


@router.post("/kill-switch", response_model=CommandReceipt)
def kill_switch(
    request: Request,
    body: KillSwitchRequest,
    policy: Policy,
) -> CommandReceipt:
    store = _get_command_store(request)
    payload_dict = body.model_dump(mode="json")
    payload_hash, cached = _check_idempotency_or_cached(store, body.request_id, payload_dict)
    if cached is not None:
        return cached

    current_rev = store.get_revision()
    if body.expected_revision != current_rev:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "STALE_REVISION",
                "request_id": body.request_id,
                "message": f"Expected revision {body.expected_revision} != current {current_rev}",
            },
        )

    # Intent precedes the external halt effects below; a crash between them
    # and the commit retries into the same (idempotent, re-halt allowed)
    # halted state, never into a half-recorded command.
    intent_id = _audit_intent(request, policy, "kill-switch", body, payload_hash)

    risk_engine = getattr(request.app.state, "risk_engine", None)
    if risk_engine is not None and hasattr(risk_engine, "trigger_kill_switch"):
        risk_engine.trigger_kill_switch()

    mode_store = getattr(request.app.state, "mode_store", None)
    if mode_store is not None and hasattr(mode_store, "transition_to"):
        mode_store.transition_to(ExecutionMode.HALTED)

    receipt = CommandReceipt(
        request_id=body.request_id,
        command_type="kill-switch",
        status="APPLIED",
        actor=policy.actor_class.value,
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=body.expected_revision + 1,
        created_at_utc=datetime.now(UTC),
        data={"mode": "HALTED"},
        audit_event_id=intent_id,
    )
    new_rev = _commit_applied_or_stale(
        store,
        request_id=body.request_id,
        payload_hash=payload_hash,
        receipt=receipt,
        expected_revision=body.expected_revision,
    )

    _record_audit(
        request,
        policy,
        command_type="kill-switch",
        status="APPLIED",
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=new_rev,
        payload_hash=payload_hash,
        details={"mode": "HALTED", "intent_audit_event_id": intent_id},
    )
    return receipt


@router.post("/allocation/propose", response_model=CommandReceipt)
def propose_allocation(
    request: Request,
    body: AllocationProposeRequest,
    policy: Policy,
) -> CommandReceipt:
    store = _get_command_store(request)
    payload_dict = body.model_dump(mode="json")
    payload_hash, cached = _check_idempotency_or_cached(store, body.request_id, payload_dict)
    if cached is not None:
        return cached

    current_rev = store.get_revision()
    if body.expected_revision != current_rev:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "STALE_REVISION",
                "request_id": body.request_id,
                "message": f"Expected revision {body.expected_revision} != current {current_rev}",
            },
        )

    # The IDR 100,000 allowance is the documented product default and the widening threshold.
    # Peak, floor and distance need a fresh portfolio valuation that no wired authority provides,
    # so they are reported unavailable instead of being computed from an assumed equity.
    default_allowance = Decimal("100000")
    allowance = default_allowance
    allowance_source = "PRODUCT_DEFAULT"
    allocation_store = getattr(request.app.state, "allocation_store", None)
    get_period = getattr(allocation_store, "get_active_risk_period", None)
    if callable(get_period):
        try:
            active_period = get_period()
        except Exception:
            active_period = None
        if isinstance(active_period, RiskPeriod):
            allowance = active_period.allowance
            allowance_source = "ACTIVE_RISK_PERIOD"

    defaults = {
        "absolute_drawdown_allowance": str(allowance),
        "absolute_drawdown_allowance_source": allowance_source,
        "adjusted_peak_equity": None,
        "active_floor": None,
        "distance_to_floor": None,
        "valuation_authority": "UNAVAILABLE",
    }

    validation_issues: list[str] = []
    draft = body.policy_draft

    # Mandatory risk settings check
    mandatory_fields = [
        "max_risk_per_trade",
        "max_daily_loss",
        "absolute_drawdown_allowance",
        "capital_ceiling",
    ]
    for field in mandatory_fields:
        if field not in draft or not str(draft[field]).strip():
            validation_issues.append(f"UNSET_MANDATORY_RISK_SETTING:{field}")

    # Risk widening check (AC7)
    if "absolute_drawdown_allowance" in draft:
        try:
            req_allowance = Decimal(str(draft["absolute_drawdown_allowance"]))
            if req_allowance > default_allowance and not draft.get("is_qualified", False):
                validation_issues.append(
                    "UNQUALIFIED_RISK_WIDENING: Absolute drawdown exceeds IDR 100,000 "
                    "without qualification evidence"
                )
        except Exception:
            validation_issues.append("INVALID_DECIMAL:absolute_drawdown_allowance")

    # Purpose checks (NEW_RISK_PERIOD vs ALLOCATION_UPDATE)
    if body.purpose == "NEW_RISK_PERIOD":
        if not body.incident_review_ref or not str(body.incident_review_ref).strip():
            validation_issues.append("INCIDENT_REVIEW_REF_REQUIRED")
        if not body.release_ref or not str(body.release_ref).strip():
            validation_issues.append("QUALIFIED_RELEASE_REQUIRED")

    proposal_id = f"prop-alloc-{uuid.uuid4().hex[:12]}"
    proposal_content = {
        "proposal_id": proposal_id,
        "purpose": body.purpose,
        "revision": current_rev,
        "defaults": defaults,
        "draft": draft,
        "incident_review_ref": body.incident_review_ref,
        "release_ref": body.release_ref,
        "new_initial_equity": str(body.new_initial_equity) if body.new_initial_equity else None,
        "validation_issues": validation_issues,
    }
    proposal_hash = _compute_hash(proposal_content)
    proposal_content["proposal_hash"] = proposal_hash

    store.save_proposal(proposal_id, proposal_content)

    event_id = _record_audit(
        request,
        policy,
        command_type="allocation/propose",
        status="ACCEPTED",
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=current_rev,
        payload_hash=payload_hash,
        details={"proposal_id": proposal_id, "issues_count": len(validation_issues)},
    )

    receipt = CommandReceipt(
        request_id=body.request_id,
        command_type="allocation/propose",
        status="ACCEPTED",
        actor=policy.actor_class.value,
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=current_rev,
        created_at_utc=datetime.now(UTC),
        data=proposal_content,
        validation_issues=tuple(validation_issues),
        audit_event_id=event_id,
    )
    # Echo (non-bumping) receipt in one fenced transaction; a concurrent
    # revision move retries once instead of surfacing a raw 500.
    _commit_record_resilient(
        store,
        request_id=body.request_id,
        payload_hash=payload_hash,
        receipt=receipt,
        proposal_id=proposal_id,
        proposal=proposal_content,
    )
    return receipt


@router.post("/allocation/decide", response_model=CommandReceipt)
def decide_allocation(
    request: Request,
    body: AllocationDecideRequest,
    policy: Policy,
) -> CommandReceipt:
    store = _get_command_store(request)
    payload_dict = body.model_dump(mode="json")
    payload_hash, cached = _check_idempotency_or_cached(store, body.request_id, payload_dict)
    if cached is not None:
        return cached

    stored_proposal = store.get_proposal(body.proposal_id)
    if stored_proposal is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "PROPOSAL_NOT_FOUND", "proposal_id": body.proposal_id},
        )

    current_rev = store.get_revision()
    if (
        body.expected_revision != stored_proposal["revision"]
        or body.expected_revision != current_rev
    ):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "STALE_REVISION",
                "request_id": body.request_id,
                "message": "Expected revision does not match current state",
            },
        )

    if body.proposal_hash and body.proposal_hash != stored_proposal["proposal_hash"]:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "PROPOSAL_MUTATED",
                "request_id": body.request_id,
                "message": "Proposal bytes have changed; requires a new proposal",
            },
        )

    validation_issues = stored_proposal.get("validation_issues", [])
    if validation_issues and body.decision == "APPROVE":
        # AC6: Unset mandatory settings prevent activation without mutating active state
        receipt = CommandReceipt(
            request_id=body.request_id,
            command_type="allocation/decide",
            status="BLOCKED",
            actor=policy.actor_class.value,
            reason="MANDATORY_RISK_SETTINGS_UNSET",
            expected_revision=body.expected_revision,
            effective_revision=current_rev,
            created_at_utc=datetime.now(UTC),
            validation_issues=tuple(validation_issues),
            data={"proposal_id": body.proposal_id, "decision": body.decision},
        )
        _commit_record_resilient(
            store,
            request_id=body.request_id,
            payload_hash=payload_hash,
            receipt=receipt,
        )
        return receipt

    if body.decision == "REJECT":
        event_id = _record_audit(
            request,
            policy,
            command_type="allocation/decide",
            status="REJECTED",
            reason=body.reason,
            expected_revision=body.expected_revision,
            effective_revision=current_rev,
            payload_hash=payload_hash,
            details={"proposal_id": body.proposal_id, "decision": "REJECT"},
        )
        receipt = CommandReceipt(
            request_id=body.request_id,
            command_type="allocation/decide",
            status="REJECTED",
            actor=policy.actor_class.value,
            reason=body.reason,
            expected_revision=body.expected_revision,
            effective_revision=current_rev,
            created_at_utc=datetime.now(UTC),
            data={"proposal_id": body.proposal_id, "decision": "REJECT"},
            audit_event_id=event_id,
        )
        _commit_record_resilient(
            store,
            request_id=body.request_id,
            payload_hash=payload_hash,
            receipt=receipt,
        )
        return receipt

    # Decision == APPROVE
    data: dict[str, Any] = {"proposal_id": body.proposal_id, "decision": "APPROVE"}
    lifecycle_manager = getattr(request.app.state, "lifecycle_manager", None)
    allocation_store = getattr(request.app.state, "allocation_store", None)

    # Intent is recorded before the external renewal below, so a crash
    # between renew and commit retries into a traceable, idempotent path.
    intent_id = _audit_intent(request, policy, "allocation/decide", body, payload_hash)

    if stored_proposal["purpose"] == "NEW_RISK_PERIOD":
        now_utc = datetime.now(UTC)
        try:
            if (
                not isinstance(lifecycle_manager, StrategyLifecycleManager)
                or not callable(getattr(lifecycle_manager, "renew_risk_period", None))
                or allocation_store is None
                or lifecycle_manager.allocation_store is not allocation_store
                or not callable(getattr(allocation_store, "get_active_risk_period", None))
                or not callable(getattr(allocation_store, "get_active_policy", None))
            ):
                raise CommandAuthorityError("RISK_PERIOD_AUTHORITY_UNAVAILABLE")
            service = _production_authority(request)
            release = _release_authority(service)
            recon_report = _reconciliation_authority(service)
            snapshot = _execution_authority(service)
            active = allocation_store.get_active_risk_period()
            active_policy = allocation_store.get_active_policy()
            if (
                not isinstance(active, RiskPeriod)
                or not isinstance(active_policy, AllocationPolicy)
                or active_policy.is_qualified is not True
                or active_policy.cash_flow_rule_reviewed is not True
                or active_policy.policy_id != active.policy_id
                or release.release_id != stored_proposal["release_ref"]
            ):
                raise CommandAuthorityError("QUALIFIED_PERIOD_POLICY_RELEASE_REQUIRED")
            if (
                AllocationPolicy.model_validate(
                    {
                        **active_policy.model_dump(),
                        **stored_proposal["draft"],
                    }
                )
                != active_policy
            ):
                raise CommandAuthorityError("QUALIFIED_POLICY_DRAFT_MISMATCH")
            positions = {}
            for pair, position in snapshot.positions.items():
                qty = position["base_qty"]
                cost = position["cost_basis"]
                if (
                    not isinstance(qty, Decimal)
                    or not qty.is_finite()
                    or qty < 0
                    or not isinstance(cost, Decimal)
                    or not cost.is_finite()
                    or cost < 0
                ):
                    raise CommandAuthorityError("POSITION_AUTHORITY_INVALID")
                positions[pair] = Position(pair=pair, base_qty=qty, cost_basis=cost)
            # The owning snapshot is complete. Residual orders/reservations block
            # before renewal; only its verified empty sets reach the lifecycle owner.
            if any(
                OmsOrderState(order["state"]) not in TERMINAL_STATES
                for order in snapshot.orders.values()
            ):
                raise CommandAuthorityError("NONTERMINAL_ORDERS_EXIST")
            if snapshot.reservations:
                raise CommandAuthorityError("RESERVATIONS_EXIST")
            new_equity = Decimal(stored_proposal["new_initial_equity"])
            if (
                not isinstance(snapshot.cash, Decimal)
                or not snapshot.cash.is_finite()
                or not new_equity.is_finite()
                or new_equity <= 0
                or new_equity != snapshot.cash
            ):
                raise CommandAuthorityError("NEW_EQUITY_NOT_RECONCILED")
            prior_terminal, new_period = lifecycle_manager.renew_risk_period(
                prior_period_id=active.period_id,
                incident_review_ref=stored_proposal["incident_review_ref"],
                new_initial_equity=new_equity,
                new_policy_id=active_policy.policy_id,
                release_ref=stored_proposal["release_ref"],
                actor=policy.actor_class.value,
                reason=body.reason,
                request_id=body.request_id,
                expected_revision=body.expected_revision,
                current_positions=positions,
                nonterminal_orders=(),
                reservations=(),
                reconciliation_report=recon_report,
                now=datetime.now(UTC),
            )
        except Exception as exc:
            issue = (
                str(exc)
                if isinstance(exc, CommandAuthorityError)
                else "RISK_PERIOD_AUTHORITY_OR_STATE_INVALID"
            )
            receipt = CommandReceipt(
                request_id=body.request_id,
                command_type="allocation/decide",
                status="BLOCKED",
                actor=policy.actor_class.value,
                reason="RISK_PERIOD_RENEWAL_FAILED",
                expected_revision=body.expected_revision,
                effective_revision=current_rev,
                created_at_utc=now_utc,
                data=data,
                validation_issues=(issue,),
            )
            _commit_record_resilient(
                store,
                request_id=body.request_id,
                payload_hash=payload_hash,
                receipt=receipt,
            )
            return receipt
        else:
            data["new_period_id"] = new_period.period_id
            data["prior_terminal_id"] = prior_terminal.period_id

    receipt = CommandReceipt(
        request_id=body.request_id,
        command_type="allocation/decide",
        status="APPLIED",
        actor=policy.actor_class.value,
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=body.expected_revision + 1,
        created_at_utc=datetime.now(UTC),
        data=data,
        audit_event_id=intent_id,
    )
    new_rev = _commit_applied_or_stale(
        store,
        request_id=body.request_id,
        payload_hash=payload_hash,
        receipt=receipt,
        expected_revision=body.expected_revision,
    )

    _record_audit(
        request,
        policy,
        command_type="allocation/decide",
        status="APPLIED",
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=new_rev,
        payload_hash=payload_hash,
        details={**data, "intent_audit_event_id": intent_id},
    )
    return receipt


@router.post("/strategies/{strategy_id}/drain", response_model=CommandReceipt)
def drain_strategy(
    request: Request,
    strategy_id: str,
    body: DrainCommandRequest,
    policy: Policy,
) -> CommandReceipt:
    store = _get_command_store(request)
    payload_dict = body.model_dump(mode="json")
    payload_hash, cached = _check_idempotency_or_cached(store, body.request_id, payload_dict)
    if cached is not None:
        return cached

    current_rev = store.get_revision()
    if body.expected_revision != current_rev:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "STALE_REVISION",
                "request_id": body.request_id,
                "message": f"Expected revision {body.expected_revision} != current {current_rev}",
            },
        )

    lifecycle_manager = getattr(request.app.state, "lifecycle_manager", None)
    drain_data: dict[str, Any] = {"strategy_id": strategy_id}

    # Intent precedes the external drain request so a crash between them
    # retries into a traceable, idempotent (request_id-bound) path.
    intent_id = _audit_intent(request, policy, "drain", body, payload_hash)

    if lifecycle_manager is not None and hasattr(lifecycle_manager, "request_drain"):
        receipt_obj = lifecycle_manager.request_drain(
            strategy_id=strategy_id,
            expected_revision=body.expected_revision,
            request_id=body.request_id,
            reason=body.reason,
        )
        drain_data["drain_receipt"] = (
            receipt_obj.model_dump(mode="json")
            if hasattr(receipt_obj, "model_dump")
            else str(receipt_obj)
        )

    receipt = CommandReceipt(
        request_id=body.request_id,
        command_type="drain",
        status="APPLIED",
        actor=policy.actor_class.value,
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=body.expected_revision + 1,
        created_at_utc=datetime.now(UTC),
        data=drain_data,
        audit_event_id=intent_id,
    )
    new_rev = _commit_applied_or_stale(
        store,
        request_id=body.request_id,
        payload_hash=payload_hash,
        receipt=receipt,
        expected_revision=body.expected_revision,
    )

    _record_audit(
        request,
        policy,
        command_type="drain",
        status="APPLIED",
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=new_rev,
        payload_hash=payload_hash,
        details={**drain_data, "intent_audit_event_id": intent_id},
    )
    return receipt


# --- Adoption (PM-07 authority behind API-04 receipts) -------------------------------------
# The AdoptionStore revision is the fence for adoption commands. Venue state is re-read at
# both propose and approve; nothing is inferred when an authority is missing or unreadable.

_QUOTE_CURRENCIES = frozenset({"idr", "usd", "usdt"})


def _adoption_authority(request: Request) -> AdoptionStore:
    store = getattr(request.app.state, "adoption_store", None)
    if not isinstance(store, AdoptionStore):
        raise CommandAuthorityError("ADOPTION_AUTHORITY_UNAVAILABLE")
    return store


def _venue_authority(service: ProductionReadService) -> Any:
    source = service.venue_account_source
    if (
        source is None
        or getattr(source, "authority", None) != "production.indodax.account"
        or not callable(getattr(source, "get_account_snapshot", None))
    ):
        raise CommandAuthorityError("VENUE_ACCOUNT_AUTHORITY_UNAVAILABLE")
    if not callable(getattr(source, "get_open_orders", None)):
        raise CommandAuthorityError("VENUE_OPEN_ORDERS_AUTHORITY_UNAVAILABLE")
    return source


def _read_venue_state(source: Any, pairs: set[str]) -> tuple[Any, tuple[Any, ...]]:
    """Read the account and every open order that could belong to it.

    A held non-quote balance implies an open order on `<asset>_idr`; held quote funds cannot be
    attributed to a pair, so they block instead of being assumed resolved.
    """
    try:
        snapshot = source.get_account_snapshot()
        to_query = set(pairs)
        for currency, balance in snapshot.balances.items():
            if balance.hold <= 0:
                continue
            if str(currency).lower() in _QUOTE_CURRENCIES:
                raise CommandAuthorityError("UNRESOLVED_EXISTING_ORDERS:QUOTE_BALANCE_ON_HOLD")
            to_query.add(f"{str(currency).lower()}_idr")
        orders: list[Any] = []
        for pair in sorted(to_query):
            orders.extend(source.get_open_orders(pair))
    except CommandAuthorityError:
        raise
    except Exception as exc:
        raise CommandAuthorityError("VENUE_READ_FAILED") from exc
    return snapshot, tuple(orders)


def _proposal_hash(proposal: AdoptionProposal) -> str:
    return proposal_binding_hash(proposal)


def _command_receipt(
    request: Request,
    policy: PolicyContext,
    store: ProductionCommandStore,
    *,
    command_type: str,
    status: str,
    body: Any,
    payload_hash: str,
    reason: str,
    effective_revision: int | str | None,
    data: dict[str, Any] | None = None,
    issues: tuple[str, ...] = (),
) -> CommandReceipt:
    event_id = _record_audit(
        request,
        policy,
        command_type=command_type,
        status=status,
        reason=reason,
        expected_revision=body.expected_revision,
        effective_revision=effective_revision,
        payload_hash=payload_hash,
        details={**(data or {}), "validation_issues": list(issues)},
    )
    receipt = CommandReceipt(
        request_id=body.request_id,
        command_type=command_type,
        status=status,
        actor=policy.actor_class.value,
        reason=reason,
        expected_revision=body.expected_revision,
        effective_revision=effective_revision,
        created_at_utc=datetime.now(UTC),
        data=data,
        validation_issues=issues,
        audit_event_id=event_id,
    )
    # Echo (non-bumping) receipt in one fenced transaction; concurrent moves
    # retry once instead of surfacing a raw store error.
    _commit_record_resilient(
        store,
        request_id=body.request_id,
        payload_hash=payload_hash,
        receipt=receipt,
    )
    return receipt


def _commit_record_resilient(
    store: ProductionCommandStore,
    *,
    request_id: str,
    payload_hash: str,
    receipt: CommandReceipt,
    proposal_id: str | None = None,
    proposal: dict[str, Any] | None = None,
) -> None:
    """Persist a non-bumping receipt; retries once on a concurrent revision move."""
    try:
        store.commit_record(
            request_id,
            payload_hash,
            receipt,
            expected_revision=store.get_revision(),
            proposal_id=proposal_id,
            proposal=proposal,
        )
    except _IdempotencyConflictError:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "CONFLICTING_IDEMPOTENCY_PAYLOAD",
                "request_id": request_id,
                "message": "Same request_id submitted with conflicting payload",
            },
        ) from None
    except _StaleRevisionError:
        store.commit_record(
            request_id,
            payload_hash,
            receipt,
            expected_revision=store.get_revision(),
            proposal_id=proposal_id,
            proposal=proposal,
        )


def _commit_applied_or_stale(
    store: ProductionCommandStore,
    *,
    request_id: str,
    payload_hash: str,
    receipt: CommandReceipt,
    expected_revision: int,
    meta_updates: dict[str, str] | None = None,
) -> int:
    """Atomically bump revision and persist receipt; stale fence becomes HTTP 409."""
    try:
        return store.commit_applied(
            request_id,
            payload_hash,
            receipt,
            expected_revision=expected_revision,
            meta_updates=meta_updates,
        )
    except _IdempotencyConflictError:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "CONFLICTING_IDEMPOTENCY_PAYLOAD",
                "request_id": request_id,
                "message": "Same request_id submitted with conflicting payload",
            },
        ) from None
    except _StaleRevisionError:
        raise _stale_revision(request_id, expected_revision, store.get_revision()) from None


def _stale_revision(request_id: str, expected: int, current: int) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={
            "code": "STALE_REVISION",
            "request_id": request_id,
            "message": f"Expected revision {expected} != current {current}",
        },
    )


@router.post("/adoption/propose", response_model=CommandReceipt)
def propose_account_adoption(
    request: Request,
    body: AdoptionProposeRequest,
    policy: Policy,
) -> CommandReceipt:
    store = _get_command_store(request)
    payload_hash, cached = _check_idempotency_or_cached(
        store, body.request_id, body.model_dump(mode="json")
    )
    if cached is not None:
        return cached

    def blocked(issue: str, revision: int | str | None = None) -> CommandReceipt:
        return _command_receipt(
            request,
            policy,
            store,
            command_type="adoption/propose",
            status="BLOCKED",
            body=body,
            payload_hash=payload_hash,
            reason=body.reason,
            effective_revision=revision,
            issues=(issue,),
        )

    try:
        adoption_store = _adoption_authority(request)
        service = _production_authority(request)
        source = _venue_authority(service)
    except CommandAuthorityError as exc:
        return blocked(str(exc))

    current_revision = adoption_store.current_revision
    if body.expected_revision != current_revision:
        raise _stale_revision(body.request_id, body.expected_revision, current_revision)

    try:
        assignments = [AssetAssignment.model_validate(item) for item in body.assignments]
    except ValidationError:
        return blocked("INVALID_ASSIGNMENT", current_revision)

    try:
        snapshot, open_orders = _read_venue_state(source, {a.pair for a in assignments})
        proposal = propose_adoption(
            snapshot,
            assignments,
            venue_open_orders=open_orders,
            mark_prices=dict(body.mark_prices),
            evaluation_time=datetime.now(UTC),
            store=adoption_store,
            current_revision=current_revision,
        )
    except (CommandAuthorityError, AdoptionError) as exc:
        return blocked(str(exc), current_revision)

    data = proposal.model_dump(mode="json")
    data["proposal_hash"] = _proposal_hash(proposal)
    return _command_receipt(
        request,
        policy,
        store,
        command_type="adoption/propose",
        status="ACCEPTED",
        body=body,
        payload_hash=payload_hash,
        reason=body.reason,
        effective_revision=current_revision,
        data=data,
    )


@router.post("/adoption/decide", response_model=CommandReceipt)
def decide_account_adoption(
    request: Request,
    body: AdoptionDecideRequest,
    policy: Policy,
) -> CommandReceipt:
    store = _get_command_store(request)
    payload_hash, cached = _check_idempotency_or_cached(
        store, body.request_id, body.model_dump(mode="json")
    )
    if cached is not None:
        return cached

    def respond(
        status: str,
        revision: int | str | None,
        data: dict[str, Any] | None = None,
        issues: tuple[str, ...] = (),
    ) -> CommandReceipt:
        return _command_receipt(
            request,
            policy,
            store,
            command_type="adoption/decide",
            status=status,
            body=body,
            payload_hash=payload_hash,
            reason=body.reason,
            effective_revision=revision,
            data=data,
            issues=issues,
        )

    try:
        adoption_store = _adoption_authority(request)
    except CommandAuthorityError as exc:
        return respond("BLOCKED", None, issues=(str(exc),))

    proposal = adoption_store.get_proposal(body.proposal_id)
    if proposal is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "PROPOSAL_NOT_FOUND", "proposal_id": body.proposal_id},
        )

    current_revision = adoption_store.current_revision
    if (
        body.expected_revision != proposal.snapshot_revision
        or body.expected_revision != current_revision
    ):
        raise _stale_revision(body.request_id, body.expected_revision, current_revision)

    data: dict[str, Any] = {"proposal_id": body.proposal_id, "decision": body.decision}
    if proposal.status != "PROPOSED":
        return respond("BLOCKED", current_revision, data, ("PROPOSAL_NOT_PENDING",))

    if body.decision == "APPROVE" and not body.proposal_hash:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "PROPOSAL_HASH_REQUIRED",
                "request_id": body.request_id,
                "message": "Approval must bind the exact reviewed proposal hash",
            },
        )
    if body.proposal_hash and body.proposal_hash != _proposal_hash(proposal):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "PROPOSAL_MUTATED",
                "request_id": body.request_id,
                "message": "Proposal bytes have changed; requires a new proposal",
            },
        )

    if body.decision == "REJECT":
        adoption_store.save_proposal(
            proposal.model_copy(update={"status": "REJECTED", "rejection_reason": body.reason})
        )
        return respond("REJECTED", current_revision, data)

    try:
        service = _production_authority(request)
        if body.release_ref is not None:
            release = _release_authority(service)
            if release.release_id != body.release_ref:
                raise CommandAuthorityError("RELEASE_AUTHORITY_UNAVAILABLE")
        source = _venue_authority(service)
        snapshot, open_orders = _read_venue_state(source, {a.pair for a in proposal.adopted_assets})
        if open_orders:
            raise CommandAuthorityError(f"UNRESOLVED_EXISTING_ORDERS:{len(open_orders)}")
        for asset in proposal.adopted_assets:
            balance = snapshot.balances.get(asset.asset)
            if balance is None or balance.available < asset.quantity:
                available = balance.available if balance is not None else Decimal("0")
                raise CommandAuthorityError(
                    f"INSUFFICIENT_AVAILABLE_BALANCE: asset {asset.asset} "
                    f"available {available} < adopted {asset.quantity}"
                )
        record = approve_adoption(
            proposal_id=body.proposal_id,
            expected_revision=body.expected_revision,
            actor=policy.actor_class.value,
            reason=body.reason,
            request_id=body.request_id,
            store=adoption_store,
            release_ref=body.release_ref,
        )
    except RevisionMismatchError as exc:
        raise _stale_revision(body.request_id, body.expected_revision, current_revision) from exc
    except (CommandAuthorityError, AdoptionError) as exc:
        return respond("BLOCKED", current_revision, data, (str(exc),))

    data["adoption_id"] = record.adoption_id
    return respond("APPLIED", record.effective_revision, data)


@router.post("/approvals/decide", response_model=CommandReceipt)
def decide_manual_approval(
    request: Request,
    body: ApprovalDecideRequest,
    policy: Policy,
) -> CommandReceipt:
    """Decide an agent's order proposal. The first decision wins, whatever the channel."""
    store = _get_command_store(request)
    payload_hash, cached = _check_idempotency_or_cached(
        store, body.request_id, body.model_dump(mode="json")
    )
    if cached is not None:
        return cached

    def respond(
        status: str, data: dict[str, Any] | None = None, issues: tuple[str, ...] = ()
    ) -> CommandReceipt:
        return _command_receipt(
            request,
            policy,
            store,
            command_type="approvals/decide",
            status=status,
            body=body,
            payload_hash=payload_hash,
            reason=body.reason,
            effective_revision=store.get_revision(),
            data=data,
            issues=issues,
        )

    approvals = getattr(request.app.state, "approval_store", None)
    if not isinstance(approvals, ManualApprovalStore):
        return respond("BLOCKED", issues=("APPROVAL_AUTHORITY_UNAVAILABLE",))
    current_rev = store.get_revision()
    if body.expected_revision != current_rev:
        _audit_refusal(request, policy, "approvals/decide", body, payload_hash, "STALE_REVISION")
        raise _stale_revision(body.request_id, body.expected_revision, current_rev)
    proposal = approvals.get(body.proposal_id)
    if proposal is None:
        _audit_refusal(
            request, policy, "approvals/decide", body, payload_hash, "PROPOSAL_NOT_FOUND"
        )
        raise HTTPException(
            status_code=404,
            detail={"code": "PROPOSAL_NOT_FOUND", "proposal_id": body.proposal_id},
        )
    if body.proposal_hash is None:
        _audit_refusal(
            request, policy, "approvals/decide", body, payload_hash, "PROPOSAL_HASH_REQUIRED"
        )
        raise HTTPException(
            status_code=409,
            detail={
                "code": "PROPOSAL_HASH_REQUIRED",
                "request_id": body.request_id,
                "message": "A decision must bind the exact reviewed proposal hash",
            },
        )
    if body.proposal_hash != approval_binding_hash(proposal):
        _audit_refusal(request, policy, "approvals/decide", body, payload_hash, "PROPOSAL_MUTATED")
        raise HTTPException(
            status_code=409,
            detail={
                "code": "PROPOSAL_MUTATED",
                "request_id": body.request_id,
                "message": "Proposal content changed after it was reviewed",
            },
        )

    # The trail must exist before the decision does: a down audit sink blocks it (HTTP 500).
    _audit_intent(request, policy, "approvals/decide", body, payload_hash)
    data: dict[str, Any] = {"proposal_id": body.proposal_id, "decision": body.decision}
    now = datetime.now(UTC)
    principal = getattr(request.state, "principal", None)
    operator = f"dashboard:{getattr(principal, 'subject', 'unknown')}"
    try:
        if body.decision == "REJECT":
            approvals.reject(body.proposal_id, operator_id=operator, at=now, reason=body.reason)
            return respond("REJECTED", data)
        blocked = approval_block_reason(request.app, proposal)
        if blocked is not None:
            return respond("BLOCKED", data, (blocked,))
        token = None
        if approvals.signing_secret is not None:
            token = generate_approval_token(
                body.proposal_id,
                operator,
                proposal.expires_at,
                approvals.signing_secret,
                nonce=body.request_id,
            )
        approvals.approve(
            body.proposal_id,
            operator_id=operator,
            at=now,
            reason=body.reason,
            token=token,
            nonce=body.request_id if token else None,
        )
        return respond("APPLIED", data)
    except TimeoutError:
        return respond("BLOCKED", data, ("PROPOSAL_EXPIRED",))
    except PermissionError:
        return respond("BLOCKED", data, ("APPROVAL_TOKEN_REJECTED",))
    except ValueError:
        return respond("BLOCKED", data, ("PROPOSAL_NOT_PENDING",))


@router.post("/night-permission", response_model=CommandReceipt)
def set_night_permission(
    request: Request,
    body: NightPermissionRequest,
    policy: Policy,
) -> CommandReceipt:
    """Switch tonight's entry permission on or off (CR-20261219); Telegram has the same switch."""
    store = _get_command_store(request)
    payload_hash, cached = _check_idempotency_or_cached(
        store, body.request_id, body.model_dump(mode="json")
    )
    if cached is not None:
        return cached

    def respond(status: str, issues: tuple[str, ...] = ()) -> CommandReceipt:
        return _command_receipt(
            request,
            policy,
            store,
            command_type="night-permission",
            status=status,
            body=body,
            payload_hash=payload_hash,
            reason=body.reason,
            effective_revision=store.get_revision(),
            data={"active": body.active},
            issues=issues,
        )

    owner = getattr(request.app.state, "night_permission", None)
    if owner is None:
        return respond("BLOCKED", ("NIGHT_PERMISSION_UNAVAILABLE",))
    current_rev = store.get_revision()
    if body.active and body.expected_revision != current_rev:  # switching off is never refused
        _audit_refusal(request, policy, "night-permission", body, payload_hash, "STALE_REVISION")
        raise _stale_revision(body.request_id, body.expected_revision, current_rev)
    _audit_intent(request, policy, "night-permission", body, payload_hash)
    principal = getattr(request.state, "principal", None)
    actor = f"dashboard:{getattr(principal, 'subject', 'unknown')}"
    refused = owner.set_night(body.active, actor=actor)
    return respond("APPLIED") if refused is None else respond("BLOCKED", (refused,))


RESET_TOKEN_TTL = timedelta(seconds=60)


@router.post("/kill-switch/reset", response_model=CommandReceipt)
def reset_kill_switch(
    request: Request,
    body: KillSwitchRequest,
    policy: Policy,
) -> CommandReceipt:
    """Disarm the kill switch only on fresh, healthy, authoritative evidence. Never resumes."""
    store = _get_command_store(request)
    payload_hash, cached = _check_idempotency_or_cached(
        store, body.request_id, body.model_dump(mode="json")
    )
    if cached is not None:
        return cached
    current_rev = store.get_revision()
    if body.expected_revision != current_rev:
        _audit_refusal(request, policy, "kill-switch/reset", body, payload_hash, "STALE_REVISION")
        raise _stale_revision(body.request_id, body.expected_revision, current_rev)

    def respond(status: str, issues: tuple[str, ...] = (), data: dict[str, Any] | None = None):
        return _command_receipt(
            request,
            policy,
            store,
            command_type="kill-switch/reset",
            status=status,
            body=body,
            payload_hash=payload_hash,
            reason=body.reason,
            effective_revision=store.get_revision(),
            data=data,
            issues=issues,
        )

    risk_engine = getattr(request.app.state, "risk_engine", None)
    if not callable(getattr(risk_engine, "reset_kill_switch", None)):
        return respond("BLOCKED", ("RISK_AUTHORITY_UNAVAILABLE",))
    try:
        active = bool(risk_engine.is_kill_switch_active)
    except Exception:
        return respond("BLOCKED", ("RISK_AUTHORITY_UNAVAILABLE",))
    if not active:
        return respond("BLOCKED", ("KILL_SWITCH_NOT_ACTIVE",))

    issues: list[str] = []
    try:
        if risk_engine.verify_risk_state_integrity() is not True:
            issues.append("RISK_STATE_UNVERIFIED")
    except Exception:
        issues.append("RISK_STATE_UNVERIFIED")
    mode_store = getattr(request.app.state, "mode_store", None)
    try:
        if (
            not callable(getattr(mode_store, "verify_journal_integrity", None))
            or mode_store.verify_journal_integrity() is not True
        ):
            issues.append("MODE_JOURNAL_UNVERIFIED")
    except Exception:
        issues.append("MODE_JOURNAL_UNVERIFIED")

    report = None
    service = None
    try:
        service = _production_authority(request)
        report = _reconciliation_authority(service)
    except Exception:
        issues.append("RECONCILIATION_GATE_FAILED")
    try:
        if service is None:
            raise CommandAuthorityError("EXECUTION_AUTHORITY_UNAVAILABLE")
        # The live trader reports halted=True while the kill switch is engaged: that is the
        # halt this command clears, so it cannot be a precondition. Sound only where halted
        # means the kill switch: ExecutionStateStore's halted is a ledger fault latch (overfill,
        # conflicting fill) and must not be waved through if that store ever gets commands.
        _execution_authority(service, allow_halted=True)
    except CommandAuthorityError as exc:
        unknown = str(exc) == "UNKNOWN_ORDERS_EXIST"
        issues.append("UNKNOWN_ORDERS_EXIST" if unknown else "EXECUTION_GATE_FAILED")
    except Exception:
        issues.append("EXECUTION_GATE_FAILED")
    if issues or report is None:
        return respond("BLOCKED", tuple(dict.fromkeys(issues)))

    principal = getattr(request.state, "principal", None)
    operator = f"dashboard:{getattr(principal, 'subject', 'unknown')}"
    now = datetime.now(UTC)
    intent_id = _audit_intent(request, policy, "kill-switch/reset", body, payload_hash)
    evidence = HealthEvidence(
        timestamp_utc=report.evaluated_at,
        reconciliation_healthy=True,
        unknown_orders_count=0,
        source="production.reconciliation",
    )
    token = None
    if getattr(risk_engine, "reset_confirmation_secret", None) is not None:
        token = risk_engine.generate_reset_token(
            operator_id=operator, nonce=body.request_id, expires_at=now + RESET_TOKEN_TTL
        )
    try:
        risk_engine.reset_kill_switch(
            operator_id=operator,
            reason=body.reason,
            evidence=evidence,
            confirmation_token=token,
            token_nonce=body.request_id if token else None,
            at=now,
        )
    except RuntimeError as exc:
        return respond("BLOCKED", (str(exc).split(":", 1)[0],))
    except (PermissionError, TimeoutError, ValueError) as exc:
        return respond("BLOCKED", (f"RESET_REJECTED:{type(exc).__name__}",))

    receipt = CommandReceipt(
        request_id=body.request_id,
        command_type="kill-switch/reset",
        status="APPLIED",
        actor=policy.actor_class.value,
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=body.expected_revision + 1,
        created_at_utc=datetime.now(UTC),
        data={
            "kill_switch_active": False,
            "next_step": "Entries stay paused: run Resume once its own gates pass.",
        },
        audit_event_id=intent_id,
    )
    new_rev = _commit_applied_or_stale(
        store,
        request_id=body.request_id,
        payload_hash=payload_hash,
        receipt=receipt,
        expected_revision=body.expected_revision,
    )
    _record_audit(
        request,
        policy,
        command_type="kill-switch/reset",
        status="APPLIED",
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=new_rev,
        payload_hash=payload_hash,
        details={"intent_audit_event_id": intent_id},
    )
    return receipt
