# MKT-01 — Shared market feed journal

## Metadata

Status: REVIEW

Priority: P2 | Type: integration | Domain: market-data | Portfolio: CORE

Implementation Owner: agent sessions (see handoff/evidence) | Independent Reviewer: UNASSIGNED (pending independent merge review)

Recommended Branch: `feat/mkt-01-shared-market-feed-journal`

Requirements: FR-02 | Legacy tasks: none

External gates: No activation implied; data/policy validity and G0-G7 still apply.

Implemented; not independently merge-reviewed. REVIEW means: the code and tests exist in the repository (paths below), nothing here is DONE until an independent reviewer passes it and the owner authorizes the merge.

## Goal

Smallest slice of the Shared Market Runtime: one feed owner journals closed bars and Research consumers read by cursor.

## Why This Sprint Exists

ADR-008 wants one WebSocket/feed owner; the slice shipped with PM-10 without a sprint.

Recorded after the fact (audit 2026-12-10, finding I3): the manifest did not describe this work.

## Depends On

- DATA-05 — Reliable forward market collection
- MVP-01 — Research to forward shadow on real data

## Unlocks

No mandatory dependent sprint.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/decisions/ADR-008-shared-market-runtime-and-asus-edge.md`
- `docs/production/research-workbench/SHARED-MARKET-RUNTIME.md`

## Current Context

Code and tests exist; NOT WIRED on ASUS: the deployed shadow feed still polls the venue itself (audit 2026-12-10, GELOMBANG-2 'NOT WIRED').

## In Scope

- `market/bar_journal.py`
- `cli/market_runtime.py`
- journal consumer in `cli/shadow.py`

## Out of Scope

- WebSocket ownership
- feature/prediction cache
- Production consumption

## User / Actor Behavior

The owner/operator uses the capability through the entry points and pages named in Planned Files; no agent action beyond what the contract states.

## Functional Requirements

`cli/market_runtime.py` polls public closed bars once per interval and appends them to a journal (one owner per journal, OS lock; first run backfills); a revised bar never rewrites history; a torn line is invisible; `cli.shadow run --journal` reads the journal instead of the venue.

## Domain Rules / Invariants

- Decimal money, UTC timestamps, closed bars only; unknown is never zero.
- Fail closed with a named reason; no silent default.
- Research never acquires Production credentials or write capability.

## Architecture / Design Contract

Keeps the existing layering (`data -> features -> strategy/model -> portfolio -> risk -> OMS -> venue`); architecture tests in `tests/architecture` must pass.

## Planned Files / Artifacts

- `src/indodax_lab/market/bar_journal.py`
- `src/indodax_lab/cli/market_runtime.py`
- `tests/unit/lab/market/test_bar_journal.py`

## Interfaces & Contracts

`cli/market_runtime.py` polls public closed bars once per interval and appends them to a journal (one owner per journal, OS lock; first run backfills); a revised bar never rewrites history; a torn line is invisible; `cli.shadow run --journal` reads the journal instead of the venue.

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
| MKT-01-AC0 | `tests/unit/lab/market/test_bar_journal.py::test_owner_backfills_then_appends_only_new_closed_bars` | The owner backfills, then appends only new closed bars |
| MKT-01-AC1 | `tests/unit/lab/market/test_bar_journal.py::test_a_revised_bar_never_rewrites_history` | A revised bar never rewrites history |
| MKT-01-AC2 | `tests/unit/lab/market/test_bar_journal.py::test_only_one_owner_per_journal` | Only one owner per journal |
| MKT-01-AC3 | `tests/unit/lab/market/test_bar_journal.py::test_shadow_consumers_read_the_journal_not_the_venue` | Shadow consumers read the journal, not the venue |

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
| MKT-01-AC0 | The owner backfills, then appends only new closed bars |
| MKT-01-AC1 | A revised bar never rewrites history |
| MKT-01-AC2 | Only one owner per journal |
| MKT-01-AC3 | Shadow consumers read the journal, not the venue |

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

The reviewer records the verdict, commit SHA and test commands in `docs/sprints/handoffs/MKT-01-HANDOFF.md` before any status change.

## Ready-to-Run Implementation Prompt

Review MKT-01 (Shared market feed journal): read the Required Reading, run the Required Tests, verify each Acceptance Criterion against Planned Files, and report Critical / Important / Minor findings per AGENTS.md. Do not implement new scope.
