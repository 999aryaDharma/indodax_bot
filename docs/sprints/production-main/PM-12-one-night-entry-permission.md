# PM-12 — One-night entry permission

## Metadata

Status: REVIEW

Priority: P0 | Type: integration | Domain: production-main | Portfolio: CORE

Implementation Owner: agent session 2026-12-19 | Independent Reviewer: UNASSIGNED

Recommended Branch: `dev`

Requirements: FR-23 | Legacy tasks: none

External gates: Real money. Independent review, the owner's confirmation of the two limits and the owner's deploy authorization come first.

Deployed 2026-12-19 on the owner's order, not reviewed.

## Goal

The owner can let the live trader approve its own entries for one night, inside limits that never widen the central risk policy.

## Why This Sprint Exists

Six of eleven recorded proposals expired undecided, all between 01:00 and 10:00 WITA. Decision, limits and accepted risks: `docs/decisions/CR-20261219-night-permission.md`.

## Depends On

- PM-10 — Live trading with manual approval
- PM-11 — Indodax venue adapter on TAPIv2

## Unlocks

None.

## Required Reading

- `AGENTS.md`
- `docs/decisions/CR-20261219-night-permission.md`
- `docs/implementation/PRODUCTION-RISK-POLICY-V1.md`

## Current Context

2026-12-19: a SOL proposal expired at 01:00 WITA while the owner slept; the owner asked for a per-night switch with higher limits than first proposed.

## In Scope

A durable per-night record with limits, self-approval of entries in the live trader, the Telegram prompt and buttons, one guarded command, one read field and the panel on the Approvals page.

## Out of Scope

Several nights at once, limits or hours editable from the screen, a longer proposal TTL, the daily-plan mandate of ADR-018, any change to the risk policy.

## User / Actor Behavior

The owner answers one Telegram question in the evening or uses the Approvals page. No answer leaves everything as it was.

## Functional Requirements

FR-23: an entry reaches the venue only after an approval bound to the proposal. The approver may be the owner's permission for that night.

## Domain Rules / Invariants

The permission never widens a central limit. It replaces the owner's tap only. Its limits are counted before the approval is written. A fault ends it and only the owner can switch it on again.

## Architecture / Design Contract

`control/night_permission.py` owns the record and limits; `LiveTrader` is its only writer, under the trader lock. `_execute_approved` refuses an entry approved by a night that is no longer active.

## Planned Files / Artifacts

- `src/indodax_lab/control/night_permission.py`
- `src/indodax_lab/control/approval_telegram.py`
- `src/indodax_lab/runtimes/production/live.py`
- `src/indodax_lab/runtimes/production/trader.py`
- `src/indodax_lab/api/routers/production_commands.py`
- `frontend/src/features/production/NightPermission.tsx`
- `tests/unit/lab/control/test_night_permission.py`
- `tests/integration/lab/test_production_night_permission.py`

## Interfaces & Contracts

`LiveTrader.set_night(active, actor) -> reason | None` and `LiveTrader.night_view()`, used by Telegram (`ngt:<date>:on|off|skip`) and the API.

## Data / Persistence Impact

New file `night_permission.json` in the Production state root, written atomically. No migration.

## API / External Contract Impact

New `POST /api/v1/production/commands/night-permission`; `ApprovalsView.night_permission` (null when no live trader owns one). No venue change.

## UI / UX Behavior

A panel on the Approvals page shows on, off or stopped with its reason, the hours, the limits and what the night already used; the change is confirmed in a dialog.

## Implementation Steps

Tests first, then the record, the trader, Telegram, the API, the panel and the documents.

## Required Tests

| Criterion | Test | Behavior |
|---|---|---|
| PM-12-AC0 | `tests/integration/lab/test_production_night_permission.py` | Inside the window an entry is approved without a tap and still passes every execution check; outside it or without the permission it waits for the owner |
| PM-12-AC1 | `tests/unit/lab/control/test_night_permission.py` | At most 2 entries and IDR 8,000 risk per night, kept across off/on, reload and a damaged file |
| PM-12-AC2 | `tests/integration/lab/test_production_night_permission.py` | Restart, pause, kill switch, reconciliation mismatch and drawdown halt end it; healing never brings it back; switching off stops an unsent entry |

## Failure / Edge Cases

Crash between counting and approving, proposal decided by the owner first, unknown risk, damaged record, one failed venue read, stale or foreign Telegram buttons, switching off while an entry waits to be sent.

## Security / Privacy / Safety

Same operator identity checks as every command and Telegram button. Approvals are signed when a signing secret is set.

## Concurrency / Idempotency

All writes run under the trader lock. Switching on twice changes nothing; switching off is never refused for an old revision.

## Performance Constraints

None beyond one small JSON write per change.

## Observability

Telegram and email notes on every self-approved entry, on every stop with its reason, and a summary at 08:00.

## Migration / Backward Compatibility

Without an answer or a press the trader behaves as before.

## Rollback / Recovery

Redeploy the previous image; the extra file is ignored.

## Acceptance Criteria

| Criterion | Behavior |
|---|---|
| PM-12-AC0 | Inside the window an entry is approved without a tap and still passes every execution check; outside it or without the permission it waits for the owner |
| PM-12-AC1 | At most 2 entries and IDR 8,000 risk per night, kept across off/on, reload and a damaged file |
| PM-12-AC2 | Restart, pause, kill switch, reconciliation mismatch and drawdown halt end it; healing never brings it back; switching off stops an unsent entry |

## Definition of Done

Independent review passed, the owner confirmed the two limits, and the first night with real money was checked the next morning.

## Reviewer Checklist

- Can any path send more than two night entries or more than IDR 8,000 of counted risk?
- Can a fault, a restart or switching off leave a self-approved entry that still goes out?
- Does the permission skip any check an owner approval would meet?
- Can a Telegram update or a stale console page switch it on without the owner?

## Commit Guidance

Explicit paths only; never `dashboard.pen`.

## Handoff Requirements

Section 5 of `docs/decisions/CR-20261219-night-permission.md` lists the code, the rules and the tests.

## Ready-to-Run Implementation Prompt

Implemented; review against the checklist above.
