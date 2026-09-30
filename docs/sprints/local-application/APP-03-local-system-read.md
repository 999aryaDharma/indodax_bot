# APP-03 — Local System read vertical slice

## Metadata

Status: READY
Owner: unclaimed | Reviewer: independent reviewer required | Branch: feat/app-03-local-system-read
Domain: local-application | Tier: CORE | Priority: P1 | Type: integration
Admission requires coordinator manifest entry; READY is not host or venue qualification.

## Goal

Expose truthful GET-only local System reads and reusable frontend pages with explicit unavailable external sources.

## Why This Sprint Exists

System routes need actual source evidence instead of placeholder monitors. A local process observation must never imply ASUS, Production, feed or backup health.

## Depends On

- API-00 — Shared API envelope, error, provenance and capability contracts; DONE in manifest.
- UI-00 — Kumo and Geist shell foundation with typed API client; DONE in manifest.
- UI-01 — Production and Research context navigation with capability boundary; DONE in manifest.
- UI-02 — Read-only Production operational pages; DONE in manifest.

## Unlocks

No mandatory dependent sprint admitted yet. Planned isolated stack/shell integration consumes this factory and page export after independent PASS; real owned-source qualification remains separately gated.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/production/main/README.md`
- `docs/production/research-workbench/README.md`
- `docs/decisions/CR-20260930-local-application-completion.md`
- `docs/superpowers/specs/2026-09-30-local-application-integration-design.md`
- `docs/superpowers/plans/2026-09-30-local-application-completion.md`
- `docs/sprints/handoffs/API-00-HANDOFF.md`
- `docs/sprints/handoffs/UI-00-HANDOFF.md`
- `docs/sprints/handoffs/UI-01-HANDOFF.md`
- `docs/sprints/handoffs/UI-02-HANDOFF.md`
- `DESIGN.md`
- `docs/specs/20-testing-strategy.md`

## Current Context

API evidence vocabulary and frontend primitives exist. This task introduces a separate local read factory with explicit injected sources. No host/feed/clock/backup qualification or live source inventory is claimed from prior DONE sprints or synthetic tests.

## In Scope

create_system_app factory; GET-only /api/v1/system overview, market-data, infrastructure, logs, audit and settings; dedicated validated System client; SystemReadPage({page}) export. Local process diagnostics and explicit owned read callbacks, bounded/redacted logs/audit, filters/retry/detail where actual contracts support them.

## Out of Scope

App/context/Vite/global CSS, Production/Research router edits, startup integration, host control/arbitrary files, collector/metrics daemon, new persistence, financial objects/credentials, live calls/state, trading commands, deployment and guessed platform readiness.

## User / Actor Behavior

Operators inspect actual local process scope and available injected evidence, filter bounded log/audit results, inspect provided detail and retry failures. Unconfigured external domains visibly remain unavailable; settings are inspection only.

## Functional Requirements

FR-22: evidence-backed dashboard read views without activation. FR-23: preserve Production authority boundaries and truthful release/operational evidence; local System never becomes financial or execution authority.

## Domain Rules / Invariants

Keep local, Production and Research source identities distinct and reject namespace mismatches. Never borrow one authority's health for another. Unknown/throwing/stale sources fail closed. No fabricated counts, observation timestamps, host inventory, feed or backup health; PID/version/uptime prove only the current local API process.

## Architecture / Design Contract

Reuse existing API envelope/provenance/error and evidence vocabulary. Explicit owned readers only; no auto-discovery or financial-service construction. Stdlib PID/version/monotonic/aware UTC may describe local process. Reuse safe diagnostics/log mechanisms already present. Use Impeccable before frontend changes and existing DESIGN.md/TablePage/evidence components. Keep scoped CSS, themes and rem typography; dashboard.pen is read-only if inspected through MCP.

## Planned Files / Artifacts

Owned: src/indodax_lab/web/system_api.py; tests/integration/lab/test_local_system_api.py; frontend/src/api/system.ts; frontend/src/api/system.test.ts; frontend/src/features/system/ReadPages.tsx; frontend/src/features/system/ReadPages.test.tsx; optional scoped CSS within frontend/src/features/system/; docs/sprints/handoffs/APP-03-HANDOFF.md. No shared files or manifest edits.

## Interfaces & Contracts

create_system_app accepts explicit local read sources and exposes /api/v1/system/overview, /market-data, /infrastructure, /logs, /audit, /settings. Use current typed API envelope/provenance conventions with explicit local process/source identity and unavailable reason codes. Readers publish detached data and validated aware UTC observation evidence; local process revision cannot stand in for external source revision. Frontend validates each consumed envelope/field, encodes bounded query parameters and supports abort. No POST/PATCH/PUT/DELETE command routes.

## Data / Persistence Impact

No schema/store/collector. Test sources use temporary data and fake callbacks. Server accepts no client-controlled arbitrary file path; logs/audit come only from explicitly configured owners.

## API / External Contract Impact

New isolated System read namespace; Production/Research contracts unchanged. Document implemented shapes and limits in handoff for coordinator integration. Unconfigured readers return explicit unavailable evidence, not empty successful collections or healthy defaults.

## UI / UX Behavior

Loading, genuine empty, unavailable, stale, malformed/error and retry remain distinguishable. Overview/infrastructure labels actual local process scope. Market-data shows separate authorities; logs/audit render escaped redacted text and bounded filters/detail. Settings display safe allowlisted values only. No restart, write, repair, activate or fake monitor buttons. Preserve both themes, mobile semantics and keyboard focus/labels.

## Implementation Steps

Read API contracts and safe existing mechanisms; define minimum explicit read shapes; RED backend/client/UI; implement factory and dedicated pages; GREEN focused backend/frontend plus affected API contract checks, typecheck/build/lint/diff; self-review and owned commit/handoff; independent comprehensive review.

## Required Tests

Planned mappings, not execution evidence:

- APP-03-AC0: Real diagnostics identify only the local API process and unknown host feed backup qualifiers remain unavailable — test_local_process_scope_and_external_unknowns in tests/integration/lab/test_local_system_api.py.
- APP-03-AC1: Absent throwing stale and wrong-namespace readers fail closed without borrowing other source authority — test_system_source_failure_freshness_and_namespace in tests/integration/lab/test_local_system_api.py.
- APP-03-AC2: Logs audit and settings are bounded redacted and cannot read arbitrary client paths — test_system_bounds_redaction_and_path_refusal in tests/integration/lab/test_local_system_api.py.
- APP-03-AC3: Every System page exposes GET-only reads without financial or host control construction — test_system_get_only_and_no_authority_construction in tests/integration/lab/test_local_system_api.py.
- APP-03-AC4: Client validates evidence and encoded queries while retaining abort and explicit unavailable errors — system.test.ts exercises valid, malformed, unavailable, HTTP failure and abort responses.
- APP-03-AC5: All System pages execute loading empty unavailable error retry filter and available-detail flows without late-response replacement — ReadPages.test.ts clicks controls and resolves deferred responses out of order.
- APP-03-AC6: System evidence stays text-safe accessible and legible in both themes — ReadPages.test.ts checks labels/focus/escaped content; isolated browser inspection checks themes and mobile widths.

Run focused backend and frontend files, affected API-envelope/negative/security tests, Ruff, TypeScript check, build and diff-check. A new public API contract requires repository gate per AGENTS.md/testing strategy. Record commands/exits/source SHA/skips. Whole-stack routing and real host/feed/backup qualification remain external to this slice.

## Failure / Edge Cases

Future/naive/stale observations, wrong owner identity, oversized log lines/results, secret-bearing errors, malformed settings, invalid limits/cursors/filters, absent detail and rapid page/retry races. Independent source failures must not suppress unrelated valid local evidence.

## Security / Privacy / Safety

No live keys/account calls/financial state, credential discovery, host changes, arbitrary file reading or executable payloads. Redact sensitive configured values and error text server-side, before responses. UI escaping is additional protection, not server redaction replacement.

## Concurrency / Idempotency

Read callbacks publish detached internally consistent views; cross-owner atomicity is not promised. GET cannot mutate source state. Abort/fence obsolete page and detail requests to prevent response races.

## Performance Constraints

Define documented hard limits for log/audit item count, text length, filter input and cursor size using existing patterns; test refusal/truncation policy. No background work, polling daemon, full-file scans, new dependencies or expensive platform probes.

## Observability

Source identity, observed UTC, revision and reason codes reflect actual owners. No raw exception secrets. Distinguish process availability from external readiness and report external scenario gaps in handoff.

## Migration / Backward Compatibility

Add isolated factory/client/page exports only. No runtime startup or existing API/UI behavior changes until coordinator integration. Existing shared envelopes and design contracts remain authoritative.

## Rollback / Recovery

Revert owned slice. No runtime data requires rollback. Failed readers recover through fresh GET/retry; no synthetic cached health or process restart action.

## Acceptance Criteria

APP-03-AC0 through APP-03-AC6 require exact behaviors listed in Required Tests. Local process and fixture evidence never qualify ASUS, venue, real feeds, backups or Production trading.

## Definition of Done

Committed owned SHA, meaningful RED/GREEN and required contract gates, honest visual/environment limits, complete handoff and independent PASS. Coordinator alone admits/updates manifest; final integrated app and external readiness remain separate.

## Reviewer Checklist

Inspect full backend/client/UI diff and evidence contracts once. Verify GET-only routes, no financial construction, no guessed authority/freshness, redaction before response, hard bounds, races and design/accessibility. Consolidate blockers; use repository batch-fix/delta-review policy.

## Commit Guidance

Use isolated assigned worktree and explicit owned paths. Suggested subject: feat(app-03): add isolated local system reads and pages. No push, merge or deploy.

## Handoff Requirements

Exact SHA, actual source shapes/limits, paths, RED/GREEN commands/exits/skips, visual evidence, source identity mapping, external host/feed/security/backup gates and independent reviewer/verdict. State startup/proxy/shell integration remains pending.

## Ready-to-Run Implementation Prompt

Implement APP-03 isolated GET-only System factory and dedicated client/pages. Reuse existing evidence/design primitives with Impeccable, explicit read owners and real local process diagnostics. Prove namespace/freshness/redaction/bounds/races using fake sources; touch only owned files and submit committed SHA/handoff for independent review.
