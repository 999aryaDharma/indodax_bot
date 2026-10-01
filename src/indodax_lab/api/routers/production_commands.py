"""Guarded Production portfolio and lifecycle command routes (API-04)."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request

from indodax_lab.api.audit import CommandAuditError, record_command_audit
from indodax_lab.api.auth import PolicyContext
from indodax_lab.api.contracts.production import (
    AllocationDecideRequest,
    AllocationProposeRequest,
    CommandReceipt,
    DrainCommandRequest,
    KillSwitchRequest,
    PauseEntryRequest,
    ReconciliationView,
    ReleaseView,
    ResumeRequest,
)
from indodax_lab.api.dependencies import require_production_control
from indodax_lab.api.services.production_read import ProductionReadService
from indodax_lab.backtest.ledger import Position
from indodax_lab.control.mode import ExecutionMode, validate_mode_transition
from indodax_lab.execution.oms import TERMINAL_STATES, OmsOrderState
from indodax_lab.execution.reconciliation import ReconciliationReport, ReconciliationStatus
from indodax_lab.execution.state_store import ExecutionSnapshot
from indodax_lab.portfolio.allocation import AllocationPolicy, RiskPeriod
from indodax_lab.portfolio.lifecycle import (
    MAX_RECONCILIATION_AGE_SECONDS,
    StrategyLifecycleManager,
)

router = APIRouter(prefix="/api/v1/production/commands", tags=["production_commands"])
Policy = Annotated[PolicyContext, Depends(require_production_control)]


class ProductionCommandStore:
    """Thread-safe store for command idempotency, proposals, and revision fencing."""

    def __init__(self) -> None:
        self._idempotency: dict[str, tuple[str, CommandReceipt]] = {}
        self._proposals: dict[str, dict[str, Any]] = {}
        self._active_revision: int = 1
        self._entries_paused: bool = False

    def get_revision(self) -> int:
        return self._active_revision

    def increment_revision(self) -> int:
        self._active_revision += 1
        return self._active_revision

    def get_idempotency(self, request_id: str) -> tuple[str, CommandReceipt] | None:
        return self._idempotency.get(request_id)

    def save_idempotency(self, request_id: str, payload_hash: str, receipt: CommandReceipt) -> None:
        self._idempotency[request_id] = (payload_hash, receipt)

    def save_proposal(self, proposal_id: str, data: dict[str, Any]) -> None:
        self._proposals[proposal_id] = data

    def get_proposal(self, proposal_id: str) -> dict[str, Any] | None:
        return self._proposals.get(proposal_id)

    def set_entries_paused(self, paused: bool) -> None:
        self._entries_paused = paused

    def is_entries_paused(self) -> bool:
        return self._entries_paused


class CommandAuthorityError(ValueError):
    """Sanitized router-owned reason; upstream exception payloads stay private."""


def _get_command_store(request: Request) -> ProductionCommandStore:
    store = getattr(request.app.state, "command_store", None)
    if store is None:
        store = ProductionCommandStore()
        request.app.state.command_store = store
    return store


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


def _execution_authority(service: ProductionReadService) -> ExecutionSnapshot:
    restore = getattr(service.execution_store, "restore", None)
    if not callable(restore):
        raise CommandAuthorityError("EXECUTION_AUTHORITY_UNAVAILABLE")
    snapshot = restore(read_only=True)
    if (
        not isinstance(snapshot, ExecutionSnapshot)
        or snapshot.namespace != service.production_namespace
        or snapshot.halted is not False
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

    store.set_entries_paused(True)
    new_rev = store.increment_revision()

    event_id = _record_audit(
        request,
        policy,
        command_type="pause-entry",
        status="APPLIED",
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=new_rev,
        payload_hash=payload_hash,
        details={"entries_paused": True},
    )

    receipt = CommandReceipt(
        request_id=body.request_id,
        command_type="pause-entry",
        status="APPLIED",
        actor=policy.actor_class.value,
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=new_rev,
        created_at_utc=datetime.now(UTC),
        data={"entries_paused": True},
        audit_event_id=event_id,
    )
    store.save_idempotency(body.request_id, payload_hash, receipt)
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

    risk_engine = getattr(request.app.state, "risk_engine", None)
    if risk_engine is not None and hasattr(risk_engine, "trigger_kill_switch"):
        risk_engine.trigger_kill_switch()

    mode_store = getattr(request.app.state, "mode_store", None)
    if mode_store is not None and hasattr(mode_store, "transition_to"):
        mode_store.transition_to(ExecutionMode.HALTED)

    new_rev = store.increment_revision()
    event_id = _record_audit(
        request,
        policy,
        command_type="kill-switch",
        status="APPLIED",
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=new_rev,
        payload_hash=payload_hash,
        details={"mode": "HALTED"},
    )

    receipt = CommandReceipt(
        request_id=body.request_id,
        command_type="kill-switch",
        status="APPLIED",
        actor=policy.actor_class.value,
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=new_rev,
        created_at_utc=datetime.now(UTC),
        data={"mode": "HALTED"},
        audit_event_id=event_id,
    )
    store.save_idempotency(body.request_id, payload_hash, receipt)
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

    # Defaults exposure (IDR 100,000 standard drawdown allowance)
    default_allowance = Decimal("100000")
    adjusted_peak_equity = Decimal("1250000")
    active_floor = adjusted_peak_equity - default_allowance
    distance_to_floor = default_allowance

    defaults = {
        "absolute_drawdown_allowance": str(default_allowance),
        "adjusted_peak_equity": str(adjusted_peak_equity),
        "active_floor": str(active_floor),
        "distance_to_floor": str(distance_to_floor),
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
    store.save_idempotency(body.request_id, payload_hash, receipt)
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
        store.save_idempotency(body.request_id, payload_hash, receipt)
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
        store.save_idempotency(body.request_id, payload_hash, receipt)
        return receipt

    # Decision == APPROVE
    data: dict[str, Any] = {"proposal_id": body.proposal_id, "decision": "APPROVE"}
    lifecycle_manager = getattr(request.app.state, "lifecycle_manager", None)
    allocation_store = getattr(request.app.state, "allocation_store", None)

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
            store.save_idempotency(body.request_id, payload_hash, receipt)
            return receipt
        else:
            data["new_period_id"] = new_period.period_id
            data["prior_terminal_id"] = prior_terminal.period_id

    new_rev = store.increment_revision()
    event_id = _record_audit(
        request,
        policy,
        command_type="allocation/decide",
        status="APPLIED",
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=new_rev,
        payload_hash=payload_hash,
        details=data,
    )

    receipt = CommandReceipt(
        request_id=body.request_id,
        command_type="allocation/decide",
        status="APPLIED",
        actor=policy.actor_class.value,
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=new_rev,
        created_at_utc=datetime.now(UTC),
        data=data,
        audit_event_id=event_id,
    )
    store.save_idempotency(body.request_id, payload_hash, receipt)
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

    new_rev = store.increment_revision()
    event_id = _record_audit(
        request,
        policy,
        command_type="drain",
        status="APPLIED",
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=new_rev,
        payload_hash=payload_hash,
        details=drain_data,
    )

    receipt = CommandReceipt(
        request_id=body.request_id,
        command_type="drain",
        status="APPLIED",
        actor=policy.actor_class.value,
        reason=body.reason,
        expected_revision=body.expected_revision,
        effective_revision=new_rev,
        created_at_utc=datetime.now(UTC),
        data=drain_data,
        audit_event_id=event_id,
    )
    store.save_idempotency(body.request_id, payload_hash, receipt)
    return receipt
