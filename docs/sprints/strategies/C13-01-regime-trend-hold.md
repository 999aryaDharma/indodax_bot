# C13-01 — Regime trend hold

## Metadata

Status: REVIEW

Priority: P1 | Type: feature | Domain: strategies | Portfolio: CORE

Implementation Owner: agent sessions (see handoff/evidence) | Independent Reviewer: UNASSIGNED (pending independent merge review)

Recommended Branch: `feat/c13-01-regime-trend-hold`

Requirements: FR-08 | Legacy tasks: none

External gates: No activation implied; data/policy validity and G0-G7 still apply.

Implemented; not independently merge-reviewed. REVIEW means: the code and tests exist in the repository (paths below), nothing here is DONE until an independent reviewer passes it and the owner authorizes the merge.

## Goal

C13 holds while the causal daily regime is bull and is in cash otherwise.

## Why This Sprint Exists

The only research result that survived the 2026-12 audit's robustness checks is a daily BTC regime switch; C13 is that rule as a catalog strategy.

Recorded after the fact (audit 2026-12-10, finding I3): the manifest did not describe this work.

## Depends On

- STRAT-01 — Declarative strategy protocol
- APP-11 — Canonical experiment execution and causal regime runtime

## Unlocks

No mandatory dependent sprint.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/research/swing-models-2026-12.md`
- `docs/research/regime-switch-oos-2026-12.md`

## Current Context

Committed (`117b77e`); runnable in the Research runtime; Tournament cohort named. Evidence: `docs/research/swing-models-2026-12.md` and the out-of-sample report.

## In Scope

- `strategies/c13.py`
- `configs/strategies/C13_v1.yaml`
- fixed-stop exit state

## Out of Scope

- Production release of C13
- tuning on the reported period

## User / Actor Behavior

The owner/operator uses the capability through the entry points and pages named in Planned Files; no agent action beyond what the contract states.

## Functional Requirements

regime in hold_regimes -> BUY with a fixed disaster stop below the close; another known regime -> SELL capped to what is held; missing, stale or unknown regime -> abstain (no entry, no forced exit). The stop never trails (FIXED_STOP_COMPONENTS).

## Domain Rules / Invariants

- Decimal money, UTC timestamps, closed bars only; unknown is never zero.
- Fail closed with a named reason; no silent default.
- Research never acquires Production credentials or write capability.

## Architecture / Design Contract

Keeps the existing layering (`data -> features -> strategy/model -> portfolio -> risk -> OMS -> venue`); architecture tests in `tests/architecture` must pass.

## Planned Files / Artifacts

- `src/indodax_lab/strategies/c13.py`
- `configs/strategies/C13_v1.yaml`
- `tests/unit/lab/strategies/test_c13.py`

## Interfaces & Contracts

regime in hold_regimes -> BUY with a fixed disaster stop below the close; another known regime -> SELL capped to what is held; missing, stale or unknown regime -> abstain (no entry, no forced exit). The stop never trails (FIXED_STOP_COMPONENTS).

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
| C13-01-AC0 | `tests/unit/lab/strategies/test_c13.py::test_bull_buys_with_a_fixed_disaster_stop` | A bull regime buys with a fixed disaster stop |
| C13-01-AC1 | `tests/unit/lab/strategies/test_c13.py::test_a_known_non_bull_regime_asks_to_sell_everything` | A known non-bull regime sells what is held |
| C13-01-AC2 | `tests/unit/lab/strategies/test_c13.py::test_unknown_missing_or_old_regime_does_nothing` | An unknown, missing or stale regime does nothing |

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
| C13-01-AC0 | A bull regime buys with a fixed disaster stop |
| C13-01-AC1 | A known non-bull regime sells what is held |
| C13-01-AC2 | An unknown, missing or stale regime does nothing |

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

The reviewer records the verdict, commit SHA and test commands in `docs/sprints/handoffs/C13-01-HANDOFF.md` before any status change.

## Ready-to-Run Implementation Prompt

Review C13-01 (Regime trend hold): read the Required Reading, run the Required Tests, verify each Acceptance Criterion against Planned Files, and report Critical / Important / Minor findings per AGENTS.md. Do not implement new scope.
