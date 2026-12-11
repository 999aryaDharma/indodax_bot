# MVP-01 — Research to forward shadow on real data

## Metadata

Status: REVIEW

Priority: P0 | Type: integration | Domain: shadow | Portfolio: CORE

Implementation Owner: agent sessions (see handoff/evidence) | Independent Reviewer: UNASSIGNED (pending independent merge review)

Recommended Branch: `feat/mvp-01-research-to-forward-shadow`

Requirements: FR-12 | Legacy tasks: none

External gates: No activation implied; data/policy validity and G0-G7 still apply.

Implemented; not independently merge-reviewed. REVIEW means: the code and tests exist in the repository (paths below), nothing here is DONE until an independent reviewer passes it and the owner authorizes the merge.

## Goal

The owner's candidates go from real candles to forward shadow agents that receive the same causal context as replay.

## Why This Sprint Exists

Running the path showed C07/C08/C10/S06 abstained on every forward bar and SOL could not be planned, so G3 evidence could never accrue (MVP-01 handoff).

Recorded after the fact (audit 2026-12-10, finding I3): the manifest did not describe this work.

## Depends On

- RW5-01 — Isolated durable forward-shadow agents
- APP-11 — Canonical experiment execution and causal regime runtime

## Unlocks

MVP-02, MKT-01

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/implementation/MVP.md`
- `docs/implementation/RUNTIME-PARITY.md`

## Current Context

Implemented 2026-10-09, handoff MVP-01, not independently reviewed.

## In Scope

- `runtime/live_context.py`
- `paper/live_feed.py` context warmup
- candidate -> agent registration

## Out of Scope

- Production use
- tournament qualification

## User / Actor Behavior

The owner/operator uses the capability through the entry points and pages named in Planned Files; no agent action beyond what the contract states.

## Functional Requirements

CausalContextHistory keeps closed bars per pair and derives exactly the replay context (daily regime, MTF, first-seen), bounded window; the live feed warms it from history never published as events; candidate -> agent registration over the API.

## Domain Rules / Invariants

- Decimal money, UTC timestamps, closed bars only; unknown is never zero.
- Fail closed with a named reason; no silent default.
- Research never acquires Production credentials or write capability.

## Architecture / Design Contract

Keeps the existing layering (`data -> features -> strategy/model -> portfolio -> risk -> OMS -> venue`); architecture tests in `tests/architecture` must pass.

## Planned Files / Artifacts

- `src/indodax_lab/runtime/live_context.py`
- `src/indodax_lab/paper/live_feed.py`
- `src/indodax_lab/runtime/candidate.py`
- `tests/unit/lab/runtime/test_live_context.py`
- `tests/unit/lab/paper/test_live_feed.py`

## Interfaces & Contracts

CausalContextHistory keeps closed bars per pair and derives exactly the replay context (daily regime, MTF, first-seen), bounded window; the live feed warms it from history never published as events; candidate -> agent registration over the API.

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
| MVP-01-AC0 | `tests/unit/lab/runtime/test_live_context.py::test_live_context_equals_the_replay_context_of_the_same_closed_bars` | Live context equals the replay context of the same closed bars |
| MVP-01-AC1 | `tests/unit/lab/runtime/test_live_context.py::test_live_context_window_is_bounded_and_keeps_the_earliest_first_seen` | The live context window is bounded and keeps the earliest first-seen |
| MVP-01-AC2 | `tests/unit/lab/paper/test_live_feed.py::test_an_in_progress_bar_is_never_published` | An in-progress bar is never published |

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
| MVP-01-AC0 | Live context equals the replay context of the same closed bars |
| MVP-01-AC1 | The live context window is bounded and keeps the earliest first-seen |
| MVP-01-AC2 | An in-progress bar is never published |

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

Existing handoff: `docs/sprints/handoffs/MVP-01-HANDOFF.md`. The reviewer records the verdict, commit SHA and test commands in `docs/sprints/handoffs/MVP-01-HANDOFF.md` before any status change.

## Ready-to-Run Implementation Prompt

Review MVP-01 (Research to forward shadow on real data): read the Required Reading, run the Required Tests, verify each Acceptance Criterion against Planned Files, and report Critical / Important / Minor findings per AGENTS.md. Do not implement new scope.
