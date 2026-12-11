# MVP-02 — Sized shared kernel and Production backup

## Metadata

Status: REVIEW

Priority: P0 | Type: corrective | Domain: runtime-parity | Portfolio: CORE

Implementation Owner: agent sessions (see handoff/evidence) | Independent Reviewer: UNASSIGNED (pending independent merge review)

Recommended Branch: `feat/mvp-02-sized-kernel-and-production-backup`

Requirements: FR-20 | Legacy tasks: none

External gates: No activation implied; data/policy validity and G0-G7 still apply.

Implemented; not independently merge-reviewed. REVIEW means: the code and tests exist in the repository (paths below), nothing here is DONE until an independent reviewer passes it and the owner authorizes the merge.

## Goal

Experiments and forward shadow agents size, settle and exit positions like a real portfolio; Production state has a verified daily backup.

## Why This Sprint Exists

The kernel passed raw intents through unsized and never sold: experiment order counts before 2026-10-09 were not backtests (MVP-02 handoff, GAP I3).

Recorded after the fact (audit 2026-12-10, finding I3): the manifest did not describe this work.

## Depends On

- MVP-01 — Research to forward shadow on real data
- RP-05 — Runtime parity qualification fixtures
- OPS-02 — Snapshot transfer and restore

## Unlocks

AUD-02, AUD-03

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/implementation/RUNTIME-PARITY.md`
- `docs/implementation/PRODUCTION-RISK-POLICY-V1.md`

## Current Context

Implemented 2026-10-09, handoff MVP-02, not independently reviewed. The judge's next-bar-open fill came later (AUD-03).

## In Scope

- `runtime/research_risk.py`
- kernel position keeping
- `evaluation/shared_cash.py`
- `cli/backup_state.py`

## Out of Scope

- Production sizing (Production sizes with its own risk policy)

## User / Actor Behavior

The owner/operator uses the capability through the entry points and pages named in Planned Files; no agent action beyond what the contract states.

## Functional Requirements

RuntimeKernel(keep_positions=True) sizes entries with the SIM-02 risk manager at Risk Policy v1.2 numbers, settles fills in the store ledger, arms/clears exit state from fills and stamps orders in market time; cross-pair shared cash; `cli/backup_state.py` writes OPS-02 bundles from a read-only source.

## Domain Rules / Invariants

- Decimal money, UTC timestamps, closed bars only; unknown is never zero.
- Fail closed with a named reason; no silent default.
- Research never acquires Production credentials or write capability.

## Architecture / Design Contract

Keeps the existing layering (`data -> features -> strategy/model -> portfolio -> risk -> OMS -> venue`); architecture tests in `tests/architecture` must pass.

## Planned Files / Artifacts

- `src/indodax_lab/runtime/research_risk.py`
- `src/indodax_lab/runtime/kernel.py`
- `src/indodax_lab/evaluation/shared_cash.py`
- `src/indodax_lab/cli/backup_state.py`
- `tests/unit/lab/runtime/test_position_keeping.py`
- `tests/unit/lab/evaluation/test_shared_cash.py`
- `tests/unit/lab/cli/test_backup_state.py`

## Interfaces & Contracts

RuntimeKernel(keep_positions=True) sizes entries with the SIM-02 risk manager at Risk Policy v1.2 numbers, settles fills in the store ledger, arms/clears exit state from fills and stamps orders in market time; cross-pair shared cash; `cli/backup_state.py` writes OPS-02 bundles from a read-only source.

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
| MVP-02-AC0 | `tests/unit/lab/runtime/test_position_keeping.py::test_entry_is_sized_by_the_risk_policy_and_settled_in_the_ledger` | An entry is sized by the risk policy and settled in the ledger |
| MVP-02-AC1 | `tests/unit/lab/runtime/test_position_keeping.py::test_stop_hit_sells_the_held_quantity_and_closes_the_exit_state` | A stop hit sells the held quantity and closes the exit state |
| MVP-02-AC2 | `tests/unit/lab/runtime/test_position_keeping.py::test_order_and_fill_times_are_market_time_not_collection_time` | Order and fill times are market time, not collection time |
| MVP-02-AC3 | `tests/unit/lab/cli/test_backup_state.py::test_backup_bundle_holds_a_consistent_copy_of_every_state_file` | A backup bundle holds a consistent copy of every state file |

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
| MVP-02-AC0 | An entry is sized by the risk policy and settled in the ledger |
| MVP-02-AC1 | A stop hit sells the held quantity and closes the exit state |
| MVP-02-AC2 | Order and fill times are market time, not collection time |
| MVP-02-AC3 | A backup bundle holds a consistent copy of every state file |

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

Existing handoff: `docs/sprints/handoffs/MVP-02-HANDOFF.md`. The reviewer records the verdict, commit SHA and test commands in `docs/sprints/handoffs/MVP-02-HANDOFF.md` before any status change.

## Ready-to-Run Implementation Prompt

Review MVP-02 (Sized shared kernel and Production backup): read the Required Reading, run the Required Tests, verify each Acceptance Criterion against Planned Files, and report Critical / Important / Minor findings per AGENTS.md. Do not implement new scope.
