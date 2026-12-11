# SCOUT-01 — Altcoin scout watchlist

## Metadata

Status: REVIEW

Priority: P2 | Type: feature | Domain: universe | Portfolio: CORE

Implementation Owner: agent sessions (see handoff/evidence) | Independent Reviewer: UNASSIGNED (pending independent merge review)

Recommended Branch: `feat/scout-01-altcoin-scout-watchlist`

Requirements: FR-03 | Legacy tasks: none

External gates: No activation implied; data/policy validity and G0-G7 still apply.

Implemented; not independently merge-reviewed. REVIEW means: the code and tests exist in the repository (paths below), nothing here is DONE until an independent reviewer passes it and the owner authorizes the merge.

## Goal

A daily, immutable scout report that screens Indodax small caps (policy scout_v2) and scores its past picks forward against BTC.

## Why This Sprint Exists

CR-SCOUT-01 asked for an altcoin watchlist; it shipped (scout, scout_v2) without a sprint.

Recorded after the fact (audit 2026-12-10, finding I3): the manifest did not describe this work.

## Depends On

- UNIV-01 — Point-in-time investable universe

## Unlocks

No mandatory dependent sprint.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/decisions/CR-SCOUT-01-altcoin-watchlist.md`

## Current Context

Committed (`e63b3f0`); runs as `deploy/phase1/docker-compose.scout.yml`; served on the Scout page. Research only: a watchlist, never an order. Audit M6 (days vs candles) is wave-2 Feature work.

## In Scope

- `universe/scout.py`
- `cli/scout.py`
- scout compose job

## Out of Scope

- trading on scout picks
- market-cap data from paid sources

## User / Actor Behavior

The owner/operator uses the capability through the entry points and pages named in Planned Files; no agent action beyond what the contract states.

## Functional Requirements

Public /api/pairs + daily candles -> pure scoring (no network, clock or filesystem) -> one immutable report per run; today's partial bar never counts; unknown is never zero; picks are scored forward and missing ones counted.

## Domain Rules / Invariants

- Decimal money, UTC timestamps, closed bars only; unknown is never zero.
- Fail closed with a named reason; no silent default.
- Research never acquires Production credentials or write capability.

## Architecture / Design Contract

Keeps the existing layering (`data -> features -> strategy/model -> portfolio -> risk -> OMS -> venue`); architecture tests in `tests/architecture` must pass.

## Planned Files / Artifacts

- `src/indodax_lab/universe/scout.py`
- `src/indodax_lab/cli/scout.py`
- `deploy/phase1/docker-compose.scout.yml`
- `tests/unit/lab/universe/test_scout.py`
- `tests/integration/lab/test_scout_route.py`

## Interfaces & Contracts

Public /api/pairs + daily candles -> pure scoring (no network, clock or filesystem) -> one immutable report per run; today's partial bar never counts; unknown is never zero; picks are scored forward and missing ones counted.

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
| SCOUT-01-AC0 | `tests/unit/lab/universe/test_scout.py::test_todays_partial_bar_never_counts` | Today's partial bar never counts |
| SCOUT-01-AC1 | `tests/unit/lab/universe/test_scout.py::test_reports_are_immutable_and_the_newest_is_served` | Reports are immutable and the newest is served |
| SCOUT-01-AC2 | `tests/unit/lab/universe/test_scout.py::test_picks_are_scored_forward_against_btc_and_missing_ones_are_counted` | Picks are scored forward against BTC and missing ones are counted |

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
| SCOUT-01-AC0 | Today's partial bar never counts |
| SCOUT-01-AC1 | Reports are immutable and the newest is served |
| SCOUT-01-AC2 | Picks are scored forward against BTC and missing ones are counted |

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

The reviewer records the verdict, commit SHA and test commands in `docs/sprints/handoffs/SCOUT-01-HANDOFF.md` before any status change.

## Ready-to-Run Implementation Prompt

Review SCOUT-01 (Altcoin scout watchlist): read the Required Reading, run the Required Tests, verify each Acceptance Criterion against Planned Files, and report Critical / Important / Minor findings per AGENTS.md. Do not implement new scope.
