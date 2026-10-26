# APP-13 Handoff: Research Lifecycle Adapters and UI

## Sprint metadata
- **Sprint ID:** APP-13
- **Title:** Research Lifecycle Adapters and UI: Candidate Packaging, AgentFactory Forward Shadow Agents, Tournament Cohorts/Top 10 Leaderboard, PortfolioShadow Shared Capital, and Promotion Request/Export Bridge
- **Owner:** `/root/app13_research_lifecycle`
- **Spec:** `docs/sprints/local-application/APP-13-research-lifecycle-adapters.md`
- **Branch:** `feat/app-13-research-lifecycle`
- **Worktree:** `D:\bot-trading\.worktrees\local-app-research-lifecycle`

---

## 1. Problem Statement & Scope
Implemented durable adapters, HTTP REST endpoints, typed frontend clients, and interactive UI action controls for the five active Research lifecycle domain services:
1. **Candidate Packaging & Lifecycle:** Binds `CandidateRegistry` to durable REST endpoints (`POST /research/candidates/package`, `POST /research/candidates/{id}/transition`). Supports candidate state machine transitions (`ADMIT_TO_SHADOW`, `GRADUATE_TO_TOURNAMENT`, `RETIRE`).
2. **AgentFactory Durable Forward Shadow Agents:** Binds `AgentFactory` to durable REST endpoints (`POST /research/agents/{id}/start`, `pause`, `recover`, `retire`). Tracks live kernel state machines in SQLite persistence.
3. **Tournament Cohorts & Top 10 Leaderboard:** Binds `TournamentService` to durable REST endpoints (`POST /research/tournament/cohorts`, `GET /research/tournament/{cohort_id}/leaderboard`, `POST /research/tournament/agents/{agent_id}/qualify`). Enforces the core invariant that **Rank is not qualification** (strictly requires 90-day forward duration, 100 closed trades, and zero incidents).
4. **PortfolioShadow Shared Simulated Capital:** Binds `PortfolioShadowService` to durable REST endpoints (`POST /research/portfolio-shadow`, `POST /research/portfolio-shadow/{run_id}/reconcile`). Tracks portfolio equity, fees, drawdowns, and per-run reconciliation.
5. **Promotion Request & Governance Export Bridge:** Binds `PromotionService` to durable REST endpoints (`POST /research/promotions`, `POST /research/promotions/{request_id}/export`). Exports candidate-bound `ExportArtifact` with deterministic SHA-256 checksum and strict zero-deployment authority (`NO_DEPLOYMENT_AUTHORITY`).
6. **Fail-Closed 503 Guard:** When lifecycle domain services are unconfigured, requests return HTTP 503 `RESEARCH_SOURCE_UNAVAILABLE` instead of fabricating fake success.

---

## 2. Touched Paths
- `src/indodax_lab/evaluation/candidates.py`: Added `check_same_thread=False` and `list_candidates()` query.
- `src/indodax_lab/evaluation/promotion_requests.py`: Added `check_same_thread=False` to SQLite connection.
- `src/indodax_lab/paper/agents.py`: Added `check_same_thread=False` to SQLite connection; preserved active kernels.
- `src/indodax_lab/paper/portfolio_shadow.py`: Added `list_runs()` query to SQLite persistence.
- `src/indodax_lab/paper/tournament_service.py`: Added `check_same_thread=False`, `get_cohort()`, and `list_cohorts()` queries.
- `src/indodax_lab/web/research_services.py`: Implemented `DurableCandidateAdapter`, `DurableAgentAdapter`, `DurableTournamentAdapter`, `DurablePortfolioShadowAdapter`, and `DurablePromotionAdapter`.
- `src/indodax_lab/web/research_api.py`: Mounted lifecycle REST routes, query handlers, and fail-closed 503 verification.
- `scripts/dev_research_server.py`: Wired `--lifecycle` flag, domain service SQLite persistence, and adapter injection into local dev server.
- `frontend/src/api/research.ts`: Added `promotions` collection, lifecycle fields, typed client functions (`transitionCandidate`, `startAgent`, `pauseAgent`, `recoverAgent`, `retireAgent`, `getTournamentLeaderboard`, `qualifyTournamentAgent`, `reconcilePortfolioShadow`, `exportPromotion`).
- `frontend/src/api/research.test.ts`: Added unit tests for lifecycle client functions.
- `frontend/src/app/context.ts`: Added `Promotions` route mapping to Research Workbench.
- `frontend/src/app/context.test.ts`: Updated smartphone navigation route count assertion to 12.
- `frontend/src/app/App.tsx`: Added `Promotions` icon and navigation group entry.
- `frontend/src/features/research/ReadPages.tsx`: Added `LeaderboardPanel`, `ExportPanel`, action buttons (Candidate transitions, Agent controls, Tournament Leaderboard & Qualify, Shadow Reconcile, Promotion Export), and disclaimer banners.
- `frontend/src/features/research/ReadPages.test.tsx`: Added integration tests for all lifecycle UI controls and panels.
- `tests/integration/lab/api/test_durable_research_lifecycle_api.py`: Comprehensive backend integration test suite.
- `docs/sprints/handoffs/APP-13-HANDOFF.md`: This handoff document.

---

## 3. Verification Evidence

### 3.1 Backend Integration Tests
```text
C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/integration/lab/api/test_durable_research_lifecycle_api.py -v
======================== 6 passed, 1 warning in 5.68s =========================
exit 0
```
- `test_unconfigured_lifecycle_services_return_503`: PASSED
- `test_candidate_lifecycle_durable`: PASSED
- `test_agent_lifecycle_durable`: PASSED
- `test_tournament_cohort_and_qualification`: PASSED
- `test_portfolio_shadow_lifecycle`: PASSED
- `test_promotion_request_and_export`: PASSED

### 3.2 Affected Subsystem Tests
```text
C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/integration/lab/api/test_durable_experiment_api.py tests/integration/lab/test_active_workbench_api.py tests/integration/lab/test_local_research_services.py tests/integration/lab/test_research_read_api.py tests/unit/lab/web/test_research_services.py -v
======================= 56 passed, 1 warning in 15.24s ========================
exit 0
```
All 56 affected subsystem tests passed cleanly.

### 3.3 Static Analysis & Linter
```text
C:\Users\User\miniconda3\envs\ML\python.exe -m ruff check src/indodax_lab/web/research_api.py src/indodax_lab/web/research_services.py src/indodax_lab/evaluation/candidates.py src/indodax_lab/evaluation/promotion_requests.py src/indodax_lab/paper/agents.py src/indodax_lab/paper/portfolio_shadow.py src/indodax_lab/paper/tournament_service.py scripts/dev_research_server.py tests/integration/lab/api/test_durable_research_lifecycle_api.py
All checks passed!
exit 0
```

### 3.4 Frontend Unit & Integration Tests (Vitest)
```text
npx vitest run
 Test Files  16 passed (16)
      Tests  137 passed (137)
   Duration  10.57s
exit 0
```

### 3.5 Frontend Production Build & Typecheck
```text
npm run build
> indodax-systematic-control-plane@0.1.0 build
> tsc -b && vite build --config vite.config.ts
✓ 4783 modules transformed.
✓ built in 6.29s
exit 0
```

### 3.6 Whitespace and Diff Check
```text
git diff --check
exit 0
```

---

## 4. Invariant & Safety Audit
- **Zero Live Keys / Zero Real Execution:** All research agents, cohorts, shadow portfolios, and candidates run in isolated local simulation. No live credentials, exchange APIs, or production databases accessed.
- **Fail-Closed 503:** Unconfigured lifecycle services strictly return HTTP 503 `RESEARCH_SOURCE_UNAVAILABLE` instead of fabricating fake in-memory responses.
- **Rank != Qualification:** Tournament leaderboard strictly separates ranking from qualification. Qualification strictly enforces 90-day duration, 100 closed trades, and zero incidents.
- **Governance Export Authority:** Promotion export produces an immutable governance artifact with SHA-256 digest under explicit `NO_DEPLOYMENT_AUTHORITY` banner; production maintains exclusive deployment authority.
- **Repository Isolation:** Root repository and user WIP preserved without modification. All work isolated to `feat/app-13-research-lifecycle` worktree.
