# APP-11 — Canonical experiment execution and causal regime runtime

## Metadata

Status: READY
Owner: /root/app11_canonical_experiment | Reviewer: /root/app11_independent_review | Branch: feat/app-11-canonical-experiment
Domain: local-application | Tier: CORE | Priority: P0 | Type: integration

## Goal

Execute canonical backtest experiments from verified dataset candles and dependency bytes through `ExperimentService` and `CandidateRuntime`, with causal C07 regime contract and missing-regime abstention.

## Why This Sprint Exists

Prior experiment execution relied on stub event sources, empty trials, or hardcoded C02 assumptions in `CandidateRuntime` (`build_c02_feature_rows` and fixed C02 columns). C07 Bollinger RSI reversion lacked general runtime feature generation, and missing regimes were not explicitly handled with causal lineage and fail-closed abstention. Furthermore, runtime plan verification only computed the plan digest without verifying underlying dependency bytes against registered artifacts.

## Depends On

- APP-07 — Durable experiment dispatch seams
- APP-08 — Verified durable dataset partitions
- APP-09 — Causal dataset reader

## Unlocks

No mandatory dependent sprint.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/production/research-workbench/README.md`
- `docs/production/research-workbench/DOMAIN-AND-LIFECYCLE.md`
- `docs/implementation/CONTRACTS.md`
- `docs/decisions/ADR-002-temporal-and-accounting-semantics.md`
- `docs/decisions/ADR-005-shared-runtime-kernel.md`
- `docs/decisions/ADR-006-immutable-workbench-identity.md`
- `docs/decisions/CR-20260930-local-application-completion.md`
- `docs/sprints/handoffs/APP-07-HANDOFF.md`
- `docs/sprints/handoffs/APP-09-HANDOFF.md`
- `docs/specs/20-testing-strategy.md`

## Current Context

Verified dataset candles are provided by `read_dataset_candles` from APP-09 with immutable partition verification from APP-08. `ExperimentService` from APP-07 provides durable queue and execution seams. `CandidateRuntime` evaluates events into intents. This sprint binds them together into end-to-end canonical experiment execution without creating a second engine.

## In Scope

1. Verified dataset candles -> chronological `CanonicalMarketEvent`s preserving exact `available_at` (never substituted with bar close).
2. Dependency byte verification: `verify_runtime_plan` / plan resolver verifies actual registered artifact bytes and sha256 hashes, not merely computing declared digests.
3. Multi-strategy feature support in `CandidateRuntime`: dynamically resolve features for C02 and C07 (`bb_width`, `bb_z`, `rsi_14`, `adx_14`, `di_spread_14`, `regime`, `atr_14`).
4. Causal regime contract (`CausalRegimeObservation`): versioned schema with `pair`, `regime`, `source`, `policy_or_model_id`, `as_of`, `available_at`, `freshness`, `lineage`, and `is_valid`.
5. Missing regime abstention: when regime is missing, invalid, or unavailable for an observation, C07 must abstain (emit zero intents / FLAT), never default to sideways.
6. Real strategy execution in `ExperimentService`: resolve events from dataset candles, evaluate through `CandidateRuntime` / `RuntimeKernel`, produce real orders/fills, and record child results. Empty trials reject as valid execution.
7. Unknown fees remain strictly unknown (no fabricated net profit metrics).

## Out of Scope

HTTP router rewrite, UI Workbench execution buttons, live keys/accounts/orders/deploy, offline neural model training, external provider market data ingestion.

## User / Actor Behavior

A research operator submits an experiment with a verified dataset and pipeline. The system verifies dependency bytes, resolves chronological causal market events, runs the strategy through the canonical runtime, and produces verifiable child results and evidence without synthetic shortcuts.

## Functional Requirements

- FR-19. APP-11-AC0: Verified dataset candles transform into chronological causal market events preserving true available_at and rejecting unverified/corrupted partitions.
- FR-19. APP-11-AC1: Runtime plan resolution cryptographically verifies all dependency artifact bytes; mismatched or missing bytes fail closed.
- FR-19. APP-11-AC2: CandidateRuntime supports C07 features and enforces the causal regime contract: missing, stale, or invalid regime forces abstention.
- FR-19. APP-11-AC3: ExperimentService executes canonical runs end-to-end, producing deterministic non-empty child results, order traces, and fills.

## Domain Rules / Invariants

- Chronological causality: `event.available_at <= event.event_time`, `observation.close_time <= event.event_time`.
- `available_at` is preserved from `CandleRecord.available_at` and is never overwritten with bar close.
- No second execution engine: reuse `ExperimentService`, `RuntimeKernel`, `CandidateRuntime`.
- Missing regime -> abstain. Never default to sideways.
- Unknown fee -> preserve `FEES_UNKNOWN`, never fabricate net return.

## Architecture / Design Contract

Thin composition layers that feed decoded verified dataset candles into `RuntimeKernel` via `CandidateRuntime`. Runtime plan verification audits the actual bytes of all dependency artifacts against their declared digests. The causal regime contract models regime observations with verifiable provenance and enforces strict abstention upon missing or unverified regime states.

## Planned Files / Artifacts

- `src/indodax_lab/runtime/regime.py`
- `src/indodax_lab/runtime/candidate.py`
- `src/indodax_lab/evaluation/experiment_service.py`
- `src/indodax_lab/backtest/feature_replay.py`
- `tests/integration/lab/test_canonical_experiment_execution.py`
- `tests/unit/lab/runtime/test_c07_runtime_regime.py`
- `docs/sprints/handoffs/APP-11-HANDOFF.md`

## Interfaces & Contracts

- `CausalRegimeObservation` (pydantic frozen model)
- `build_c07_feature_rows`
- `read_dataset_events(registry, dataset_ref, pair)`
- `verify_runtime_plan_bytes(plan, registry_lookup)`

## Data / Persistence Impact

Temporary SQLite and file artifacts only. No live schema migration.

## API / External Contract Impact

Internal domain runtime and service contracts only.

## UI / UX Behavior

No direct UI changes in this unit.

## Implementation Steps

1. TDD Phase 1 (RED): write unit tests for `CausalRegimeObservation` and C07 missing-regime abstention.
2. Implement `src/indodax_lab/runtime/regime.py` and C07 feature frame builder in `feature_replay.py`.
3. TDD Phase 2 (RED): write `CandidateRuntime` feature resolution tests for C07 and missing-regime abstention.
4. Update `src/indodax_lab/runtime/candidate.py` to support plan-driven feature frames and verify feature schemas.
5. TDD Phase 3 (RED): write integration tests for dataset candle-to-event resolution, dependency byte verification, and end-to-end `ExperimentService` execution.
6. Connect dataset event resolution and dependency byte validation in `ExperimentService`.
7. Phase 4: Run focused & affected tests, ruff, diff check.
8. Commit owned paths and submit for independent review.

## Required Tests

- Parameterized regime availability tests: VALID sideways -> LONG intent; VALID downtrend -> reject; MISSING regime -> abstain; STALE regime -> abstain; FUTURE regime -> abstain.
- Feature schema identity verification for C02 and C07.
- Dependency byte verification: exact bytes match -> PASS; modified byte -> FAIL; missing byte -> FAIL.
- Candle-to-event chronology and exact `available_at` preservation.
- Non-empty trial execution producing orders, fills, and child evidence.

## Failure / Edge Cases

- Zero candles in dataset partition.
- Non-chronological or overlapping candle timestamps.
- Hash mismatch in referenced component artifact.
- Regime observation closing after event time.

## Security / Privacy / Safety

Local sandbox only. No external network, live keys, or credentials.

## Concurrency / Idempotency

Same candidate, plan, seed, and dataset produce bitwise-identical intents and execution receipts.

## Performance Constraints

Feature frame computation and evaluation bounded in memory without redundant parquet reloads.

## Observability

Diagnostic codes: `REGIME_UNAVAILABLE`, `RUNTIME_FEATURE_SCHEMA_MISMATCH`, `DEPENDENCY_BYTE_HASH_MISMATCH`.

## Migration / Backward Compatibility

Existing C02 plans and existing tests continue to pass unchanged.

## Rollback / Recovery

Revert to prior commit.

## Acceptance Criteria

APP-11-AC0 through AC3 verified with focused and affected test suites passing.

## Definition of Done

Committed scoped source, tests, handoff, independent PASS, and coordinator integration.

## Reviewer Checklist

Verify no second engine created; verify C07 abstention on missing regime; verify dependency byte hash checking; verify exact `available_at` preservation.

## Commit Guidance

Isolated worktree `feat/app-11-canonical-experiment`, owned paths only.

## Handoff Requirements

Committed SHA, test logs, coverage, and independent review verdict.

## Ready-to-Run Implementation Prompt

Implement canonical experiment execution and causal regime runtime in isolated worktree.
