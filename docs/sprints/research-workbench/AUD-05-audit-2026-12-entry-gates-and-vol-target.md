# AUD-05 — Audit 2026-12 research entry gates and vol-target sizing

## Metadata

Status: REVIEW

Priority: P2 | Type: feature | Domain: research-workbench | Portfolio: CORE

Implementation Owner: agent sessions (see handoff/evidence) | Independent Reviewer: UNASSIGNED (pending independent merge review)

Recommended Branch: `feat/aud-05-audit-2026-12-entry-gates-and-vol-target`

Requirements: FR-19 | Legacy tasks: none

External gates: No activation implied; data/policy validity and G0-G7 still apply.

Audit 2026-12-10 wave 1: implemented in the working tree, agent review plus one fix round and a delta re-review returned APPROVE. That is not the independent merge review AGENTS.md requires; no commit or deploy is implied.

## Goal

Research pipelines can veto costly or crowded entries and size by volatility target, without touching Production sizing.

## Why This Sprint Exists

Audit 2026-12-10 feature research (turnover control, IDR premium gate, vol targeting).

Recorded after the fact (audit 2026-12-10, finding I3): the manifest did not describe this work.

## Depends On

- RW2-03 — Typed declarative pipeline composer

## Unlocks

No mandatory dependent sprint.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/decisions/ADR-015-model-veto-gate-and-artifact-formats.md`

## Current Context

Audit wave 1 (Feature), working tree. Research only: Risk Policy v1 still sizes Production.

## In Scope

- `pipelines/entry_gates.py`
- `pipelines/vol_target.py`

## Out of Scope

- Production sizing or Risk Policy changes

## User / Actor Behavior

The owner/operator uses the capability through the entry points and pages named in Planned Files; no agent action beyond what the contract states.

## Functional Requirements

Rule gates only remove BUYs, SELLs always pass (ADR-015 rule applied to rule gates); missing/stale/cold input blocks with *_UNAVAILABLE; cost gate needs expected move >= multiple x round-trip cost; IDR premium gate; vol-target weight = min(cap, target / realized vol) with a rebalance band; unknown vol gives no entry.

## Domain Rules / Invariants

- Decimal money, UTC timestamps, closed bars only; unknown is never zero.
- Fail closed with a named reason; no silent default.
- Research never acquires Production credentials or write capability.

## Architecture / Design Contract

Keeps the existing layering (`data -> features -> strategy/model -> portfolio -> risk -> OMS -> venue`); architecture tests in `tests/architecture` must pass.

## Planned Files / Artifacts

- `src/indodax_lab/pipelines/entry_gates.py`
- `src/indodax_lab/pipelines/vol_target.py`
- `tests/unit/lab/pipelines/test_entry_gates.py`

## Interfaces & Contracts

Rule gates only remove BUYs, SELLs always pass (ADR-015 rule applied to rule gates); missing/stale/cold input blocks with *_UNAVAILABLE; cost gate needs expected move >= multiple x round-trip cost; IDR premium gate; vol-target weight = min(cap, target / realized vol) with a rebalance band; unknown vol gives no entry.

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
| AUD-05-AC0 | `tests/unit/lab/pipelines/test_entry_gates.py::test_veto_removes_buys_only_and_a_missing_verdict_blocks` | A gate removes entries only; a missing verdict blocks the entry |
| AUD-05-AC1 | `tests/unit/lab/pipelines/test_entry_gates.py::test_idr_premium_gate_blocks_above_p90_and_when_unknown` | The IDR premium gate blocks above p90 and when the premium is unknown |
| AUD-05-AC2 | `tests/unit/lab/pipelines/test_entry_gates.py::test_vol_target_weight_caps_at_one_and_is_unknown_in_warmup` | The vol-target weight caps at one and is unknown in warmup |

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
| AUD-05-AC0 | A gate removes entries only; a missing verdict blocks the entry |
| AUD-05-AC1 | The IDR premium gate blocks above p90 and when the premium is unknown |
| AUD-05-AC2 | The vol-target weight caps at one and is unknown in warmup |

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

The reviewer records the verdict, commit SHA and test commands in `docs/sprints/handoffs/AUD-05-HANDOFF.md` before any status change.

## Ready-to-Run Implementation Prompt

Review AUD-05 (Audit 2026-12 research entry gates and vol-target sizing): read the Required Reading, run the Required Tests, verify each Acceptance Criterion against Planned Files, and report Critical / Important / Minor findings per AGENTS.md. Do not implement new scope.
