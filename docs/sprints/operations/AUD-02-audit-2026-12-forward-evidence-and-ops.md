# AUD-02 — Audit 2026-12 forward evidence and ops

## Metadata

Status: REVIEW

Priority: P0 | Type: corrective | Domain: operations | Portfolio: CORE

Implementation Owner: agent sessions (see handoff/evidence) | Independent Reviewer: UNASSIGNED (pending independent merge review)

Recommended Branch: `feat/aud-02-audit-2026-12-forward-evidence-and-ops`

Requirements: FR-15 | Legacy tasks: none

External gates: No activation implied; data/policy validity and G0-G7 still apply.

Audit 2026-12-10 wave 1: implemented in the working tree, agent review plus one fix round and a delta re-review returned APPROVE. That is not the independent merge review AGENTS.md requires; no commit or deploy is implied.

## Goal

Forward shadow evidence is priced, dated and attributed honestly, and the homelab ops jobs that protect it actually run.

## Why This Sprint Exists

Audit 2026-12-10: catch-up bars filled at today's prices, evidence carried no code identity, the research backup never ran from its timer, the fleet had no health view.

Recorded after the fact (audit 2026-12-10, finding I3): the manifest did not describe this work.

## Depends On

- MVP-02 — Sized shared kernel and Production backup
- OPS-01 — Host profiles and service lifecycle

## Unlocks

No mandatory dependent sprint.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/runbooks/L2-SHADOW-RUNBOOK.md`
- `docs/runbooks/backup-and-incidents.md`
- `docs/implementation/GAP-REGISTER.md`

## Current Context

Audit wave 1 (Ops/Evidence), working tree. Restore CLI and System page labels are wave 2 (`cli/restore_state.py`, `web/system_readers.py`).

## In Scope

- `execution/simulator_venue.py`
- `paper/agent_evidence.py`, `paper/agents.py`
- `deploy/phase1` (compose-up.sh, REVISION, backup timer)
- `web/system_readers.py` shadow health

## Out of Scope

- off-host backup automation on the host
- retention OPS-03

## User / Actor Behavior

The owner/operator uses the capability through the entry points and pages named in Planned Files; no agent action beyond what the contract states.

## Functional Requirements

A replayed (catch-up) bar fills at its limit, never at the live book; the venue is told the bar close time, not the fetch time; each code version is recorded from the first bar it processed (GIT_SHA via compose-up.sh/REVISION); feed gaps are kept on the agent; research backup timer daily with a free-space floor; shadow fleet health on the System page; stale bare-metal units removed.

## Domain Rules / Invariants

- Decimal money, UTC timestamps, closed bars only; unknown is never zero.
- Fail closed with a named reason; no silent default.
- Research never acquires Production credentials or write capability.

## Architecture / Design Contract

Keeps the existing layering (`data -> features -> strategy/model -> portfolio -> risk -> OMS -> venue`); architecture tests in `tests/architecture` must pass.

## Planned Files / Artifacts

- `src/indodax_lab/execution/simulator_venue.py`
- `src/indodax_lab/paper/agent_evidence.py`
- `src/indodax_lab/paper/agents.py`
- `src/indodax_lab/web/system_readers.py`
- `deploy/phase1/compose-up.sh`
- `deploy/phase1/indodax-research-backup.timer`
- `tests/unit/lab/execution/test_simulator_venue_live_pricing.py`
- `tests/unit/lab/paper/test_agent_forward_ops.py`
- `tests/unit/lab/web/test_shadow_health_reader.py`

## Interfaces & Contracts

A replayed (catch-up) bar fills at its limit, never at the live book; the venue is told the bar close time, not the fetch time; each code version is recorded from the first bar it processed (GIT_SHA via compose-up.sh/REVISION); feed gaps are kept on the agent; research backup timer daily with a free-space floor; shadow fleet health on the System page; stale bare-metal units removed.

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
| AUD-02-AC0 | `tests/unit/lab/execution/test_simulator_venue_live_pricing.py::test_an_old_replayed_bar_fills_at_its_limit_even_when_fetched_just_now` | An old replayed bar fills at its limit even when fetched just now |
| AUD-02-AC1 | `tests/unit/lab/paper/test_agent_forward_ops.py::test_the_venue_is_told_the_bar_close_time_not_the_fetch_time` | The venue is told the bar close time, not the fetch time |
| AUD-02-AC2 | `tests/unit/lab/paper/test_agent_forward_ops.py::test_each_code_version_is_recorded_from_the_first_bar_it_processed` | Each code version is recorded from the first bar it processed |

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
| AUD-02-AC0 | An old replayed bar fills at its limit even when fetched just now |
| AUD-02-AC1 | The venue is told the bar close time, not the fetch time |
| AUD-02-AC2 | Each code version is recorded from the first bar it processed |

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

The reviewer records the verdict, commit SHA and test commands in `docs/sprints/handoffs/AUD-02-HANDOFF.md` before any status change.

## Ready-to-Run Implementation Prompt

Review AUD-02 (Audit 2026-12 forward evidence and ops): read the Required Reading, run the Required Tests, verify each Acceptance Criterion against Planned Files, and report Critical / Important / Minor findings per AGENTS.md. Do not implement new scope.
