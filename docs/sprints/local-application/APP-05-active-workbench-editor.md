# APP-05 — Active Workbench editor

## Metadata

Status: DONE
Owner: /root/app05_workbench_editor | Reviewer: /root/app05_independent_review | Branch: feat/app-05-active-workbench
Domain: local-application | Tier: CORE | Priority: P1 | Type: integration

## Goal

Activate truthful form/YAML/graph editing over existing durable pipeline owners.

## Why This Sprint Exists

The old detached editor contains fabricated zero hashes/dataset coverage and lacks actual YAML binding. Direct mounting would not complete the active application.

## Depends On

- APP-01 — Research catalog and durable pipeline API
- APP-02 — Active Research read pages
- APP-04 — Isolated local stack and shell integration
- RW8-02 — Workbench form and graph editors

## Unlocks

No mandatory dependent sprint.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/production/research-workbench/DOMAIN-AND-LIFECYCLE.md`
- `docs/implementation/CONTRACTS.md`
- `docs/superpowers/specs/2026-10-01-workbench-integration-contract.md`
- `DESIGN.md`

## Current Context

Accepted read pages and local routing exist. Reuse detached editor algorithms and actual catalog APIs, not its invented defaults.

## In Scope

The entire UI/editor portion of the frozen integration contract: real source selectors/coverage, shared manifest forms/YAML/typed accessible graph, validate/save/reload/clone/publish and all truthful failure states.

## Out of Scope

Backend/shell/manifest/global-style changes, legacy editor rewrite, experiment execution/training/live authority.

## User / Actor Behavior

Load/create a real draft, edit its manifest, inspect coverage, validate/save, resolve conflicts explicitly and publish an immutable pipeline without qualification claims.

## Functional Requirements

FR-19, FR-22. The linked exact HTTP and editor contract is binding.

## Domain Rules / Invariants

No fake hashes/registry versions/coverage; exact ArtifactRefs; one manifest state; graph coordinates outside execution payload; saved revision comes from backend.

## Architecture / Design Contract

Reuse existing native React/Kumo/Geist/tokens and form/SVG logic. Impeccable before frontend edits; no new dependencies or graph/YAML library. YAML parsing/export uses server.

## Planned Files / Artifacts

frontend/src/features/research/Workbench.tsx, Workbench.css, Workbench.test.tsx; frontend/src/api/researchWorkbench.ts and researchWorkbench.test.ts; APP-05-HANDOFF.md. Root exclusively owns App.tsx mount and shared API/client files.

## Interfaces & Contracts

Export WorkbenchPage; frozen Workbench integration contract defines exact mutation/validation envelopes. Existing collection/detail/coverage client reused.

## Data / Persistence Impact

Local unsaved edit state only; durable mutations belong solely to backend PipelineService.

## API / External Contract Impact

Dedicated Research prefix only, encoded opaque IDs; read plus explicitly scoped Research draft mutations, never Production controls.

## UI / UX Behavior

Both themes, 16px body, keyboard-labelled controls and graph; loading/empty/unavailable/error/conflict states preserve edits and offer working recovery.

## Implementation Steps

Inspect relevant legacy editor, write behavior RED, implement minimal adaptation, GREEN targeted/affected/type/build, handoff/commit and independent review. Root then closes real backend/browser gate jointly.

## Required Tests

APP-05-AC0: Real registry and coverage evidence never becomes fabricated defaults.
APP-05-AC1: Form YAML graph and save use one canonical manifest without layout fields.
APP-05-AC2: Conflict failure and late responses preserve edits and require explicit recovery.
Dedicated Vitest real ReactDOM interaction/client boundaries; typecheck/build/diff and integrated browser gate.

## Failure / Edge Cases

Missing registry, malformed refs, unknown coverage, invalid YAML/graph, server node issues, stale revisions, slow/out-of-order requests and unavailable mutations.

## Security / Privacy / Safety

No raw exception leaks, unsafe HTML, secret storage, arbitrary code/imports or live actions. Publication is not qualification.

## Concurrency / Idempotency

Exclusive UI-owned paths; one saved revision; abort/generation fencing and disable duplicate pending mutation.

## Performance Constraints

Installed dependencies only, bounded catalog pages, no training or large suite in parallel with another heavy worker.

## Observability

Actual draft/revision/digest/artifact identity, node validation reasons and explicit source unknowns.

## Migration / Backward Compatibility

Legacy generic400 and optional structured validation both supported; existing read client unchanged.

## Rollback / Recovery

Keep unsaved edits on rejection; explicit reload/clone; revert feature-owned delta without modifying durable history.

## Acceptance Criteria

APP-05-AC0–2 executed; full frozen UI contract and joint actual backend browser gate fulfilled before DONE.

## Definition of Done

Committed scoped code/handoff, focused and affected proof, independent spec/quality PASS and root joint backend/browser integration. No whole-app completion claim.

## Reviewer Checklist

Full scoped diff, truthful source bindings, editor semantic serialization and failure/revision behavior; all blockers consolidated once.

## Commit Guidance

Isolated worktree, explicit owned paths only; no push/merge/deploy or self-approval.

## Handoff Requirements

Exact base/code SHA, RED/GREEN commands/exits, source contracts, browser gate pending status and independent verdict.

## Ready-to-Run Implementation Prompt

Implement only declared editor/client paths following exact frozen contract; coordinator mounts and integrates independently accepted code.
