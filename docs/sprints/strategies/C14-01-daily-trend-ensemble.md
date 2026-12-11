# C14-01 — Daily trend ensemble

## Metadata

Status: REVIEW

Priority: P1 | Type: feature | Domain: strategies | Portfolio: CORE

Implementation Owner: agent sessions (see handoff/evidence) | Independent Reviewer: UNASSIGNED (pending independent merge review)

Recommended Branch: `feat/c14-01-daily-trend-ensemble`

Requirements: FR-08 | Legacy tasks: none

External gates: No activation implied; data/policy validity and G0-G7 still apply.

Audit 2026-12-10 wave 1: implemented in the working tree, agent review plus one fix round and a delta re-review returned APPROVE. That is not the independent merge review AGENTS.md requires; no commit or deploy is implied.

## Goal

C14: pre-registered Donchian trend ensemble (10/20/40/80 complete UTC days) with turnover control.

## Why This Sprint Exists

Audit 2026-12-10 research ranked a daily trend ensemble as the best-evidenced low-turnover family; intraday 1h strategies lose to the ~0.63% round-trip cost.

Recorded after the fact (audit 2026-12-10, finding I3): the manifest did not describe this work.

## Depends On

- STRAT-01 — Declarative strategy protocol

## Unlocks

No mandatory dependent sprint.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/research/c14-daily-trend-2026-12.md`

## Current Context

Added by audit wave 1 (Feature), working tree. Pre-registration and first evidence in `docs/research/c14-daily-trend-2026-12.md`. Making C14 runnable in the forward runtime with a replay/live parity test is wave-2 Quant work.

## In Scope

- `strategies/c14.py`
- `strategies/turnover.py`
- `configs/strategies/C14_v1.yaml`

## Out of Scope

- parameter tuning (pre-registered, nothing tuned)
- Production release

## User / Actor Behavior

The owner/operator uses the capability through the entry points and pages named in Planned Files; no agent action beyond what the contract states.

## Functional Requirements

Per lookback: up-trend starts on a close above the previous L-day high and ends below the channel midpoint; a missing day restarts the channels; strength unknown until the longest lookback is warm; buys only on the day-close bar with a fixed disaster stop; hysteresis with a minimum hold (`strategies/turnover.py`).

## Domain Rules / Invariants

- Decimal money, UTC timestamps, closed bars only; unknown is never zero.
- Fail closed with a named reason; no silent default.
- Research never acquires Production credentials or write capability.

## Architecture / Design Contract

Keeps the existing layering (`data -> features -> strategy/model -> portfolio -> risk -> OMS -> venue`); architecture tests in `tests/architecture` must pass.

## Planned Files / Artifacts

- `src/indodax_lab/strategies/c14.py`
- `src/indodax_lab/strategies/turnover.py`
- `configs/strategies/C14_v1.yaml`
- `tests/unit/lab/strategies/test_c14.py`
- `docs/research/c14-daily-trend-2026-12.md`

## Interfaces & Contracts

Per lookback: up-trend starts on a close above the previous L-day high and ends below the channel midpoint; a missing day restarts the channels; strength unknown until the longest lookback is warm; buys only on the day-close bar with a fixed disaster stop; hysteresis with a minimum hold (`strategies/turnover.py`).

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
| C14-01-AC0 | `tests/unit/lab/strategies/test_c14.py::test_donchian_state_enters_above_the_channel_and_leaves_below_its_midpoint` | Donchian state enters above the channel and leaves below its midpoint |
| C14-01-AC1 | `tests/unit/lab/strategies/test_c14.py::test_a_missing_day_restarts_the_channels_instead_of_bridging_the_hole` | A missing day restarts the channels instead of bridging the hole |
| C14-01-AC2 | `tests/unit/lab/strategies/test_c14.py::test_strength_is_unknown_until_the_longest_lookback_is_warm` | Strength is unknown until the longest lookback is warm |
| C14-01-AC3 | `tests/unit/lab/strategies/test_c14.py::test_hysteresis_holds_in_the_band_and_respects_the_minimum_hold` | Hysteresis holds in the band and respects the minimum hold |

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
| C14-01-AC0 | Donchian state enters above the channel and leaves below its midpoint |
| C14-01-AC1 | A missing day restarts the channels instead of bridging the hole |
| C14-01-AC2 | Strength is unknown until the longest lookback is warm |
| C14-01-AC3 | Hysteresis holds in the band and respects the minimum hold |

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

The reviewer records the verdict, commit SHA and test commands in `docs/sprints/handoffs/C14-01-HANDOFF.md` before any status change.

## Ready-to-Run Implementation Prompt

Review C14-01 (Daily trend ensemble): read the Required Reading, run the Required Tests, verify each Acceptance Criterion against Planned Files, and report Critical / Important / Minor findings per AGENTS.md. Do not implement new scope.
