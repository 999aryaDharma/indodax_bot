# Production Operational Read Composition Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Connect existing Production-owned operational read sources to the single-snapshot dashboard without creating trading or persistence authority.

**Architecture:** Reuse `create_app`, `ProductionReadService` and the existing immutable read models. The first composition is in-process: the owning Production runtime explicitly supplies already-running mode/OMS/risk instances and typed readers for reconciliation, release, fills and audit. The API never constructs writer stores or infers a deployed source from a target storage path. Separate-process readers require a separately specified publication contract rather than silently loading live files.

**Tech Stack:** Existing Python/FastAPI/Pydantic/Decimal, React/TypeScript and existing test runners; no new dependency.

**Spec:** `docs/decisions/CR-20260930-production-operational-read-composition.md` (owner accepted), ADR-011, ADR-012, existing API-00/API-01/API-02 contracts.

## Global Constraints

- Production owns real orders, ledger, risk and reconciliation; Research remains isolated.
- No live host, credential, order or database access; no writer-store startup, migration, push or deployment.
- Preserve Decimal strings, timezone-aware UTC, resource revisions and source observation times.
- Missing/corrupt/stale source evidence never becomes healthy, zero, verified or financially authoritative by default.
- Full host/release gates remain independent of local tests; no manifest DONE or release qualification is implied.

## Review Focus

- Accidentally injecting a Research owner must reject rather than label its state Production.
- A source with old/future/naive timestamps must not become fresh merely because HTTP responds now.
- A failing optional source must not erase independent account/OMS evidence or leak private exception content.
- Startup/read requests must not reset mode, create files or configure SQLite WAL.
- A new source revision must affect aggregate identity; one refresh must perform only one account read.

### Task 1: Explicit operational composition and typed auxiliary readers

**Files:**
- Modify: `src/indodax_lab/runtimes/production/control_plane.py`
- Modify: `src/indodax_lab/api/app.py`
- Modify: `src/indodax_lab/api/services/production_read.py`
- Test: `tests/integration/lab/api/test_production_runtime_composition.py`
- Test: `tests/unit/lab/api/test_production_read_models.py`

**Interfaces:**
- Consumes: existing `create_app` mode/execution/risk injections, existing `ProductionModeView`, `PositionsView`, `OrdersView`, `RiskView`, `ReconciliationView`, `ReleaseView`, `FillsView`, `AuditView` and `ResourceEvidence`.
- Produces: optional explicit mode/execution/risk keyword injections on `create_production_app_from_env`; optional callable readers for `ReconciliationView`, `ReleaseView`, `FillsView`, `AuditView` on `create_app`/`ProductionReadService`. Auxiliary callbacks return the existing immutable view; source identity must belong to `production.*`, and available evidence requires a revision and aware source observation time. Unavailable results retain explicit reasons. No default reader or writer is constructed.

- [ ] Write behavior tests: injected instances appear in API state unchanged; a fake account is read once; typed auxiliary data reaches its existing endpoint/snapshot; missing/throwing/Research/invalid-time readers become unavailable; corruption does not leak exception text. Track test files/diffs as this task's owned paths.
- [ ] Observe targeted behavior RED against current code, not an import/dependency failure.
- [ ] Forward explicit owners and optional readers through the existing composition. Validate reader output and freshness using the existing read-model vocabulary; keep unavailable fallbacks. Incorporate reader revisions into aggregate identity. Keep command routes disabled and operator capability `production.read` only.
- [ ] Run targeted tests, all `tests/unit/lab/api` and `tests/integration/lab/api`, architecture boundary tests and affected static/diff checks. Record exact commands/exits and no live calls.
- [ ] Commit only owned backend paths; preserve the existing dirty UI/user worktree. Obtain independent comprehensive review for the exact SHA; fix accepted blockers as one batch.

### Task 2: Dashboard contract verification and handoff

**Files:**
- Test/modify only where required: `frontend/src/api/client.ts`, `frontend/src/api/types.ts`, `frontend/src/api/client.test.ts`, `frontend/src/app/App.test.tsx`, `frontend/src/features/production/Dashboard.test.tsx`
- Update: `docs/sprints/handoffs/UI-REDESIGN-HANDOFF.md`

**Interfaces:**
- Consumes: Task 1's unchanged single-snapshot route and existing resource views.
- Produces: tested UI display of available operational values and explicit unavailable/stale states; no new trading controls or invented history.

- [ ] Add regression coverage for auxiliary sources, source revision/time, refresh retention, authority rejection and a malformed snapshot; observe RED for any required UI behavior change before editing.
- [ ] Reuse the existing snapshot projection and dashboard components. Keep unsupported equity/history/metrics unavailable until a separate backend contract proves them.
- [ ] Run `npm test`, `npm run typecheck`, `npm run build`, diff checks and relevant desktop/mobile light/dark checks if rendering changes.
- [ ] Handoff exact backend SHA, local UI worktree scope, independent review, actual runtime mapping still needed, and external gate status. Do not certify Production readiness from local fixtures.

## Completion boundary

This plan implements repository read composition, not live activation. Actual source ownership and connection on the deployed runtime remain configuration evidence; host isolation, restore/incident drills, QA-03 and PM-06 gates remain required. Candidate qualification is not synthesized or shortened. If in-process ownership cannot be established, stop and specify the separate-process read contract rather than importing legacy runtime modules or opening writer stores.
