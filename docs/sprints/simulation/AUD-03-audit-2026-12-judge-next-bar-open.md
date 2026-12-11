# AUD-03 — Audit 2026-12 judge next-bar-open and selection statistics

## Metadata

Status: REVIEW

Priority: P0 | Type: corrective | Domain: simulation | Portfolio: CORE

Implementation Owner: agent sessions (see handoff/evidence) | Independent Reviewer: UNASSIGNED (pending independent merge review)

Recommended Branch: `feat/aud-03-audit-2026-12-judge-next-bar-open`

Requirements: FR-06 | Legacy tasks: none

External gates: No activation implied; data/policy validity and G0-G7 still apply.

Audit 2026-12-10 wave 1: implemented in the working tree, agent review plus one fix round and a delta re-review returned APPROVE. That is not the independent merge review AGENTS.md requires; no commit or deploy is implied.

## Goal

Workbench replays fill when the strategy spec says (next bar open), fees follow the schedule valid on the fill date, and research reports count trials with DSR/PBO.

## Why This Sprint Exists

GAP I3: the judge filled at the signal bar's close without spread while specs declare next_bar_open; DSR/PBO existed but research scripts did not use them.

Recorded after the fact (audit 2026-12-10, finding I3): the manifest did not describe this work.

## Depends On

- SIM-01 — Conservative execution simulator
- EVAL-02 — Hard gates and selection diagnostics
- MVP-02 — Sized shared kernel and Production backup

## Unlocks

No mandatory dependent sprint.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/research/selection-stats-2026-12.md`
- `docs/implementation/GAP-REGISTER.md`

## Current Context

Audit wave 1 (Quant), working tree.

## In Scope

- `evaluation/replay_venue.py`
- `evaluation/research_stats.py`
- `evaluation/experiment_service.py`
- `backtest/costs.py`
- `scripts/research_regime_switch_oos.py`

## Out of Scope

- re-running or re-ranking old experiments
- a spread model (no evidence)

## User / Actor Behavior

The owner/operator uses the capability through the entry points and pages named in Planned Files; no agent action beyond what the contract states.

## Functional Requirements

ReplayVenue fills at the next bar's open; no next bar or a hole means no fill (never the decision close); known slippage applied adversely, otherwise NOT_MODELLED is stated; research scripts report trials counted and DSR/PBO or NOT_ESTIMABLE; OOS script gives a verdict only on complete pre-registered data.

## Domain Rules / Invariants

- Decimal money, UTC timestamps, closed bars only; unknown is never zero.
- Fail closed with a named reason; no silent default.
- Research never acquires Production credentials or write capability.

## Architecture / Design Contract

Keeps the existing layering (`data -> features -> strategy/model -> portfolio -> risk -> OMS -> venue`); architecture tests in `tests/architecture` must pass.

## Planned Files / Artifacts

- `src/indodax_lab/evaluation/replay_venue.py`
- `src/indodax_lab/evaluation/research_stats.py`
- `src/indodax_lab/evaluation/experiment_service.py`
- `src/indodax_lab/backtest/costs.py`
- `scripts/research_regime_switch_oos.py`
- `tests/unit/lab/evaluation/test_replay_venue.py`
- `tests/unit/lab/evaluation/test_research_stats.py`
- `tests/research/test_regime_switch_oos.py`

## Interfaces & Contracts

ReplayVenue fills at the next bar's open; no next bar or a hole means no fill (never the decision close); known slippage applied adversely, otherwise NOT_MODELLED is stated; research scripts report trials counted and DSR/PBO or NOT_ESTIMABLE; OOS script gives a verdict only on complete pre-registered data.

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
| AUD-03-AC0 | `tests/unit/lab/evaluation/test_replay_venue.py::test_fills_at_next_bar_open_not_signal_close` | Fills at the next bar open, not the signal close |
| AUD-03-AC1 | `tests/unit/lab/evaluation/test_replay_venue.py::test_a_hole_after_the_signal_bar_means_no_fill` | A hole after the signal bar means no fill |
| AUD-03-AC2 | `tests/unit/lab/evaluation/test_research_stats.py::test_too_few_returns_or_trials_is_not_estimable_never_zero` | Too few returns or trials is NOT_ESTIMABLE, never zero |
| AUD-03-AC3 | `tests/unit/lab/evaluation/test_research_stats.py::test_turnover_hurdle_rejects_high_frequency` | The turnover hurdle rejects high-frequency candidates |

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
| AUD-03-AC0 | Fills at the next bar open, not the signal close |
| AUD-03-AC1 | A hole after the signal bar means no fill |
| AUD-03-AC2 | Too few returns or trials is NOT_ESTIMABLE, never zero |
| AUD-03-AC3 | The turnover hurdle rejects high-frequency candidates |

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

The reviewer records the verdict, commit SHA and test commands in `docs/sprints/handoffs/AUD-03-HANDOFF.md` before any status change.

## Ready-to-Run Implementation Prompt

Review AUD-03 (Audit 2026-12 judge next-bar-open and selection statistics): read the Required Reading, run the Required Tests, verify each Acceptance Criterion against Planned Files, and report Critical / Important / Minor findings per AGENTS.md. Do not implement new scope.
