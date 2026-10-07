"""Production readiness gates G0-G7: frozen definitions plus recorded sign-offs, never inferred.

The requirement text comes from docs/production/main/SOP-AND-GATES.md. A gate passes only when a
sign-off record says so; metrics that the console can observe itself (open incidents) are shown as
observed, everything else as recorded or NOT EVALUATED. Passing numbers never promote anything.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SOURCE = "production.readiness_registry"
REGISTRY_FILE = "readiness.json"
STATUSES = ("PASS", "IN_REVIEW", "IN_PROGRESS", "BLOCKED", "NOT_STARTED")


@dataclass(frozen=True)
class Requirement:
    key: str
    label: str
    target: float | None = None  # numeric target; None = a yes/no check
    unit: str = ""
    comparison: str = ">="  # ">=" for progress counters, "==" for zero-tolerance counters


@dataclass(frozen=True)
class GateDefinition:
    id: str
    name: str
    summary: str
    requirements: tuple[Requirement, ...]


def _checks(prefix: str, *labels: str) -> tuple[Requirement, ...]:
    return tuple(Requirement(f"{prefix}.{i}", label) for i, label in enumerate(labels, 1))


GATES: tuple[GateDefinition, ...] = (
    GateDefinition(
        "G0",
        "Repository Truth",
        "Docs, code and runtime config agree",
        _checks(
            "G0",
            "Fresh checkout is reproducible",
            "Full CI green on the release SHA",
            "Strict lint/type/static checks for production modules",
            "Dependency lock and environment identity",
            "Secret and history scan",
            "No critical dependency or security finding",
            "Protected release refs",
            "Auditable candidate and release provenance",
        ),
    ),
    GateDefinition(
        "G1",
        "Trusted Data",
        "Candles and trade history audited",
        _checks(
            "G1",
            "Causal, point-in-time data",
            "No future or target leakage",
            "Train-only transforms",
            "Historical cost and fee policy versioned",
            "Unknown cost periods fail closed",
            "Deterministic ledger replay",
            "Simulator covers rejects, latency, partial and conservative fills",
            "Dataset quality evidence",
        ),
    ),
    GateDefinition(
        "G2",
        "Candidate Evidence",
        "Walk-forward and cost-adjusted evidence",
        _checks(
            "G2",
            "Immutable candidate",
            "Strategy, model and config hashes",
            "Train, validation and sealed-test separation",
            "Failed trials retained",
            "Parameter-stability and cost-stress evidence",
            "No test-period retuning",
            "Exact Git and environment identity",
        ),
    ),
    GateDefinition(
        "G3",
        "Forward Shadow",
        "90 days and 100 closed trades, with clean operations",
        (
            Requirement("G3.days", "Elapsed shadow time", 90, "d"),
            Requirement("G3.trades", "Closed trades", 100),
            Requirement("G3.incidents", "Unresolved incidents", 0, comparison="=="),
            Requirement("G3.ledger_breaches", "Ledger breaches", 0, comparison="=="),
            Requirement("G3.risk_breaches", "Risk breaches", 0, comparison="=="),
            Requirement("G3.regimes", "Regime coverage", 3, " regimes"),
            Requirement("G3.recovery", "Restart and recovery demonstrated"),
            Requirement("G3.costs", "Fee and slippage evidence"),
            Requirement("G3.unchanged", "Candidate unchanged throughout"),
        ),
    ),
    GateDefinition(
        "G4",
        "Operational Readiness",
        "Target host benchmarked and drilled",
        _checks(
            "G4",
            "CPU, RAM, disk, network, API and fsync benchmark",
            "p50/p95/p99 latency evidence",
            "Process supervision and liveness/readiness",
            "Clock and NTP guard",
            "Telemetry and alerts tested",
            "Backup and real restore drill",
            "Measured RPO and RTO",
            "Failure drills (network, DNS, 429/5xx, process kill, disk full, clock jump)",
            "Secret rotation rehearsal",
            "Venue minimum order, fee/tax and API behaviour verified",
        ),
    ),
    GateDefinition(
        "G5",
        "Private Read-Only",
        "Requires G4 before a read-only key is issued",
        _checks(
            "G5",
            "Real account authentication succeeds",
            "Balance, open-order, order and fill reads proven",
            "Timestamp and recvWindow behaviour proven",
            "Auth failure, rate limit and outage handling observed",
            "Private payload redaction verified",
            "Ledger and OMS reconcile against the venue over an extended run",
            "Cursor restart behaviour proven",
        ),
    ),
    GateDefinition(
        "G6",
        "Manual Micro-Live",
        "Requires G0-G5",
        _checks(
            "G6",
            "One reviewed candidate",
            "Tiny bounded capital",
            "Narrow allowlisted universe",
            "Explicit human approval per order",
            "Fresh revalidation immediately before write",
            "Order-write key has no withdrawal permission",
            "Fill-to-ledger-to-OMS-to-reconciliation closes",
            "Operator present",
            "Incident procedure tested",
        ),
    ),
    GateDefinition(
        "G7",
        "Autonomous Limited",
        "Requires G6 evidence",
        _checks(
            "G7",
            "Bounded capital and universe",
            "Bounded order notional, rate, daily loss and drawdown",
            "Immutable candidate",
            "No online learning or automatic model promotion",
            "Central risk authority",
            "Continuous reconciliation",
            "Auto-halt on stale market, model mismatch, reconciliation breach or UNKNOWN state",
            "Observability and recovery proven",
        ),
    ),
)


def read_registry(root: Path) -> dict[str, Any] | None:
    """Registry for the console. A sign-off journal, when present, is the only authority: a
    broken chain reads as absent (nothing passes). Without one, the hand-kept file is read."""
    from indodax_lab.api.services.readiness_journal import (
        JOURNAL_FILE,
        SignoffError,
        derive_registry,
    )

    if (Path(root) / JOURNAL_FILE).is_file():
        try:
            return derive_registry(Path(root))
        except (SignoffError, OSError, ValueError):
            return None
    path = Path(root) / REGISTRY_FILE
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def registry_reader(root: Path) -> Callable[[], dict[str, Any] | None]:
    return lambda: read_registry(root)


def _met(requirement: Requirement, current: float | None, checked: bool | None) -> str:
    if requirement.target is None:
        return "MET" if checked else "NOT_EVALUATED"
    if current is None:
        return "NOT_EVALUATED"
    ok = (
        current >= requirement.target
        if requirement.comparison == ">="
        else current == requirement.target
    )
    return "MET" if ok else "IN_PROGRESS"


def build_readiness(
    registry: dict[str, Any] | None,
    *,
    mode: str | None,
    observed: dict[str, float] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Plain dict mirroring `ReadinessView` (validated by the router's contract)."""
    gates_in = (registry or {}).get("gates", {}) if registry else {}
    requirements_in = (registry or {}).get("requirements", {}) if registry else {}
    observed = observed or {}
    gates: list[dict[str, Any]] = []
    previous_pass = True
    for definition in GATES:
        record = gates_in.get(definition.id, {}) if isinstance(gates_in, dict) else {}
        declared = record.get("status") if record.get("status") in STATUSES else None
        status = declared or ("NOT_STARTED" if previous_pass else "LOCKED")
        if declared is None and not previous_pass:
            status = "LOCKED"
        rows = []
        for requirement in definition.requirements:
            entry = (
                requirements_in.get(requirement.key, {})
                if isinstance(requirements_in, dict)
                else {}
            )
            if requirement.key in observed:
                current, source = observed[requirement.key], "OBSERVED"
            elif "current" in entry:
                current, source = float(entry["current"]), "RECORDED"
            else:
                current, source = None, "NONE"
            checked = bool(entry.get("met")) if requirement.target is None else None
            rows.append(
                {
                    "key": requirement.key,
                    "label": requirement.label,
                    "current": current,
                    "target": requirement.target,
                    "unit": requirement.unit,
                    "status": _met(requirement, current, checked),
                    "source": source if (current is not None or checked) else "NONE",
                    "evidence": entry.get("evidence"),
                }
            )
        gates.append(
            {
                "id": definition.id,
                "name": definition.name,
                "summary": definition.summary,
                "status": status,
                "signed_off_by": record.get("signed_off_by") if status == "PASS" else None,
                "signed_off_at": record.get("signed_off_at") if status == "PASS" else None,
                "note": record.get("note"),
                "requirements": rows,
            }
        )
        previous_pass = status == "PASS"
    unmet = [g["id"] for g in gates[:6] if g["status"] != "PASS"]
    next_mode = {
        "DISABLED": "READ_ONLY",
        "READ_ONLY": "SHADOW",
        "SHADOW": "MANUAL_APPROVAL",
        "MANUAL_APPROVAL": "AUTONOMOUS_LIMITED",
    }.get(mode or "")
    next_unmet = (
        unmet
        if next_mode == "MANUAL_APPROVAL"
        else (
            [g["id"] for g in gates if g["status"] != "PASS"]
            if next_mode == "AUTONOMOUS_LIMITED"
            else []
        )
    )
    first_open = next((g["id"] for g in gates if g["status"] != "PASS"), None)
    return {
        "gates": gates,
        "current_mode": mode,
        "next_mode": next_mode,
        "unmet_gates": next_unmet,
        "next_review": first_open,
        "registry_present": registry is not None,
        "as_of": (now or datetime.now(UTC)),
    }
