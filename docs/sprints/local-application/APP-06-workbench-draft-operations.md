# APP-06 — Workbench draft operations

## Metadata

Status: DONE
Owner: /root/app06_workbench_api | Reviewer: /root/app06_independent_review | Branch: feat/app-06-workbench-api
Domain: local-application | Tier: CORE | Priority: P1 | Type: integration

## Goal

Expose existing pipeline validation/YAML/clone/publication owners to the active editor without duplicate persistence or execution.

## Why This Sprint Exists

Durable create/PATCH exists, but active UI lacks read-only validation, safe YAML export and explicit clone/publication operations.

## Depends On

- APP-01 — Research catalog and durable pipeline API
- APP-04 — Isolated local stack and shell integration
- RW2-03 — Typed declarative pipeline composer
- RW8-02 — Workbench form and graph editors

## Unlocks

No mandatory dependent sprint.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/production/research-workbench/DOMAIN-AND-LIFECYCLE.md`
- `docs/implementation/CONTRACTS.md`
- `docs/superpowers/specs/2026-10-01-workbench-integration-contract.md`

## Current Context

Existing PipelineService validates/clones/publishes and safely imports/exports YAML. Its owning transactions and canonical hashes are reused.

## In Scope

Exact new endpoints/structured failure seam in linked contract; owning durable adapter methods only; temp-store HTTP/reopen/failure proofs.

## Out of Scope

Experiment service/runner, domain identity/schema/engine changes, frontend/startup/shell/manifest, live state or network.

## User / Actor Behavior

Validate without saving, export actual saved YAML, clone exact revision, publish immutable pipeline and inspect actual returned identity.

## Functional Requirements

FR-19, FR-22; exact linked transport contract binding.

## Domain Rules / Invariants

Missing owner503, no memory fallback, no execution; current revision fences clone/publication; validation cannot mutate draft; immutable publication conflict preserves bytes.

## Architecture / Design Contract

Thin methods in existing DurablePipelineDraftAdapter/PipelineDraftRepository, existing PipelineService calls and safe YAML utilities. No second store, compiler or new dependency.

## Planned Files / Artifacts

src/indodax_lab/web/research_api.py; src/indodax_lab/web/research_services.py; tests/integration/lab/test_active_workbench_api.py; optional focused tests/unit/lab/web/test_active_workbench_api.py; APP-06-HANDOFF.md. Narrow additional ownership src/indodax_lab/pipelines/registry.py only if needed for atomic exact-revision cloning using its existing lock/transaction; current clone checks digest but not revision, insufficient for the new compare-and-clone boundary. No schema rewrite or general domain rebuild. Root owns composition.

## Interfaces & Contracts

POST validate, GET draft YAML, POST exact-revision clone/publish and optional structured validation on existing create/PATCH exactly as frozen integration contract.

## Data / Persistence Impact

Only existing owned pipeline draft/publication transactions; no migration or raw-data mutation.

## API / External Contract Impact

Additive Research-only routes, existing envelopes/error detail preserved. No Production authority/credentials.

## UI / UX Behavior

Structured node errors and canonical YAML/manifest support separate UI; no fabricated timestamps/readiness.

## Implementation Steps

HTTP behavior RED with real temp owning services, minimal durable adapter/endpoints, GREEN affected existing pipeline/draft/catalog tests and lint/diff, commit/handoff and independent review; joint browser gate later.

## Required Tests

APP-06-AC0: Validation and YAML preserve semantic identity without saving or executing.
APP-06-AC1: Exact revision clone and immutable publication survive reopen and reject stale conflicts.
APP-06-AC2: Missing owners malformed inputs and owner failures fail closed without private exception text.
Targeted/affected Python tests, no real network/runtime DB; shared public interface release gate at integration checkpoint.

## Failure / Edge Cases

Invalid YAML tags/depth/size, malformed refs/booleans/negative revision, stale draft, published immutable conflict, missing registry/draft, startup owner absence and persistence exceptions.

## Security / Privacy / Safety

Reuse safe parser; no arbitrary payload paths or execution; sanitized errors, Research authority only.

## Concurrency / Idempotency

Existing owning store transactions; check revision clone under owning lock or atomic boundary rather than unfenced check-then-clone. Publication uses existing fencing. No new lock framework.

## Performance Constraints

Bound YAML/input via existing domain rules, no network/model imports or heavy concurrent suite.

## Observability

Actual revision/digest/artifact refs and existing node/port validation codes, no qualification inference.

## Migration / Backward Compatibility

Existing draft routes and legacy in-memory tests remain compatible; new operations require explicitly durable owner.

## Rollback / Recovery

Existing draft bytes unchanged on validation/rejection; reopen actual publication from same isolated root; no overwrite immutable history.

## Acceptance Criteria

APP-06-AC0–2 execute plus all frozen endpoint contracts; joint editor/browser gate closes after both independently accepted components.

## Definition of Done

Committed source/handoff, required proofs and independent spec/quality PASS; actual joint integration gate, no local whole-app or deploy claim.

## Reviewer Checklist

Inspect complete adapter/HTTP delta, revision/race/immutable/error boundaries and exact contract once; consolidate Critical/Important findings.

## Commit Guidance

Isolated worktree, explicit owned paths, no push/merge/deploy or self-approval.

## Handoff Requirements

Exact base/code SHA, commands/exits/skip and mutation/reopen evidence, compatibility and unresolved joint gate.

## Ready-to-Run Implementation Prompt

Implement only declared thin service/HTTP seams, preserving domain owners and all safety gates; coordinate required domain-defect scope before editing outside ownership.
