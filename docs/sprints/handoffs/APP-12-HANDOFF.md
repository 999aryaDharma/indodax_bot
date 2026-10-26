# APP-12 Handoff: Durable Experiment API and UI

## Sprint metadata
- **Sprint ID:** APP-12
- **Title:** Durable Experiment API and UI
- **Owner:** `/root/app12_durable_experiment`
- **Spec:** `docs/sprints/local-application/APP-12-durable-experiment-api-and-ui.md`
- **Branch:** `feat/app-12-durable-experiment`
- **Worktree:** `D:\bot-trading\.worktrees\local-app-durable-experiment`

---

## 1. Problem statement & scope
Replaced memory-only experiment stubbing (`_experiments` dict, fake `run -> RUNNING` relabeling, and mock child runs) with durable, persistent SQLite-backed execution:
- Binds HTTP API to canonical `ExperimentService`, `ExperimentStore`, and `JobQueue`.
- Enforces fail-closed HTTP 503 (`RESEARCH_SOURCE_UNAVAILABLE`) when backend experiment infrastructure is unconfigured, preventing fake success.
- Connects complete lifecycle: Create, List, Detail, Validate, Run, Clone, Cancel, Results, Download, and Compare.
- Connects frontend UI to real backend endpoints with action controls (Validate, Run, Cancel, View Results, Download Artifact) and child results visualization.

---

## 2. Touched paths
- `src/indodax_lab/web/research_services.py`: `DurableExperimentAdapter` implementation.
- `src/indodax_lab/web/research_api.py`: Durable experiment routes, compare route before parameterized routes, fail-closed 503 when unconfigured.
- `scripts/dev_research_server.py`: Local development server wiring persistent SQLite stores and `DurableExperimentAdapter`.
- `frontend/src/api/research.ts`: Typed experiment functions (`validateExperiment`, `runExperiment`, `cancelExperiment`, `getExperimentResults`, `downloadExperimentArtifact`) and schemas.
- `frontend/src/api/research.test.ts`: Unit tests for experiment API client operations.
- `frontend/src/app/App.tsx`: Workbench and Research routes mounted.
- `frontend/src/app/context.ts`: Route definitions updated for Workbench and Research.
- `frontend/src/features/research/ReadPages.tsx`: Action buttons, lifecycle feedback, and `ResultsPanel` displaying child execution traces.
- `frontend/src/features/research/ReadPages.test.tsx`: Integration tests for experiment actions and results display.
- `tests/integration/lab/api/test_durable_experiment_api.py`: Comprehensive backend integration test suite.
- `docs/sprints/handoffs/APP-12-HANDOFF.md`: This handoff document.

---

## 3. Verification evidence

### Backend Python Tests
```text
C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/integration/lab/api/test_durable_experiment_api.py -v
======================== 4 passed, 1 warning in 16.50s ========================
exit 0
```

### Affected Subsystem Tests
```text
C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/integration/lab/test_active_workbench_api.py tests/integration/lab/test_workbench_drafts.py tests/integration/lab/test_local_research_services.py tests/integration/lab/test_research_read_api.py tests/unit/lab/web/test_research_services.py -v
======================= 58 passed, 1 warning in 11.94s ========================
exit 0
```

### Frontend Tests (Vitest)
```text
npx vitest run
 Test Files  12 passed (12)
      Tests  113 passed (113)
   Start at  13:57:00
   Duration  14.04s
exit 0
```

### Frontend Build
```text
npm run build
> indodax-systematic-control-plane@0.1.0 build
> tsc -b && vite build
✓ built in 8.11s
exit 0
```

### Static Analysis & Linter
```text
python -m ruff check src/indodax_lab/web/research_api.py src/indodax_lab/web/research_services.py scripts/dev_research_server.py tests/integration/lab/api/test_durable_experiment_api.py
All checks passed!
exit 0
```

### Diff & Whitespace Verification
```text
git diff --check
exit 0
```

---

## 4. Invariant audit
- **Zero Live Keys / Zero Execution Authority:** Backtests execute purely in local sandbox with simulated order matching; no live keys or exchange authority accessed.
- **Fail-Closed on Unconfigured Backend:** When `experiment_adapter` is not configured, endpoints reject requests with HTTP 503 instead of fabricating fake success.
- **Real Orders Traced:** Execution produces real child order records in `child.order_ids`; empty trial disguising is eliminated.
- **Fees Unknown:** Fees remain explicitly `FEES_UNKNOWN` without fabricating net profit metrics.
- **User Work Intact:** Root worktree and user WIP strictly untouched; work committed exclusively on feature branch in worktree.
