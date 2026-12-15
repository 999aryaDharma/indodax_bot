# PM-10 — Live trading with manual approval

## Metadata

Status: REVIEW

Priority: P0 | Type: integration | Domain: production-main | Portfolio: CORE

Implementation Owner: agent sessions (see handoff/evidence) | Independent Reviewer: UNASSIGNED (pending independent merge review)

Recommended Branch: `feat/pm-10-live-trading-with-manual-approval`

Requirements: FR-23 | Legacy tasks: none

External gates: Real money. MANUAL_APPROVAL only; G0-G7 and the owner decide any change of mode.

Implemented; not independently merge-reviewed. REVIEW means: the code and tests exist in the repository (paths below), nothing here is DONE until an independent reviewer passes it and the owner authorizes the merge.

## Goal

A Production process that turns closed bars into owner-approved real orders and books their fills, with exits armed from real fills.

## Why This Sprint Exists

CR-20261022 authorized manual-approval live trading. The manifest stopped at PM-09 and did not record that the agent runtime now exists and is deployed.

Recorded after the fact (audit 2026-12-10, finding I3): the manifest did not describe this work.

## Depends On

- PM-09 — Candidate exits and draining strategy replacement
- API-04 — Guarded Production portfolio and lifecycle commands
- RW9-01 — Promotion request and production export bridge

## Unlocks

AUD-01, AUD-04, PM-11

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/decisions/CR-20261022-manual-approval-live-trading.md`
- `docs/implementation/PRODUCTION-RISK-POLICY-V1.md`
- `docs/production/main/SOP-AND-GATES.md`
- `docs/runbooks/LIVE-TRADING-RUNBOOK.md`

## Current Context

Built 2026-10-22 (handoff PM-10, REVIEW, no independent reviewer). Deployed on ASUS with `deploy/phase1/docker-compose.trading.yml` in MANUAL_APPROVAL; at the 2026-12-10 audit it was in RECOVERY from 2026-12-07 and had not been resumed. The owner-UNKNOWN resolution CLI was added by the 2026-12-10 audit (see AUD-01).

## In Scope

- release bundle verification (`release_agents.py`)
- bot-scoped baseline of a shared account (`baseline.py`)
- live trader loop, approvals, exits, TTL cancel, UNKNOWN handling (`live.py`)
- process composition, single-writer lock, RECOVERY at start (`trader.py`)
- owner CLI for an UNKNOWN order (`cli/resolve_unknown.py`)
- trading compose and nginx (`deploy/phase1`)

## Out of Scope

- AUTONOMOUS_LIMITED (G7)
- withdrawal of any kind
- changing Risk Policy v1 numbers
- proving an edge: G3 is a separate gate

## User / Actor Behavior

The owner/operator uses the capability through the entry points and pages named in Planned Files; no agent action beyond what the contract states.

## Functional Requirements

trader run: closed 1h bar -> released CandidateRuntime -> Risk Policy v1.2 sizing -> plan-bearing proposal -> owner approval (Telegram or console) -> liquidity/drift gates -> TradingPipeline.execute_approved_proposal -> Indodax venue -> fills to ledger/OMS -> reconciliation; exits run without approval; every start enters RECOVERY with entries paused; one writer (OS lock).

## Domain Rules / Invariants

- Decimal money, UTC timestamps, closed bars only; unknown is never zero.
- Fail closed with a named reason; no silent default.
- Research never acquires Production credentials or write capability.

## Architecture / Design Contract

Keeps the existing layering (`data -> features -> strategy/model -> portfolio -> risk -> OMS -> venue`); architecture tests in `tests/architecture` must pass.

## Planned Files / Artifacts

- `src/indodax_lab/runtimes/production/live.py`
- `src/indodax_lab/runtimes/production/trader.py`
- `src/indodax_lab/runtimes/production/release_agents.py`
- `src/indodax_lab/runtimes/production/baseline.py`
- `src/indodax_lab/cli/export_release.py`
- `src/indodax_lab/cli/resolve_unknown.py`
- `deploy/phase1/docker-compose.trading.yml`
- `deploy/phase1/nginx-trading.conf`
- `tests/integration/lab/test_production_live_trader.py`
- `tests/integration/lab/test_production_release_agents.py`

## Interfaces & Contracts

trader run: closed 1h bar -> released CandidateRuntime -> Risk Policy v1.2 sizing -> plan-bearing proposal -> owner approval (Telegram or console) -> liquidity/drift gates -> TradingPipeline.execute_approved_proposal -> Indodax venue -> fills to ledger/OMS -> reconciliation; exits run without approval; every start enters RECOVERY with entries paused; one writer (OS lock).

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
| PM-10-AC0 | `tests/integration/lab/test_production_live_trader.py::test_no_entry_is_proposed_before_the_owner_resumes` | No entry is proposed while the trader is in RECOVERY or entries are paused |
| PM-10-AC1 | `tests/integration/lab/test_production_live_trader.py::test_entry_waits_for_approval_then_fills_and_the_stop_exits_without_approval` | An entry waits for owner approval; its stop exit runs without approval |
| PM-10-AC2 | `tests/integration/lab/test_production_live_trader.py::test_replayed_history_never_proposes` | Replayed warmup bars never produce a proposal |
| PM-10-AC3 | `tests/integration/lab/test_production_live_trader.py::test_a_second_agent_on_an_occupied_pair_is_skipped` | A second agent on an occupied pair is skipped (one position per pair) |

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
| PM-10-AC0 | No entry is proposed while the trader is in RECOVERY or entries are paused |
| PM-10-AC1 | An entry waits for owner approval; its stop exit runs without approval |
| PM-10-AC2 | Replayed warmup bars never produce a proposal |
| PM-10-AC3 | A second agent on an occupied pair is skipped (one position per pair) |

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

Existing handoff: `docs/sprints/handoffs/PM-10-HANDOFF.md`. The reviewer records the verdict, commit SHA and test commands in `docs/sprints/handoffs/PM-10-HANDOFF.md` before any status change.

## Ready-to-Run Implementation Prompt

Review PM-10 (Live trading with manual approval): read the Required Reading, run the Required Tests, verify each Acceptance Criterion against Planned Files, and report Critical / Important / Minor findings per AGENTS.md. Do not implement new scope.
