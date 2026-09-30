# API-08 — Production operational read composition

## Metadata

Status: REVIEW
Owner: /root | Reviewer: /root/operational_read_reviewer | Branch: dev | Base: 8f35afba45ae547fa731b6fd3f71824834221cb0

## Goal

Expose existing Production owner read models without adding trading authority.

## Why This Sprint Exists

The runtime previously injected only the account provider, leaving operational sources unavailable.

## Depends On

API-07 — Tailscale-authenticated Production read composition; DONE in manifest.

## Unlocks

No mandatory dependent sprint.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/production/main/README.md`
- `docs/implementation/CONTRACTS.md`
- `docs/decisions/CR-20260930-production-operational-read-composition.md`

## Current Context

Owner approved CR and native implementation plan on 2026-09-30. Existing dirty UI work is preserved. Actual ASUS owner mapping is not verified.

## In Scope

Explicit owner injections; reconciliation/release/fills/audit callbacks; evidence validation; read-only SQLite restoration using existing logic.

## Out of Scope

New trading commands, writer construction, live credentials, deployment, host access, historical readiness evidence repair.

## User / Actor Behavior

Authenticated operators read the existing snapshot; unavailable sources stay explicit.

## Functional Requirements

FR-23: existing control-plane reads retain authentication and Production/Research isolation.

## Domain Rules / Invariants

No guessed authority, balance, health, revision or observation time. Namespace-bearing Research owners are rejected before client construction. Unmarked existing in-process owners are trusted injections from the Production runtime, not authenticated proof of host isolation.

## Architecture / Design Contract

Reuse create_app and immutable views. Exact expected resource source identity; aware observation timestamps; 30-second existing freshness policy. No automatic operational readers. SQLite mode=ro and query_only, consistent transaction, same integrity verification as restore. WAL coordination may require existing sidecars and remains a host qualification concern; no journal configuration or database initialization.

## Planned Files / Artifacts

control_plane.py, api/app.py, production_read.py, execution/state_store.py; API unit/integration regression tests; API-08 handoff.

## Interfaces & Contracts

Optional explicit mode_store/execution_store/risk_engine and four typed callbacks. Existing HTTP schema remains unchanged. Callback execution is trusted internal owner code; API does not execute arbitrary external instructions.

## Data / Persistence Impact

No schema changes. Read-only restore refuses missing databases and never calls recovery or initialization.

## API / External Contract Impact

Existing read endpoints and aggregate revision now include operational evidence. Commands remain disabled in canonical runtime.

## UI / UX Behavior

Existing dashboard consumes the same snapshot; stale/unknown data must not become healthy.

## Implementation Steps

Behavior RED; implement minimal owner forwarding and evidence checks; GREEN; subsystem/full-safe-suite checks; commit; independent review; batch fixes if needed.

## Required Tests

Owner forwarding, all four callbacks, Research identities, invalid/future/naive/stale timestamps, callback failure redaction, one account fetch, aggregate revision changes, SQL trace and missing database.

## Failure / Edge Cases

Fail one resource closed without suppressing independent account/orders. Wrong view types fail closed. Unavailable source payloads are stripped.

## Security / Privacy / Safety

No live keys or host modifications. Fake network and temp databases only. Read capability unchanged; no command route activation.

## Concurrency / Idempotency

One SQLite read transaction under the existing store lock. Callback owners must publish internally consistent detached views; cross-owner atomicity is not promised.

## Performance Constraints

No additional dependencies or background workers; one reader invocation per resource per snapshot.

## Observability

Stable unavailable reason codes; no raw exception text in responses. Resource provenance remains distinct.

## Migration / Backward Compatibility

Optional arguments preserve existing startup. restore() retains writer-runtime behavior by default; dashboard selects read_only=True for real ExecutionStateStore.

## Rollback / Recovery

Revert scoped commit; omit operational readers to restore explicit unavailable behavior. Never mutate live state to test rollback.

## Acceptance Criteria

- API-08-AC0: Existing owners and typed readers reach the authenticated snapshot
- API-08-AC1: Invalid source or timestamp fails closed without hiding other sources
- API-08-AC2: Database reads never initialize missing state or configure WAL

## Definition of Done

Exact committed SHA, recorded tests, independent PASS; local DONE never implies ASUS activation or completed soak gates.

## Reviewer Checklist

Inspect all scoped diff and adjacent contracts; consolidate blocking findings once; verify no invented host authority, freshness or safety evidence.

## Commit Guidance

Stage explicit owned paths only. Preserve unrelated UI/user changes. No push, merge or deploy.

## Handoff Requirements

Exact SHA, commands/exits, review verdict, deviations and external gates.

## Ready-to-Run Implementation Prompt

Execute approved operational-read plan locally with fake providers; implement no writer startup; verify evidence and read-only state behavior; independent review before DONE.
