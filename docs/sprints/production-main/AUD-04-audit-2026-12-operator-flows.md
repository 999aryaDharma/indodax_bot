# AUD-04 — Audit 2026-12 operator flows in the console

## Metadata

Status: REVIEW

Priority: P0 | Type: corrective | Domain: production-main | Portfolio: CORE

Implementation Owner: agent sessions (see handoff/evidence) | Independent Reviewer: UNASSIGNED (pending independent merge review)

Recommended Branch: `feat/aud-04-audit-2026-12-operator-flows`

Requirements: FR-22 | Legacy tasks: none

External gates: No activation implied; data/policy validity and G0-G7 still apply.

Audit 2026-12-10 wave 1: implemented in the working tree, agent review plus one fix round and a delta re-review returned APPROVE. That is not the independent merge review AGENTS.md requires; no commit or deploy is implied.

## Goal

The owner can see what became of each approval and always reach Halt, with copy that matches what the trader does.

## Why This Sprint Exists

Audit 2026-12-10 UI C1/C2: approve != order and the UI did not say so; the Halt button disappeared exactly when the overview failed.

Recorded after the fact (audit 2026-12-10, finding I3): the manifest did not describe this work.

## Depends On

- PM-10 — Live trading with manual approval
- UI-03 — Guarded portfolio and strategy operator workflows

## Unlocks

No mandatory dependent sprint.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `DESIGN.md`
- `docs/runbooks/LIVE-TRADING-RUNBOOK.md`

## Current Context

Audit wave 1 (UI/UX), working tree.

## In Scope

- `frontend/src/features/production/{Today,approvals,commands,pages}.tsx`
- `api/services/agents_approvals.py` execution state
- `docs/PANDUAN-PEMAKAIAN.md`

## Out of Scope

- new Production capabilities
- proposal TTL (owner decision)

## User / Actor Behavior

The owner/operator uses the capability through the entry points and pages named in Planned Files; no agent action beyond what the contract states.

## Functional Requirements

Approval items carry their execution outcome; Halt card renders even when the overview fails; reject needs a reason; the Resume checklist reports unknown as unknown and failures as failures; kill-switch copy says positions are not sold and stops do not run during HALT; Pause Entry is recommended.

## Domain Rules / Invariants

- Decimal money, UTC timestamps, closed bars only; unknown is never zero.
- Fail closed with a named reason; no silent default.
- Research never acquires Production credentials or write capability.

## Architecture / Design Contract

Keeps the existing layering (`data -> features -> strategy/model -> portfolio -> risk -> OMS -> venue`); architecture tests in `tests/architecture` must pass.

## Planned Files / Artifacts

- `frontend/src/features/production/Today.tsx`
- `frontend/src/features/production/approvals.tsx`
- `frontend/src/features/production/commands.tsx`
- `frontend/src/features/production/pages.tsx`
- `src/indodax_lab/api/services/agents_approvals.py`
- `frontend/src/features/production/audit-ui.test.tsx`

## Interfaces & Contracts

Approval items carry their execution outcome; Halt card renders even when the overview fails; reject needs a reason; the Resume checklist reports unknown as unknown and failures as failures; kill-switch copy says positions are not sold and stops do not run during HALT; Pause Entry is recommended.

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
| AUD-04-AC0 | `frontend/src/features/production/audit-ui.test.tsx::labels what became of each approval` | The console labels what became of each approval |
| AUD-04-AC1 | `frontend/src/features/production/audit-ui.test.tsx::renders the kill switch card although the overview failed` | The kill switch card renders although the overview failed |
| AUD-04-AC2 | `frontend/src/features/production/audit-ui.test.tsx::checklist reports unknown as unknown and failures as failures` | The Resume checklist reports unknown as unknown and failures as failures |

## Failure / Edge Cases

Missing or stale input, partial data, restart and replay: each must fail closed with a named reason (see tests).

## Security / Privacy / Safety

No credentials in Research, logs or artifacts; no withdrawal capability.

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
| AUD-04-AC0 | The console labels what became of each approval |
| AUD-04-AC1 | The kill switch card renders although the overview failed |
| AUD-04-AC2 | The Resume checklist reports unknown as unknown and failures as failures |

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

The reviewer records the verdict, commit SHA and test commands in `docs/sprints/handoffs/AUD-04-HANDOFF.md` before any status change.

## Ready-to-Run Implementation Prompt

Review AUD-04 (Audit 2026-12 operator flows in the console): read the Required Reading, run the Required Tests, verify each Acceptance Criterion against Planned Files, and report Critical / Important / Minor findings per AGENTS.md. Do not implement new scope.
