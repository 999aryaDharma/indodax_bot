# APP-12 — Durable experiment API and UI

## Metadata

Status: READY
Owner: /root/app12_durable_experiment | Reviewer: /root/app12_independent_review | Branch: feat/app-12-durable-experiment
Domain: local-application | Tier: CORE | Priority: P0 | Type: integration

## Goal

Expose durable `ExperimentService` lifecycle, validation, execution, results, order traces, and downloads to HTTP API and frontend UI without memory-only stubs.

## Why This Sprint Exists

In APP-07 and APP-11, we built and verified the durable `ExperimentService`, SQLite queue, canonical market event integration, and C07 causal backtest execution. However, the HTTP Research API (`src/indodax_lab/web/research_api.py`) still used an in-memory dictionary `ExperimentRepository` where `run_experiment` simply mutated a dictionary status to `"RUNNING"` without executing any backtest. Furthermore, the frontend had no typed client or UI controls for experiment execution, result inspection, order traces, or downloads.

## Depends On

- APP-07 — Durable experiment dispatch seams
- APP-11 — Canonical experiment execution and causal regime runtime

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
- `docs/sprints/handoffs/APP-11-HANDOFF.md`
- `docs/specs/20-testing-strategy.md`

## Current Context

`ExperimentService` provides durable SQLite persistence, job queue, and validation. In APP-11, canonical backtest execution was verified end-to-end with real dataset events and dependency byte audits. The HTTP layer and UI remain to be connected to this durable authority, replacing fake in-memory dict stubs.

## In Scope

1. Replace in-memory `ExperimentRepository` with `DurableExperimentAdapter` backed by `ExperimentService`.
2. Lifecycle endpoints: create, get, validate, run, clone, cancel, results, download, compare.
3. Wire persistent SQLite stores in `scripts/dev_research_server.py`.
4. Extend frontend API client and UI controls for running backtests and viewing results.
5. Integration tests and frontend tests covering complete lifecycle.

## Out of Scope

Live Indodax trading, private keys, offline neural training, tournament ranking qualification.

## User / Actor Behavior

A research operator interacts with the Research Workbench API or UI to configure, validate, and execute backtests. The backend saves experiments durably to SQLite, processes execution through `ExperimentService`, and exposes real order traces, metrics, and downloadable result artifacts.

## Functional Requirements

- FR-19. APP-12-AC0: Experiment CRUD and lifecycle operations interact with durable ExperimentService and SQLite storage; unconfigured service returns 503.
- FR-19. APP-12-AC1: POST /research/experiments/{id}/run executes backtest via ExperimentService, producing SUCCESS status with real order traces.
- FR-20. APP-12-AC2: GET /research/experiments/{id}/results and download return verified result artifact and per-pair order traces.

## Domain Rules / Invariants

- No memory-only fake success: experiments must be persisted in durable `ExperimentStore`.
- No status relabeling: `run` must actually submit and execute the job via `ExperimentService`.
- 503 Fail-closed: unconfigured or unavailable experiment service returns HTTP 503 `RESEARCH_SOURCE_UNAVAILABLE`.
- CAS fencing: edits, clones, and cancellations must enforce optimistic concurrency fencing.
- Exact provenance: results must reference canonical runtime plan digest and immutable artifact paths.

## Architecture / Design Contract

`create_research_app` consumes `DurableExperimentAdapter` backed by `ExperimentService`. The HTTP router delegates all lifecycle mutations and queries to the durable service. The frontend client uses typed API contracts matching backend envelopes.

## Planned Files / Artifacts

- `src/indodax_lab/web/research_api.py`
- `src/indodax_lab/web/research_services.py`
- `scripts/dev_research_server.py`
- `frontend/src/api/research.ts`
- `frontend/src/features/research/ReadPages.tsx`
- `tests/integration/lab/api/test_durable_experiment_api.py`
- `docs/sprints/handoffs/APP-12-HANDOFF.md`

## Interfaces & Contracts

- `DurableExperimentAdapter`: binds `ExperimentService` and `ExperimentStore` to HTTP router.
- Endpoints: `POST /research/experiments`, `GET /research/experiments/{id}`, `POST /research/experiments/{id}/run`, `POST /research/experiments/{id}/cancel`, `GET /research/experiments/{id}/results`, `GET /research/experiments/{id}/download`.

## Data / Persistence Impact

Uses `experiments.sqlite` and `exp_queue.sqlite` in the configured state root. No schema conflicts with existing stores.

## API / External Contract Impact

Replaces stub dict responses with structured `ExperimentRecord` and `ResultArtifact` JSON payloads.

## UI / UX Behavior

Research UI exposes experiment execution status, order traces, and download buttons with clear feedback, light/dark theme compliance, and zero document overflow.

## Implementation Steps

1. TDD Phase 1 (RED): Write integration tests for durable experiment HTTP endpoints (`test_durable_experiment_api.py`).
2. Implement `DurableExperimentAdapter` in `src/indodax_lab/web/research_services.py`.
3. Update `src/indodax_lab/web/research_api.py` to route experiment requests through the durable adapter.
4. Update `scripts/dev_research_server.py` to instantiate durable experiment services.
5. Update frontend API client (`frontend/src/api/research.ts`).
6. Update frontend UI in `ReadPages.tsx` / `Workbench.tsx` to support experiment runs and results.
7. Run tests, linter, diff checks, and verify GREEN.
8. Submit for independent review.

## Required Tests

- Test create, get, validate, clone, and cancel with durable persistence.
- Test run backtest executing real events and producing real child order traces.
- Test download result artifact returns valid JSON matching disk artifact.
- Test unconfigured service returns 503.

## Failure / Edge Cases

- Non-existent experiment ID -> 404.
- Running unvalidated or invalid experiment -> 400.
- Cancel already finished experiment -> 409 or graceful no-op.
- Unconfigured experiment service -> 503.

## Security / Privacy / Safety

Local sandbox only. No private keys, live orders, or external network access.

## Concurrency / Idempotency

CAS version fencing prevents concurrent conflicting mutations. Re-running with same seed and data is deterministic.

## Performance Constraints

Experiment runs execute asynchronously or synchronously within bounded timeout; queries use indexed SQLite lookups.

## Observability

Status transitions recorded in experiment `history` with timestamps and reasons.

## Migration / Backward Compatibility

Replaces in-memory toy stub with durable service while preserving `/research/experiments` route shape.

## Rollback / Recovery

Revert to prior commit.

## Acceptance Criteria

- APP-12-AC0: Experiment CRUD and lifecycle operations interact with durable ExperimentService and SQLite storage; unconfigured service returns 503.
- APP-12-AC1: POST /research/experiments/{id}/run executes backtest via ExperimentService, producing SUCCESS status with real order traces.
- APP-12-AC2: GET /research/experiments/{id}/results and download return verified result artifact and per-pair order traces.

## Definition of Done

All ACs satisfied, focused and affected tests pass, independent comprehensive review PASS, handoff committed.

## Reviewer Checklist

Verify no memory-only stubs remain; verify real backtest execution; verify 503 on unconfigured service; verify CAS fencing.

## Commit Guidance

Isolated worktree `feat/app-12-durable-experiment`, owned paths only.

## Handoff Requirements

Committed SHA, test logs, coverage, and independent review verdict.

## Ready-to-Run Implementation Prompt

Implement durable experiment API and UI in isolated worktree.
