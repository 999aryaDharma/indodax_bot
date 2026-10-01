# APP-04 — Isolated local stack and shell integration

## Metadata

Status: DONE
Owner: /root | Reviewer: /root/app04_independent_review | Branch: feat/app-04-local-stack
Domain: local-application | Tier: CORE | Priority: P1 | Type: integration
Worktree: D:/bot-trading/.worktrees/local-app-integration; base48bfc31. Existing root UI/user WIP is captured separately as provenance before integration changes.

## Goal

Connect reviewed read components and durable catalogs to a runnable isolated local stack.

## Why This Sprint Exists

Research/System components are reviewed but still detached from navigation and local service startup.

## Depends On

- API-00 — Shared API envelope, error, provenance and capability contracts
- UI-00 — Kumo and Geist shell foundation with typed API client
- UI-01 — Production and Research context navigation with capability boundary
- UI-02 — Read-only Production operational pages
- RW8-01 — Research read models and dashboard navigation

## Unlocks

APP-05, APP-06

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/superpowers/specs/2026-09-30-local-application-integration-design.md`
- `docs/sprints/handoffs/APP-01-HANDOFF.md`
- `docs/sprints/handoffs/APP-02-HANDOFF.md`
- `docs/sprints/handoffs/APP-03-HANDOFF.md`
- `DESIGN.md`

## Current Context

Root reviewed-copy commit48bfc31 contains exact accepted slice code. Root existing dashboard/user changes remain preserved and are not attributed to this task.

## In Scope

Separate local Research/System startup; explicit durable Research owner injection; API-prefix-only Vite proxies; all read-route shell bindings; deep links, navigation and recovery tests; local run guide.

## Out of Scope

Live keys/account/order/runtime/host changes, fake financial fixtures, deploy, mutable Research completion, new authority or engine.

## User / Actor Behavior

Start three isolated services plus frontend; inspect datasets/pipelines/Research collections and System evidence; navigate directly/back/forward, retry service failures and change theme.

## Functional Requirements

FR-19, FR-22, FR-23: active Research and truthful dashboard observability with authority separation.

## Domain Rules / Invariants

Production preview is read-only with unavailable real account. Research uses its own durable root, no Production credentials. System reports local process only; unknown sources stay unavailable. No fake runner/qualification exposed.

## Architecture / Design Contract

Use reviewed ResearchReadPage/SystemReadPage and existing shell/tokens. Dedicated /api/v1/research proxy rewrites to /research, /api/v1/system targets System. Never proxy browser /research paths. Impeccable preserves both themes and comfortable100% zoom type; dashboard.pen read-only.

## Planned Files / Artifacts

frontend/src/app/App.tsx, context.ts and their tests; frontend/vite.config.ts and src/app/local-stack.test.ts; frontend/src/api/research.ts and tests; frontend/src/features/research/ReadPages.tsx and tests for integration-discovered refresh recovery; frontend package metadata and isolated tsconfig.app build cache; scripts/dev_research_server.py, dev_system_server.py; tests/integration/lab/test_local_stack.py; docs/implementation/LOCAL-RUN.md; APP-04-HANDOFF.md. Coordinator solely owns shared paths. No new UI world or dependency beyond already reviewed jsdom metadata.

## Interfaces & Contracts

Existing exported read components and HTTP envelopes; explicit local ports/roots. Canonical unimplemented mutable endpoints must not masquerade as durable execution.

## Data / Persistence Impact

Reuse DatasetRegistry, StrategyStore/Service, ModelRegistry and PipelineService in Research root. Startup creates only owned local Research stores, never accesses existing live state.

## API / External Contract Impact

Production unchanged. Research HTTP remains /research for direct clients, browser client /api/v1/research through proxy. System prefix unchanged.

## UI / UX Behavior

Every collection/system read has discoverable navigation and direct route. Workbench landing may expose working pipeline/dataset inspection while editing remains explicitly pending later unit. No whole-Workbench completion claim.

## Implementation Steps

Capture root incumbent WIP as baseline; RED routing/proxy/startup isolation; minimal wiring; GREEN focused/affected/browser gates; commit owned changes and independent review.

## Required Tests

APP-04-AC0: Separate roots and API-only proxies preserve authority and deep links.
APP-04-AC1: Direct routes navigation back and forward reach all Research and System read pages.
APP-04-AC2: Failure recovery themes and mobile views retain truthful state.
Full safe Python/frontend checkpoint, typecheck/build/lint/diff. Record source SHA/exits/skips.

## Failure / Edge Cases

Unavailable service, malformed response, stale last-known evidence, cross-context late response, process restart, root collisions and direct-route reload.

## Security / Privacy / Safety

Bind localhost; no live/private credentials or runtime state. Do not expose legacy memory-backed RUNNING mutations as canonical real execution. Local read authority only.

## Concurrency / Idempotency

One owner per file. Three services use separate processes/roots. Browser request cancellation/generation fences reused; no shared SQLite across hosts.

## Performance Constraints

Reuse installed runtime/dependencies. Run heavy gates serial with one Vitest worker and bounded BLAS threads because prior memory pressure was observed.

## Observability

Actual IDs/provenance/source status; distinguish available-empty registry from missing source. No account health inference.

## Migration / Backward Compatibility

Add routes/proxies/entry points without replacing user changes. Existing direct Research HTTP remains compatible.

## Rollback / Recovery

Revert only integration delta; accepted slice code remains. Fresh reads recover service loss; durable drafts reopen from own root.

## Acceptance Criteria

APP-04-AC0–2 must execute as listed; full active app completion and deployment qualification remain separate.

## Definition of Done

Committed scoped changes, behavior RED/GREEN and required integrated gates, independent PASS, run guide and honest source/skip evidence. Do not mark whole application complete.

## Reviewer Checklist

Inspect complete integration delta and preserved-baseline provenance; verify actual process/root boundaries, API-only proxy order, route behavior, truthful unavailable and exposed mutation policy. Consolidate all blockers once.

## Commit Guidance

Isolated worktree; explicit owned paths; no merge/push/deploy. Reviewed local patches copied by coordinator with collision checks.

## Handoff Requirements

Exact baseline/code SHA, accepted component provenance, commands/exits/skips, browser evidence, local launch commands, pending mutable/external gates and independent verdict.

## Ready-to-Run Implementation Prompt

Wire accepted slices into existing shell and separate local services; preserve root user WIP, use Impeccable, prove behavior and submit for independent review.
