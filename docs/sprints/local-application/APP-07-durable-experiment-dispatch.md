# APP-07 — Durable experiment dispatch seams

## Metadata

Status: DONE
Owner: /root/app07_experiment_dispatch | Reviewer: /root/app07_independent_review | Branch: feat/app-07-experiment-dispatch
Domain: local-application | Tier: CORE | Priority: P1 | Type: corrective

## Goal

Separate durable experiment submission from execution and bind event resolution to immutable experiment inputs for later canonical HTTP composition.

## Why This Sprint Exists

Concrete adapter preparation found run_backtest submits and claims its own job synchronously, whereas existing ResearchWorker expects a preclaimed lease. A wrapper would double-claim. Global pair-only event_source cannot select two experiments' different immutable datasets safely. Public edit/clone use model_copy updates that bypass ExperimentManifest validators.

## Depends On

- RW3-01 — Experiment lifecycle and backtest orchestration
- JOB-01 — Durable leased jobs
- RP-04 — Canonical feed and environment runtime adapters
- DATA-07 — Selectable public collection and coverage workflow

## Unlocks

No mandatory dependent sprint.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/production/research-workbench/DOMAIN-AND-LIFECYCLE.md`
- `docs/implementation/CONTRACTS.md`
- `docs/decisions/CR-20260930-local-application-completion.md`

## Current Context

Existing ExperimentService/store/queue/kernel already fence publication and preserve trials. RuntimePlan hash verification alone does not prove resolved dataset/component/policy bytes; this sprint does not claim canonical owner resolution.

## In Scope

Minimal extraction of existing run_backtest into queue-only and execute-queued public seams; immutable manifest-bound event resolver injection; strict edit/clone validation and cancellation-safe validation publication. Existing queue/persistence/kernel reused.

## Out of Scope

HTTP/UI/startup/pipeline registry, new schemas/store/engine/worker daemon, training/livekeys/marketfetch, fee qualification and current cost/policy/source resolution.

## User / Actor Behavior

Submit validated Research experiment and observe QUEUED without any claim/execution. Explicit runner executes that same durable job under existing lease. Different experiments resolve events from their own immutable inputs. Invalid edit/clone cannot persist.

## Functional Requirements

FR-19. Add `queue_backtest(experiment_id)->JobRecord | None` and `run_queued_backtest(experiment_id)->JobRecord | None`; keep `run_backtest` as compatible composition. Queue-only never enters RUNNING, calls candidate/event resolution or creates trial state. Execution requires existing owned job and validated/queued lineage; no job creation shortcut there. Preserve existing return/error/retry/terminal behavior unless it violates these new boundaries and record justified compatibility cases.

## Domain Rules / Invariants

Same experiment/immutable inputs yields one deterministic existing job; cancelled/final experiments never resurrect. A live foreign lease is not stolen. Persist QUEUED truth only after submission succeeds; partial failure/reopen is recoverable without duplicate job/attempt. Existing result-byte-before-terminal publication, cancellation/generation fence and stable child identities remain. No fake queue/status labels.

## Architecture / Design Contract

Add optional constructor `event_resolver: Callable[[ExperimentManifest, str], list] | None = None`. When present, every trial passes its own persisted manifest/pair to it; no request swaps global closures. Legacy pair-only `event_source` remains compatibility fallback, not canonical source proof. Prefer minimal extraction of current methods and existing locks/transactions; no generic dispatcher framework. Explicit Research runner remains unchanged worker identity/LOW job admission; no new scheduler/resource budget.

## Planned Files / Artifacts

src/indodax_lab/evaluation/experiment_service.py; new tests/integration/lab/test_experiment_dispatch.py; minimal affected test_experiment_lifecycle.py only if needed for justified compatible seam tests; APP-07-HANDOFF.md. Worker cannot edit APP06 router/adapters/registry or shared coordinator files.

## Interfaces & Contracts

Existing ExperimentManifest identity/status and run_backtest preserved. Existing SqliteJobQueue submit/claim/fenced publication remains authoritative. New constructor argument is backward-compatible. Do not conflate evaluation ExperimentManifest with contracts.workbench ExperimentManifest.

## Data / Persistence Impact

Existing ExperimentStore/SqliteJobQueue only, no migration. Edit/clone revalidate complete merged manifest and duplicate pairs before writing; rejected operation leaves existing rows/history intact. Validation result publication must not overwrite a concurrent cancel/edit/state change.

## API / External Contract Impact

Public Python seams only; no HTTP mutation, activation, arbitrary external dataset or policy verification claim.

## UI / UX Behavior

Later UI can display actual DRAFT/VALIDATED/QUEUED/RUNNING/terminal states from the owner; no UI changes in this sprint.

## Implementation Steps

Behavior RED with existing real temp service/queue and explicit fake candidate/events, minimal extraction/correction, GREEN focused and lifecycle/recovery/queue affected gates, Ruff/diff and committed handoff. Full safe repository checkpoint scheduled by root after cross-slice integration.

## Required Tests

APP-07-AC0: Queue submission persists one owned QUEUED job without execution and survives reopen.
APP-07-AC1: Explicit runner and cancellation lease fences preserve real terminal publication and child identity.
APP-07-AC2: Immutable experiment event binding and validated edits cannot cross dataset or resurrect cancelled state.
Tests prove no candidate/event invocation at queue boundary, absent-job refusal, duplicate queue, submission/cancel races, recovery/artifact order, existing compatibility run, two different manifests with same pair, invalid/NaN/capital/seed/ref/pair mutations and validation/cancel race. No network/runtime DB.

## Failure / Edge Cases

Unvalidated/cancelled experiment, foreign active lease, queue-only failure, interrupted submission/catalog publication, wrong/unknown event resolver, no events, terminal retry, malformed edit/clone and concurrent validation cancellation.

## Security / Privacy / Safety

No production imports/authority/keys/host. Fixture candidate/event success proves only test behavior; actual canonical resolver/fees remain later admission gates.

## Concurrency / Idempotency

Use existing store compare-and-set/queue leases, no second lock framework. Validate must fence on observed state and immutable input identity, not overwrite a later edit/cancel.

## Performance Constraints

No daemon or wider class than existing LOW; BLAS1 and serialized heavy gates. Existing equal capital split and pair attempt isolation unchanged.

## Observability

Actual job/status/attempt/generation and retained failure reasons. FEES_UNKNOWN stays explicit; do not invent net metrics.

## Migration / Backward Compatibility

Old run_backtest tests and legacy event_source callers remain compatible; new canonical callers use explicit seams and immutable resolver.

## Rollback / Recovery

Prior source/queue data remain valid; failed operations preserve rows; reopened queued job executes through existing lease and published result recovery.

## Acceptance Criteria

APP-07-AC0–2 and all linked invariants executed; active full HTTP workflow not claimed by this foundation alone.

## Definition of Done

Committed scoped source/handoff, RED/GREEN and affected persistence/state-machine gates, root scheduled release checkpoint, independent spec/quality PASS. No live/deploy or whole-app verdict.

## Reviewer Checklist

Inspect complete extraction, queue/status ordering, validated mutation and cancellation fences, legacy compatibility and immutable event binding; consolidate all blockers once. Safety state-machine emergency cycle only by recorded coordinator decision.

## Commit Guidance

Isolated worktree, exact owned paths; no push/merge/deploy or self-approval.

## Handoff Requirements

Exact base/code SHA, behavior proof, commands/exits/skips, compatibility differences, pending actual owner composition and independent verdict.

## Ready-to-Run Implementation Prompt

Fix the narrow public dispatch/event/mutation boundaries over existing services; do not implement HTTP or fake runtime resolution. Coordinate additional scope if a tested defect needs another owner's file.
