# APP-13 — Research lifecycle adapters and UI

## Metadata

Status: READY
Owner: /root/app13_research_lifecycle | Reviewer: /root/app13_independent_reviewer | Branch: feat/app-13-research-lifecycle
Domain: local-application | Tier: CORE | Priority: P0 | Type: integration

## Goal

Wire durable domain owners (`CandidateRegistry`, `AgentFactory`, `TournamentService`, `PortfolioShadowService`, `PromotionService`) to the HTTP API router and frontend research UI without memory-only stubs, fake qualifications, or live execution authority.

## Why This Sprint Exists

In APP-01 and APP-02, the Research read repository established read catalog wrappers, but collections such as `candidates`, `agents`, `tournament`, and `portfolio-shadow` were largely stubbed with in-memory dictionaries or simple test lists. In Section 4.D of the project takeover instructions, the complete Research lifecycle flows must be backed by their real durable domain services:
1. `CandidateRegistry` (`src/indodax_lab/evaluation/candidates.py`): packaging completed experiments, lineage verification, lifecycle transitions (`SHADOW_REGISTER`, `RETIRE`).
2. `AgentFactory` (`src/indodax_lab/paper/agents.py`): candidate-bound isolated forward-shadow agents, start/pause/recover/retire lifecycle over per-namespace stores.
3. `TournamentService` (`src/indodax_lab/paper/tournament_service.py`): cohort manifests, Top 10 leaderboard with drawdown filtering, explicit distinction between rank and qualification (rank 1 != qualification).
4. `PortfolioShadowService` (`src/indodax_lab/paper/portfolio_shadow.py`): shared simulated capital, reservation ledger, overlapping pair rejection, and reconciliation.
5. `PromotionService` (`src/indodax_lab/evaluation/promotion_requests.py`): promotion request intake, candidate qualification verification, and export of candidate-bound `ExportArtifact` packages with deterministic SHA-256 checksums and strict zero-deployment authority.

## Depends On

- APP-01 — Research catalog durable API
- APP-02 — Research read pages
- APP-12 — Durable experiment API and UI

## Unlocks

- Complete local Research Workbench lifecycle testability and whole-app integration closeout.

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
- `docs/sprints/handoffs/APP-01-HANDOFF.md`
- `docs/sprints/handoffs/APP-02-HANDOFF.md`
- `docs/sprints/handoffs/APP-12-HANDOFF.md`
- `docs/specs/20-testing-strategy.md`

## Current Context

The core domain classes (`CandidateRegistry`, `AgentFactory`, `TournamentService`, `PortfolioShadowService`, `PromotionService`) already exist in the codebase with comprehensive unit and property guarantees. However, they need durable HTTP adapters and API router bindings in `src/indodax_lab/web/research_services.py` and `src/indodax_lab/web/research_api.py`, server setup in `scripts/dev_research_server.py`, typed client methods in `frontend/src/api/research.ts`, and interactive lifecycle UI components in `frontend/src/features/research/ReadPages.tsx`.

## In Scope

1. Implement durable adapters in `src/indodax_lab/web/research_services.py` wrapping:
   - `CandidateRegistry` -> `DurableCandidateAdapter`
   - `AgentFactory` -> `DurableAgentAdapter`
   - `TournamentService` -> `DurableTournamentAdapter`
   - `PortfolioShadowService` -> `DurablePortfolioShadowAdapter`
   - `PromotionService` -> `DurablePromotionAdapter`
2. Wire HTTP router endpoints in `src/indodax_lab/web/research_api.py`:
   - Fail-closed 503 `RESEARCH_SOURCE_UNAVAILABLE` when an individual domain owner is unconfigured.
   - Candidates: list, get, package, transition.
   - Agents: list, get, start, pause, recover, retire.
   - Tournament: list cohorts, get cohort details, leaderboard with Top 10 and exclusions, qualify check.
   - Portfolio Shadow: list runs, get run details, create run, reconcile.
   - Promotions: list requests, get request, submit request, export candidate artifact.
3. Wire dev server initialization in `scripts/dev_research_server.py` supporting CLI flags / factory hooks for full lifecycle mode.
4. Extend frontend client `frontend/src/api/research.ts` with typed methods for candidate actions, agent lifecycle, tournament leaderboard, portfolio shadow reconciliation, and promotion export.
5. Enhance `frontend/src/features/research/ReadPages.tsx` with:
   - Candidate lifecycle actions (Transition, Retire).
   - Agent lifecycle controls (Start, Pause, Recover, Retire).
   - Tournament view highlighting that Rank != Qualification, Top 10 leaderboard, and exclusions.
   - Portfolio Shadow view showing shared capital positions and reconciliation status.
   - Promotion export action generating downloadable `ExportArtifact` JSON with prominent disclaimer: "NO DEPLOYMENT AUTHORITY".
6. Comprehensive backend and frontend test suites verifying all 5 entities and their invariants.

## Out of Scope

- Live Indodax trading, real private keys, or deployment mode transitions.
- Automatic production activation (export artifacts remain external input packages only).
- Offline neural training or Lenovo-specific distributed training orchestration.

## Acceptance Criteria & Test Mapping

- **APP-13-AC0**: Candidate package, get, list, and lifecycle transitions interact with durable `CandidateRegistry`; unconfigured service returns 503.
  - Test: `tests/integration/lab/api/test_durable_research_lifecycle_api.py::test_candidate_lifecycle`
- **APP-13-AC1**: Forward-shadow agents interact with durable `AgentFactory` (start, pause, recover, retire) over per-namespace stores; unconfigured service returns 503.
  - Test: `tests/integration/lab/api/test_durable_research_lifecycle_api.py::test_agent_lifecycle`
- **APP-13-AC2**: Tournament cohorts and leaderboards enforce Top 10 drawdown filtering; rank does NOT imply qualification (unresolved incidents or missing 90-day/100-trade gate fail closed).
  - Test: `tests/integration/lab/api/test_durable_research_lifecycle_api.py::test_tournament_cohort_and_qualification`
- **APP-13-AC3**: Portfolio Shadow operates over shared simulated capital and separate reservation ledger; overlapping pair owners reject; independent tournament evidence cannot qualify shared-capital proof.
  - Test: `tests/integration/lab/api/test_durable_research_lifecycle_api.py::test_portfolio_shadow_lifecycle`
- **APP-13-AC4**: Promotion requests produce candidate-bound `ExportArtifact` packages with deterministic SHA-256 checksums, with strict zero-deployment-authority disclaimers and no live mode mutations.
  - Test: `tests/integration/lab/api/test_durable_research_lifecycle_api.py::test_promotion_request_and_export`
- **APP-13-AC5**: Frontend UI exposes candidate packaging & transitions, agent controls with recovery, tournament leaderboard & exclusions, portfolio shadow positions & reconciliation, and promotion export without live execution leaks.
  - Test: `frontend/src/features/research/ReadPages.test.tsx` + `frontend/src/api/research.test.ts`
