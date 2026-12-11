# AUD-01 — Audit 2026-12 money-path fixes

## Metadata

Status: REVIEW

Priority: P0 | Type: corrective | Domain: production-main | Portfolio: CORE

Implementation Owner: agent sessions (see handoff/evidence) | Independent Reviewer: UNASSIGNED (pending independent merge review)

Recommended Branch: `feat/aud-01-audit-2026-12-money-path-fixes`

Requirements: FR-23 | Legacy tasks: none

External gates: Real money. No resume is implied; venue facts (J4) need one supervised minimum trade.

Audit 2026-12-10 wave 1: implemented in the working tree, agent review plus one fix round and a delta re-review returned APPROVE. That is not the independent merge review AGENTS.md requires; no commit or deploy is implied.

## Goal

The live trader's exit and UNKNOWN paths cannot lose money through replay, a single uncertain order or a misread venue error.

## Why This Sprint Exists

Audit 2026-12-10 C1/C2/C3 and I1-I7: a restart could force-sell positions and one UNKNOWN order froze every stop with no way out.

Recorded after the fact (audit 2026-12-10, finding I3): the manifest did not describe this work.

## Depends On

- PM-10 — Live trading with manual approval

## Unlocks

No mandatory dependent sprint.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/runbooks/LIVE-TRADING-RUNBOOK.md`
- `docs/implementation/PRODUCTION-RISK-POLICY-V1.md`
- `docs/implementation/GAP-REGISTER.md`

## Current Context

Audit wave 1 (Production), working tree.

## In Scope

- `runtime/exits.py`
- `runtimes/production/live.py`
- `execution/order_router.py`
- `execution/indodax_trading.py`
- `execution/reconciliation_coordinator.py`
- `control/pipeline.py`, `control/approval_telegram.py`
- `cli/resolve_unknown.py`

## Out of Scope

- the HALT-vs-stops owner decision
- Risk Policy v1 numbers
- venue facts still to be proven with a real minimum trade (J4)

## User / Actor Behavior

The owner/operator uses the capability through the entry points and pages named in Planned Files; no agent action beyond what the contract states.

## Functional Requirements

Replayed bars older than the last seen bar or the entry fill never advance exit state; a bar that gaps through the stop fills at its open; an entry whose ask is at or below its stop is refused; venue 'not found' is inconclusive until verified and a credential error is never read as not-found; a transport failure never counts as not-found; UNKNOWN freezes only its pair; owner resolution via an audited CLI that needs venue evidence.

## Domain Rules / Invariants

- Decimal money, UTC timestamps, closed bars only; unknown is never zero.
- Fail closed with a named reason; no silent default.
- Research never acquires Production credentials or write capability.

## Architecture / Design Contract

Keeps the existing layering (`data -> features -> strategy/model -> portfolio -> risk -> OMS -> venue`); architecture tests in `tests/architecture` must pass.

## Planned Files / Artifacts

- `src/indodax_lab/runtime/exits.py`
- `src/indodax_lab/runtimes/production/live.py`
- `src/indodax_lab/execution/order_router.py`
- `src/indodax_lab/execution/indodax_trading.py`
- `src/indodax_lab/execution/reconciliation_coordinator.py`
- `src/indodax_lab/cli/resolve_unknown.py`
- `tests/unit/lab/execution/test_audit_2026_12_money_path.py`
- `tests/unit/lab/cli/test_resolve_unknown_cli.py`
- `tests/integration/lab/test_production_live_trader.py`

## Interfaces & Contracts

Replayed bars older than the last seen bar or the entry fill never advance exit state; a bar that gaps through the stop fills at its open; an entry whose ask is at or below its stop is refused; venue 'not found' is inconclusive until verified and a credential error is never read as not-found; a transport failure never counts as not-found; UNKNOWN freezes only its pair; owner resolution via an audited CLI that needs venue evidence.

## Data / Persistence Impact

Only the stores named by the contract; no migration of live state; tests use temporary roots.

## API / External Contract Impact

As named in Planned Files; no new venue write path beyond the contract.

## UI / UX Behavior

UI changes only where Planned Files name frontend files; otherwise none.

## Implementation Steps

Already implemented. Reviewer: read the contract, run the Required Tests, then check the invariants against the code in Planned Files.

## Required Tests

| Criterion | Test | Behavior |
|---|---|---|
| AUD-01-AC0 | `tests/unit/lab/execution/test_audit_2026_12_money_path.py::test_bars_older_than_the_last_seen_or_the_fill_never_advance_the_stop` | Bars older than the last seen bar or the fill never advance the stop |
| AUD-01-AC1 | `tests/unit/lab/execution/test_audit_2026_12_money_path.py::test_not_found_is_inconclusive_until_the_payload_is_verified` | Venue not-found is inconclusive until the payload is verified |
| AUD-01-AC2 | `tests/unit/lab/execution/test_audit_2026_12_money_path.py::test_a_transport_failure_never_counts_as_not_found` | A transport failure never counts as not-found |
| AUD-01-AC3 | `tests/unit/lab/cli/test_resolve_unknown_cli.py::test_a_credential_error_is_never_read_as_order_not_found` | A credential error is never read as order not-found |

## Failure / Edge Cases

Missing or stale input, partial data, restart and replay: each must fail closed with a named reason (see tests).

## Security / Privacy / Safety

No credentials in Research, logs or artifacts; no withdrawal capability. Security-critical: touches the real-money path; independent review is mandatory.

## Concurrency / Idempotency

One writer per store; retries never duplicate a financial effect.

## Performance Constraints

Must fit the ASUS co-tenant budget; no unbounded loops, queues or retries.

## Observability

Named reasons in logs/evidence; nothing reported as zero when it is unknown.

## Migration / Backward Compatibility

Logic changes are new versions; old evidence is not relabelled.

## Rollback / Recovery

Revert the listed files; stores written by this work are append-only or versioned, so a rollback leaves evidence intact.

## Acceptance Criteria

| Criterion | Behavior |
|---|---|
| AUD-01-AC0 | Bars older than the last seen bar or the fill never advance the stop |
| AUD-01-AC1 | Venue not-found is inconclusive until the payload is verified |
| AUD-01-AC2 | A transport failure never counts as not-found |
| AUD-01-AC3 | A credential error is never read as order not-found |

## Definition of Done

Independent merge review PASS recorded in a handoff/evidence entry, Required Tests green on CI (Python 3.11 Linux), strict ruff on touched modules, owner authorization to merge.

## Reviewer Checklist

- Contract matches the code in Planned Files.
- Required Tests exist and pass.
- No Production credential or write capability reachable from Research.
- No REVIEW item is reported as DONE or production ready.

## Commit Guidance

Stage explicit paths only (never `git add -A`; `dashboard.pen` is external). Do not push to `main`.

## Handoff Requirements

The reviewer records the verdict, commit SHA and test commands in `docs/sprints/handoffs/AUD-01-HANDOFF.md` before any status change.

## Ready-to-Run Implementation Prompt

Review AUD-01 (Audit 2026-12 money-path fixes): read the Required Reading, run the Required Tests, verify each Acceptance Criterion against Planned Files, and report Critical / Important / Minor findings per AGENTS.md. Do not implement new scope.
