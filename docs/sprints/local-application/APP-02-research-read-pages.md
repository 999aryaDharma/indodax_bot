# APP-02 — Active Research read pages

## Metadata

Status: IN_PROGRESS
Owner: /root/app02_research_ui | Reviewer: independent reviewer required | Branch: feat/app-02-research-read-pages
Domain: local-application | Tier: CORE | Priority: P1 | Type: integration
Admission requires coordinator manifest entry; READY is local implementation eligibility only.

## Goal

Provide reusable Research collection, selected detail and dataset coverage views through a dedicated validated client.

## Why This Sprint Exists

The active shell still needs working Research reads. Existing RW8 contracts permit an independent frontend slice before coordinator proxy/routing integration.

## Depends On

- RW8-01 — Research read models and dashboard navigation; DONE in manifest.
- UI-00 — Kumo and Geist shell foundation with typed API client; DONE in manifest.
- UI-01 — Production and Research context navigation with capability boundary; DONE in manifest.
- UI-02 — Read-only Production operational pages; DONE in manifest.

## Unlocks

No mandatory dependent sprint admitted yet. Planned shell/stack integration consumes this exported component after independent PASS; APP-01 is not a prerequisite for implementing the existing read contract.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/production/main/README.md`
- `docs/production/research-workbench/README.md`
- `docs/production/research-workbench/UI-UX-AND-ROADMAP.md`
- `docs/decisions/CR-20260930-local-application-completion.md`
- `docs/superpowers/specs/2026-09-30-local-application-integration-design.md`
- `docs/superpowers/plans/2026-09-30-local-application-completion.md`
- `docs/sprints/handoffs/RW8-01-HANDOFF.md`
- `docs/sprints/handoffs/UI-00-HANDOFF.md`
- `docs/sprints/handoffs/UI-01-HANDOFF.md`
- `docs/sprints/handoffs/UI-02-HANDOFF.md`
- `DESIGN.md`
- `docs/specs/20-testing-strategy.md`

## Current Context

Existing Research HTTP collections have status/data envelopes. The isolated frontend task consumes contract-shaped test fixtures, visibly test-only; it does not claim live wiring or whole-app completion. User WIP and existing shell/global design remain owned by coordinator.

## In Scope

Dedicated abort-aware Research client and ResearchReadPage({collection}) export for datasets, strategies, models, pipelines, experiments, backtests, candidates, tournament, agents and portfolio-shadow. Include bounded cursor navigation, safe filters, selected detail/back, dataset coverage, retry and evidence states.

## Out of Scope

App/context/client/types/global tokens/Vite/Production edits, detached workbench changes, experiment mutation, editors, advanced reports, synthetic production data, live account calls, routing/proxy startup integration or deployment.

## User / Actor Behavior

Researchers select a collection item, inspect its exact identity/status/evidence, return to results, move through cursor pages, inspect dataset coverage and retry a failed read. No dead action or mutation affordance appears.

## Functional Requirements

FR-19: truthful views of Research registry/experiment/candidate/tournament state. FR-22: manifest-backed dashboard reads without direct activation. Read-only pages do not complete Workbench mutation or promotion workflows.

## Domain Rules / Invariants

Only Research prefix requests. Preserve exact IDs, hashes and Decimal strings; unknown metrics remain explicit. Rank is not qualification. Render allowlisted metadata as text; never execute payload instructions or raw HTML. Generation fencing prevents late reads from replacing current collection/detail/coverage state.

## Architecture / Design Contract

Use Impeccable before frontend changes and existing DESIGN.md/TablePage/evidence primitives, Kumo/Geist, themes and rem typography. Reuse presentation primitives without changing their shared files. Dedicated client validates actual existing envelope and each consumed field at runtime. Inspect dashboard.pen read-only through MCP only if visual detail is needed; never edit it.

## Planned Files / Artifacts

Owned: frontend/src/api/research.ts; frontend/src/api/research.test.ts; frontend/src/features/research/ReadPages.tsx; frontend/src/features/research/ReadPages.test.tsx; optional scoped CSS within frontend/src/features/research/; docs/sprints/handoffs/APP-02-HANDOFF.md. Shared imports may be consumed, not edited.

## Interfaces & Contracts

GET /api/v1/research/{collection}, /{collection}/{id}, /coverage/{dataset_id}. Collection success {status, data: {collection, items, next_cursor, total_count}}; detail/coverage success {status, data}. URI-encode IDs/cursors, restrict collection to known values, preserve abort signals. Local proxy later translates to backend /research/*; never use browser /research/* as API requests.

## Data / Persistence Impact

No persistence or backend changes. Keep request state local to component; no browser cache of credentials or fabricated registry records. Test fixtures stay inside tests and cannot become runtime fallback content.

## API / External Contract Impact

No new backend contract. Invalid/malformed payloads become explicit client errors; unavailable differs from genuine empty data. No Production client reuse for Research authority.

## UI / UX Behavior

Loading, empty, unavailable, malformed/error, stale evidence where supplied and retry are text-labeled. Detail/back and cursor controls have keyboard focus and accessible labels. Coverage reports actual gaps/eligibility; missing metrics never show zero. Both themes and mobile widths retain semantic order and readable normal-zoom rem type. Filters identify whether they apply only to the current page; never imply whole-catalog server filtering when absent.

## Implementation Steps

Read actual contract and shared primitives; use Impeccable; write behavior RED; implement client/component with minimal scoped styles; GREEN focused tests/typecheck/build and diff-check; self-review, owned commit/handoff; independent review. Coordinator stitches routes later.

## Required Tests

Planned mappings, not execution evidence:

- APP-02-AC0: Every Research collection uses only encoded Research GET requests and validates consumed shapes — research.test.ts tests collection/detail/coverage URLs, Decimal/hash preservation, abort and malformed responses.
- APP-02-AC1: Loading empty unavailable malformed and error states stay distinct and retry performs another read — ReadPages.test.ts exercises asynchronous state changes and retry clicks.
- APP-02-AC2: Item selection back cursor navigation and dataset coverage execute working read flows — ReadPages.test.ts clicks actual controls and checks resulting requests and selected identity.
- APP-02-AC3: Late collection detail and coverage responses cannot replace newer selection — ReadPages.test.ts resolves deferred promises out of order across collection changes, selection changes and unmount.
- APP-02-AC4: Exact identity metrics and qualification evidence remain text-safe and unknown values never become zero — ReadPages.test.ts uses hashes, precise Decimal strings, missing metrics and hostile metadata text.
- APP-02-AC5: Read controls support keyboard focus and both themes without global style changes — ReadPages.test.ts checks accessible names/focus; isolated component browser inspection checks themes and mobile presentation.

Run dedicated Vitest files, TypeScript check, production build and diff-check. Full routing/browser stack acceptance is explicitly deferred to integration; static markup is not evidence of click behavior. Record exact commands/exits/SHA and unavailable visual environments honestly.

## Failure / Edge Cases

Unknown collections, malformed arrays/cursors/status, missing detail/coverage, expired cursor, source failure, rapid navigation, retry races and aborted reads. Clear old selection on collection changes and distinguish 404 from empty list success.

## Security / Privacy / Safety

No live credentials, real-account fixtures, mutation requests or authority-bearing defaults. Metadata stays escaped and allowlisted; stable UI errors do not reveal backend stack traces or secrets.

## Concurrency / Idempotency

Abort obsolete reads and independently fence collection/detail/coverage generations. Retry cannot resurrect old selection; read actions are GET-only and have no persistence side effects.

## Performance Constraints

Use bounded existing pagination, not full-catalog preload or polling daemons. No model/artifact downloads or new dependencies.

## Observability

Show source/status/revision and observation timestamps only when supplied and validated. UI read time is not market freshness or eligibility proof.

## Migration / Backward Compatibility

Export a reusable feature component without altering current routes or shared API contracts. Preserve existing themes and DESIGN.md; coordinator adds shell wiring separately.

## Rollback / Recovery

Revert owned client/component commit. Current active shell remains intact until separate integration. Retry recovers transient read failures without inventing cached success.

## Acceptance Criteria

APP-02-AC0 through APP-02-AC5 require exact behaviors listed in Required Tests. Fixtures prove local component behavior only; no live wiring or whole-application readiness is inferred.

## Definition of Done

Owned committed SHA, executed tests/typecheck/build, recorded visual evidence or explicit external limitations, handoff and independent PASS. Coordinator owns manifest and later full-route acceptance.

## Reviewer Checklist

Inspect full scoped diff, every collection, client validation, race handling, accessibility and design preservation. Consolidate blockers once; apply repository batch-fix/delta-review policy. Confirm no synthetic fallback or Production request path.

## Commit Guidance

Use isolated assigned worktree; stage owned paths only. Suggested subject: feat(app-02): add research collection detail and coverage reads. No push, merge or deploy.

## Handoff Requirements

Exact source SHA, owned files, RED/GREEN commands/exits, skips, fixture provenance, visual evidence, exported component/client contract and independent reviewer/verdict. State shell/proxy/routing integration remains pending.

## Ready-to-Run Implementation Prompt

Implement APP-02 dedicated Research client and ResearchReadPage in isolated worktree. Use Impeccable and existing presentation primitives; validate actual contracts, test controls and response races, preserve precise evidence and user WIP. Touch only owned paths and submit committed SHA/handoff for independent review.
