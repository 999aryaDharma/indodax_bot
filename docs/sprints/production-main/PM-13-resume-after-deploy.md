# PM-13 — Resume after a planned deploy

## Metadata

Status: REVIEW

Priority: P0 | Type: integration | Domain: production-main | Portfolio: CORE

Implementation Owner: agent session 2026-12-19 | Independent Reviewer: UNASSIGNED

Recommended Branch: `dev`

Requirements: FR-23 | Legacy tasks: none

External gates: Real money. Independent review and the owner's deploy authorization come first.

Deployed 2026-12-19 on the owner's order, not reviewed.

## Goal

A planned deploy no longer needs the owner's Resume; every other restart still does.

## Why This Sprint Exists

Every start enters RECOVERY with entries paused, also when the owner planned it. Decision, conditions and accepted risks: `docs/decisions/CR-20261219-auto-resume.md`.

## Depends On

- PM-10 — Live trading with manual approval
- PM-12 — One-night entry permission

## Unlocks

None.

## Required Reading

- `AGENTS.md`
- `docs/decisions/CR-20261219-auto-resume.md`
- `docs/production/main/SOP-AND-GATES.md`

## Current Context

2026-12-19: the owner asked why every deploy needs a Resume and approved an automatic one after planned deploys.

## In Scope

The clean-stop note, the checks after a start, one automatic Resume through the existing gates, its audit record and the owner's messages.

## Out of Scope

Resume after a crash or reboot, a Resume button in Telegram, changes to the deploy script, any change to the gates or the risk policy limits.

## User / Actor Behavior

After a deploy the owner gets one message: resumed, or waiting for Resume and why. Pause Entry before a deploy keeps entries held after it.

## Functional Requirements

FR-23: an entry reaches the venue only after an approval bound to the proposal. This sprint does not change that.

## Domain Rules / Invariants

Every start still enters RECOVERY. A note allows at most one Resume. An unknown or missing fact means waiting for the owner.

## Architecture / Design Contract

`runtimes/production/deploy_resume.py` owns the note and the decision; `trader.run` writes the note after its writer threads stopped and calls `after_sync` after every sync. `LiveTrader.resume` stays the only way out of RECOVERY.

## Planned Files / Artifacts

- `src/indodax_lab/runtimes/production/deploy_resume.py`
- `src/indodax_lab/runtimes/production/trader.py`
- `src/indodax_lab/runtimes/production/live.py`
- `tests/integration/lab/test_production_deploy_resume.py`

## Interfaces & Contracts

`write_clean_stop(trader, sha)`, `take_clean_stop(root)`, `DeployResume.after_sync()`, `LiveTrader.resume(actor, reason)`.

## Data / Persistence Impact

New file `clean_stop.json` in the Production state root, written atomically and removed when read. No migration.

## API / External Contract Impact

None. The command store gets a normal `resume` receipt with actor `system:deploy`.

## UI / UX Behavior

None beyond the messages.

## Implementation Steps

Tests first, then the module, the wiring in the trader process and the documents.

## Required Tests

| Criterion | Test | Behavior |
|---|---|---|
| PM-13-AC0 | `tests/integration/lab/test_production_deploy_resume.py` | After a clean stop of an active trader, a start on a new version resumes once, after 5 healthy reconciliations in a row and through the normal Resume gates |
| PM-13-AC1 | `tests/integration/lab/test_production_deploy_resume.py` | Crash, reboot, plain restart, unnamed version, changed release, long stop, pause, kill switch or an owner command in between leaves the trader waiting for the owner |
| PM-13-AC2 | `tests/integration/lab/test_production_deploy_resume.py` | The resume is audited before it takes effect, is reported to the owner, and never revives the night permission |

## Failure / Edge Cases

Damaged note, crash loop, stop while a venue write may still run, failed sync with an old report, one bad reconciliation, reconciliation that never heals, audit store down, owner command during the wait.

## Security / Privacy / Safety

Nobody can trigger it from outside: it only reads a local file of the trader and its build version.

## Concurrency / Idempotency

The gates and the mode change run under the trader lock; unpausing is fenced by the command revision.

## Performance Constraints

None beyond one small file per stop.

## Observability

Mode journal and audit trail name `system:deploy` and `DEPLOY_RESUME`; the owner gets a message either way.

## Migration / Backward Compatibility

The first deploy that carries it finds no note and waits for the owner.

## Rollback / Recovery

Redeploy the previous image; the owner resumes by hand again.

## Acceptance Criteria

| Criterion | Behavior |
|---|---|
| PM-13-AC0 | After a clean stop of an active trader, a start on a new version resumes once, after 5 healthy reconciliations in a row and through the normal Resume gates |
| PM-13-AC1 | Crash, reboot, plain restart, unnamed version, changed release, long stop, pause, kill switch or an owner command in between leaves the trader waiting for the owner |
| PM-13-AC2 | The resume is audited before it takes effect, is reported to the owner, and never revives the night permission |

## Definition of Done

Independent review passed, and the first automatic Resume on ASUS was checked by the owner.

## Reviewer Checklist

- Can a crash, an OOM kill or a reboot ever leave a usable note?
- Can it lift a pause or a kill switch the owner set, before or after the restart?
- Does it skip any gate the Resume button must pass?
- Can it resume twice from one note?

## Commit Guidance

Explicit paths only; never `dashboard.pen`.

## Handoff Requirements

Sections 2 and 5 of `docs/decisions/CR-20261219-auto-resume.md` list the conditions, the code and the tests.

## Ready-to-Run Implementation Prompt

Implemented; review against the checklist above.
