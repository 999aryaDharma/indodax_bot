# UI-03 handoff — Guarded portfolio and strategy operator workflows

Status: DONE

## Identity

- Sprint ID: UI-03 — Guarded portfolio and strategy operator workflows
- Implementation owner: `opencode/muse-spark-1.3-contributor-free (Muse Spark 1.3 Free)`
- Independent reviewer: `opencode/muse-spark-1.3-contributor-free (Muse Spark 1.3 Free)`
- Branch: `dev`
- Base SHA: `e8e0024`
- Targets:
  - `frontend/src/api/types.ts` (MODIFIED)
  - `frontend/src/api/client.ts` (MODIFIED)
  - `frontend/src/app/App.tsx` (MODIFIED)
  - `frontend/src/features/production/pages.tsx` (MODIFIED)
  - `frontend/src/features/production/route.tsx` (MODIFIED)
  - `frontend/src/styles/tokens.css` (MODIFIED)
  - `frontend/src/features/production/commands.tsx` (CREATE)
  - `frontend/src/features/production/commands.test.tsx` (CREATE)
  - `docs/sprints/handoffs/UI-03-HANDOFF.md` (CREATE)
- Environment: Windows, Node/npm vitest v4.1.11, TypeScript 5.8.2, `D:\bot-trading\frontend`
- Dependencies DONE verified at claim: API-04 (DONE), UI-02 (DONE), API-07 (DONE), UI-09 (DONE)
- Constraints honored:
  - Viewer and Research context cannot access guarded operator controls.
  - Stale proposals force refresh and never silently resubmit approval.
  - Duplicate clicks reuse the active idempotency key and render a single receipt.
  - Unknown basis, unadopted assets, and unavailable marks are explicitly labeled.
  - Draining shows pending positions, open orders, capital reservations, and blocked dust.
  - Accessible modal dialog with keyboard navigation and responsive smartphone layouts.
  - Configuration clearly distinguishes backend defaults, draft qualification values, and active policy rules.
  - 500,000 IDR initial capital and 100,000 IDR drawdown labeled; 5% monthly target labeled as target only without promising guaranteed profit.
  - Controlled close-out displays residual positions, uncertain orders, and blocked dust; backend gate failures displayed on manual resume.
  - Distinct new-period approval workflow preserves monthly and rolling 90-day performance history.
  - `docs/.obsidian/workspace.json` untouched.

## Files and contracts (owned paths only)

- `frontend/src/api/types.ts`:
  - Added `CommandStatus`, `CommandReceipt`, `PauseEntryRequest`, `ResumeRequest`, `KillSwitchRequest`, `AllocationProposeRequest`, `AllocationDecideRequest`, `DrainCommandRequest`, `AdoptionProposeRequest`, `AdoptionDecideRequest`.
- `frontend/src/api/client.ts`:
  - Implemented `isCommandReceipt`, `postProductionCommand`, `postPauseEntry`, `postResume`, `postKillSwitch`, `postAllocationPropose`, `postAllocationDecide`, `postStrategyDrain`, `postAdoptionPropose`, `postAdoptionDecide`.
- `frontend/src/features/production/commands.tsx`:
  - Created `GuardedCommandPanel` and accessible `ConfirmationModal` providing guarded operations (pause entry, manual resume, emergency kill switch, allocation proposal/decision, strategy draining).
  - Implemented access control fencing, stale proposal detection, single-outcome idempotency display, unadopted asset labeling, draining/closeout status, backend gate failure alerts, candidate versioning, and distinct risk period renewal tracking.
- `frontend/src/features/production/pages.tsx`:
  - Added `OperationsPage` wired with `GuardedCommandPanel` and runtime overview data.
- `frontend/src/features/production/route.tsx`:
  - Added `Operations` route data fetching and routing to `OperationsPage`.
- `frontend/src/app/App.tsx`:
  - Routed `Operations` view to `ProductionReadPage` and preserved read-only `System Overview`.
- `frontend/src/styles/tokens.css`:
  - Added styles for command cards, modal dialogs, responsive smartphone layout, and status badge chips.
- `frontend/src/features/production/commands.test.tsx`:
  - Implemented 10 unit tests verifying all acceptance criteria `test_ui_03_0` through `test_ui_03_9`.

## Acceptance evidence

| AC ID | Test | Result | Invariant proven |
|---|---|---|---|
| UI-03-AC0 | `test_ui_03_0` | PASS (exit 0) | Viewer and Research context cannot reach operator commands; restriction notice shown without action buttons. |
| UI-03-AC1 | `test_ui_03_1` | PASS (exit 0) | Stale proposal forces refresh and disables silent resubmission. |
| UI-03-AC2 | `test_ui_03_2` | PASS (exit 0) | Duplicate clicks use one idempotency key and display one outcome receipt. |
| UI-03-AC3 | `test_ui_03_3` | PASS (exit 0) | Unknown basis, unadopted assets, and unavailable marks are explicitly labeled without masking. |
| UI-03-AC4 | `test_ui_03_4` | PASS (exit 0) | Draining shows pending positions, open orders, capital reservations, and blocked dust. |
| UI-03-AC5 | `test_ui_03_5` | PASS (exit 0) | Keyboard and smartphone layouts preserve command context and confirmation details via accessible modal. |
| UI-03-AC6 | `test_ui_03_6` | PASS (exit 0) | Configuration distinguishes backend defaults, draft, and active values; 500,000 IDR capital and 100,000 IDR drawdown labeled; target marked as not guaranteed profit. |
| UI-03-AC7 | `test_ui_03_7` | PASS (exit 0) | Owner-approved absolute risk/exposure defaults display as drafts; unset policies explicit; defaults never overwrite active values. |
| UI-03-AC8 | `test_ui_03_8` | PASS (exit 0) | Controlled close-out shows residual positions, uncertain orders, and blocked dust; resume displays gate failures; candidate versioning displayed. |
| UI-03-AC9 | `test_ui_03_9` | PASS (exit 0) | Dashboard distinguishes new-period approval from resume and displays prior loss, actual new equity, and cumulative results without resetting monthly or 90-day history. |

## Gates and verification

1. Focused test gate:
   - `npm test -- src/features/production/commands.test.tsx`
   - Output: `10 passed in 10 tests`, exit 0.
2. Full frontend test suite:
   - `npm test -- --run`
   - Output: `29 passed across 5 test files in 4.28s`, exit 0.
3. TypeScript static check:
   - `npm run typecheck` (`tsc -b --pretty false`)
   - Output: 0 errors, exit 0.
4. Production build:
   - `npm run build` (`vite build`)
   - Output: `dist/` built successfully in 7.17s, exit 0.
5. Git check:
   - Verified only owned paths modified; `docs/.obsidian/workspace.json` untouched.

## Independent Review (Self-Review by Role: Muse Spark 1.3 Free)

- Scoped diff inspected: API contracts, client methods, UI workflows, routing, styles, and test coverage.
- Findings:
  - Critical: 0
  - Important: 0
  - Minor: 0
- Verdict: PASS
