# UI dashboard reconstruction handoff

Date: 2026-09-30. Baseline: `dc2d89c248ef0ceb209b620219bac1a20481a136` plus preserved preexisting, uncommitted owner WIP. This handoff describes the current worktree, not a committed or independently approved SHA. Manifest status is unchanged; no DONE, merge, push or deployment is claimed.

## Scope and visual authority

The task reconstructs the owner's existing `dashboard.pen` design in the established Indodax Systematic world, with both light and dark themes. `DESIGN.md` remains the project design system; `dashboard.pen` remains a read-only composition reference. This is an ordinary extension/reconstruction, not a new identity.

The implementation uses the exact existing dark base, text and principal semantic values from `DESIGN.md`: graphite canvas/sidebar/surfaces (`#0D0F12`, `#0A0C0F`, `#13161B`, `#181C22`, `#20262E`), borders (`#292F38`, `#353C47`), text (`#E7E9ED`, `#A9AFB9`, `#7B838F`), blue `#6EA8FE`, green `#63C18A`, amber `#D7A85D`, red `#D87979` and indigo `#918CD8`. Light values come from the MCP-read canvas: `#FAFAFA` canvas, white surfaces, `#F5F5F5` raised surface, `#EDEDED` selection/borders, `#D9D9D9` strong border, `#1D1F20`/`#36393A`/`#717174` text and restrained `#0077B5` blue. Existing semantic aliases remain usable across themes.

Geist Sans/Mono and tabular numbers preserve the incumbent typography. The detector's Geist warnings are accepted because the owner's `DESIGN.md` explicitly names Geist. Border and tone separation preserve the console character; no new design-system identity or speculative token catalog was introduced.

## Actual implementation

- `frontend/src/app/App.tsx`: 240px desktop sidebar with native collapsible navigation groups, 62px collapse, compact 48px context bar, pair row scope, theme switch and persisted `indodax-theme` preference. Mobile has a native workspace selector and existing quick navigation. WITA is display-only; backend timestamp contracts remain UTC.
- `frontend/src/features/production/Dashboard.tsx`: `DashboardContent`, local `Panel` and `Unavailable` components, guarded `dashboardData` and decimal-string `accountValue` formatting. Eight service cells and five account metrics precede two-column equity-history/risk, positions/reconciliation and orders/audit panels. Panels stack on narrower screens. The current readiness batch removes child fetching: App projects per-resource envelopes from one validated GET snapshot.
- `frontend/src/styles/tokens.css`: theme values, responsive composition, dense table integration, textual stale/unavailable/critical states, focus treatment and provenance wrapping.
- `frontend/src/features/production/pages.tsx`: existing generic `Table` exported for reuse. Typed GET validation and snapshot projection remain in `frontend/src/api/client.ts`; no parallel table implementation was created.
- `frontend/src/app/App.test.tsx` and `frontend/src/features/production/Dashboard.test.tsx`: composition, authority boundaries, decimal display and finish-review regression evidence.

Unrelated preexisting owner WIP remains preserved. This handoff does not certify the entire dirty worktree. The readiness batch intentionally includes the safe development-server and Vite proxy changes described below.

## Truth and failure behavior

Production Main remains a read-only control-plane surface. Portfolio equity and available quote cash require available balance authority. Position quantities/cost basis and order quantities retain decimal strings; formatting never passes financial values through `Number`. Pair selection filters position/order rows on the returned page, never account-wide cash or equity. Orders explicitly label the first returned page and total count.

Daily P&L, account exposure, percentage drawdown, backup time and qualification evidence are unavailable rather than fabricated. The equity/drawdown chart explicitly says history is unavailable and explains that snapshots cannot produce the historical series. Health timeline history is also unavailable. Risk utilization/drawdown are shown raw and labelled “as reported”; no uncontracted units, limits or percentages are inferred. Research/System unavailable pages never substitute Production financial state.

The first comprehensive finish review identified two blocking groups. The fix batch places reconciliation mismatch, HALTED risk, active kill switch and UNKNOWN-order alerts above portfolio metrics, including when resource evidence disagrees with the overview snapshot. Known overview and dashboard snapshots remain visible during refresh with explicit last-reported labels and provenance; superseded requests are aborted to prevent late responses replacing current state. Failed/unavailable reads do not manufacture healthy values.

No live keys, running host changes, order writes, ledger changes or runtime database operations were part of this work.

## Verification and review status

Historical reconstruction evidence: targeted composition RED had two behavioral failures and one boundary PASS; the finish-review regressions likewise demonstrated two targeted RED failures before GREEN. The original fix batch passed 7 test files / 41 tests, typecheck and production build. The owner reported exit 0 for the following command in `frontend`; the newer readiness result is recorded below:

```powershell
npm test; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npm run typecheck; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npm run build
```

`rtk git diff --check` also passed. These results apply to the uncommitted worktree above, not evidence transferred from an older SHA.

Independent finish reviewer `/root/impeccable_finish_reviewer` returned delta PASS / SHIP: both frozen Important findings RESOLVED, with no blocker within delta scope. The reviewer independently ran 2 scoped test files / 12 tests (PASS) and scoped diff-check (PASS), inspected cancellation, snapshot retention and adjacent authority contracts, and inspected the four final captures. This delta verdict verifies the accepted fix set; it is not a second comprehensive audit, a committed-SHA approval or a deployment authorization.

Browser MCP/CUA verification captured both themes at desktop width 1440px (full-page captures) and mobile viewport 390×844, and checked workspace switching and 62px sidebar collapse. A long provenance hash initially overflowed mobile and was fixed with wrapping. Local evidence captures:

- `.impeccable/review/desktop-light.png`
- `.impeccable/review/desktop-dark.png`
- `.impeccable/review/mobile-light.png`
- `.impeccable/review/mobile-dark.png`

These are local verification artifacts, not shipping raster assets, and do not claim real-account connectivity or historical-data qualification. The captures show ordinary state. Critical-alert and refresh behavior are supported by rendered regression assertions and code inspection, not a browser capture of live critical state or a critical-state mock.

## Documentation preservation assessment

The completed composition was compared with `DESIGN.md`, `.impeccable/dashboard-direction.md`, current App/Dashboard/table source and theme CSS. The owner-provided design system already uses its own narrative section structure rather than the current Impeccable document frontmatter/section schema. That preexisting format difference is recorded, not repaired. `DESIGN.md` and `dashboard.pen` were preserved; no normalization, replacement design document or speculative sidecar was written. Earlier 38/41-test records are historical; the readiness batch below supersedes them for the current worktree.

Only `docs/sprints/handoffs/UI-REDESIGN-HANDOFF.md` was written by the documentation pass. The independent delta verdict above is recorded from reviewer evidence; no committed SHA or manifest DONE is claimed.

## 2026-09-30 readiness batch

The owner requested readable fonts at 100% browser zoom. Current CSS uses rem sizing: body 16px, operational/table text 14–16px, metadata 12–14px at the normal 16px root. This explicit request extends the earlier density choices while preserving Geist, the palette and `DESIGN.md` unchanged.

App now obtains one validated Production GET snapshot and projects resource envelopes for `DashboardContent`; the dashboard issues no child requests. Unconditional LIVE badges were removed. `scripts/dev_server.py` now serves a read-only local preview without fabricated account fixtures, execution mode, command authority or Research authority. Vite defaults its backend proxy to port 8000 and accepts explicit `BACKEND_PORT` (then `PRODUCTION_API_PORT`).

Current owner evidence: frontend 42 tests PASS, typecheck/build PASS, combined command exit 0; backend API final rerun 48 tests PASS (exit 0, Python ML environment) after temporary-directory permission escalation; focused 13 tests PASS. The additional snapshot regression passed 10 focused tests (8 runtime composition + 2 preview) before the final broad API rerun. Command: `python -m pytest tests/integration/lab/api tests/unit/lab/api -q -p no:cacheprovider`. `tests/integration/lab/api/test_production_runtime_composition.py` proves one account-source call, exact decimal `10`, and unavailable mode/risk/positions/reconciliation/release/audit authorities. A deterministic clock was aligned to the fake account timestamp after the initial assertion exposed a stale fixture. All results refer to baseline `dc2d89c248ef0ceb209b620219bac1a20481a136` plus current uncommitted changes, not an approved source SHA.

Independent reviewer `/root/impeccable_finish_reviewer` returned scoped code/capture PASS for this readiness batch. Four new local captures show both themes at desktop 1440px and mobile 390px with no observed overflow:

- `.impeccable/review/readiness-desktop-light.png`
- `.impeccable/review/readiness-desktop-dark.png`
- `.impeccable/review/readiness-mobile-light.png`
- `.impeccable/review/readiness-mobile-dark.png`

Formal Production readiness is NOT READY: QA-03 is REVIEW; PM-06 is PLANNED with blocked dependencies. Runtime mode, OMS and risk authorities are absent; reconciliation, release, audit and history integrations remain unimplemented. Tailscale Serve, Production/Research isolation and host soak evidence require owner/external work. UI review PASS does not satisfy these gates. No manifest statuses, host configuration, credentials, orders, ledger or deployment were changed.

The next authority integration requires an approved read-only runtime composition/source contract. Do not guess database paths or instantiate writer stores to populate the UI: `ExecutionStateStore` construction initializes database/WAL state, and `DurableModeStore` startup can enter RECOVERY. Those mutations are outside this read-only surface's authority.

Safe preview uses two PowerShell terminals from `D:\bot-trading`:

```powershell
$env:PORT = '8002'
& 'C:/Users/User/miniconda3/envs/ML/python.exe' scripts/dev_server.py
```

```powershell
Set-Location frontend
$env:BACKEND_PORT = '8002'
npm run dev -- --host 127.0.0.1 --port 5176 --config vite.config.ts
```

Open `http://127.0.0.1:5176`. Account data is deliberately unavailable in this preview. Authenticated Production reads use the existing canonical `indodax_lab.runtimes.production.control_plane` runtime and require operator configuration; credentials must never enter the browser. This preview command does not authorize changing the running Production host.

## Readiness continuation — source ownership and repository gates

Added proposed `docs/decisions/CR-20260930-production-operational-read-composition.md`, independently reviewed for source accuracy and authority boundaries. It requires owner acceptance of the operational read-source contract, not credentials or deployment permission. The canonical API composition has no injected mode/OMS/risk owners; the repository `deploy/ibs.service` template targets legacy `src/main.py`, but this is not evidence of deployed ASUS configuration. ADR-012 explicitly does not authorize moving existing state. No new runtime wiring or live inspection was performed.

Repository documentation gates were executed against current bytes:

- `python docs/quality/validate_planning.py`: exit 1, reports manifest/spec status mismatches and DONE entries without referenced evidence. No manifest or sprint-status repair was attempted; independent coordinator review is needed rather than invented evidence.
- `python docs/quality/validate_implementation.py`: initially crashed with `TypeError` because new sprint rollback prose occupies the same `recovery` field used by historical structured provenance. `docs/quality/validate_implementation.py` now selects dictionary-shaped historical recovery records, not truthy rollback strings. The regression in `tests/unit/test_implementation_validator.py` demonstrated RED then GREEN (1 PASS), preserves the historical count check, and still rejects unsupported recovered DONE. The validator now exits 1 with reconstruction-count/provenance and stale next-task/handoff findings; it is not PASS. These findings require reconciling current governance evidence and validator assumptions, not silently weakening checks.
- `rtk git diff --check`: exit 0. Verification is scoped to this offline tooling change; no full repository/release gate is claimed.

Readiness remains incomplete. Approval/source ownership and real target-host evidence are still required. UI and API subsystem test results cannot certify the full project or replace these gates.

The three-file readiness/tooling slice (proposed CR, validator fix and regression) is committed as `8f35afba45ae547fa731b6fd3f71824834221cb0`. Independent reviewer `/root/impeccable_finish_reviewer` verified the exact commit scope/bytes and reran the regression: 1 PASS, scoped verdict PASS. Other UI/integration changes and this handoff remain uncommitted; this committed slice does not certify those bytes or full Production readiness. No push or deployment occurred.

## Approved operational-read continuation

Owner accepted the CR and native plan on 2026-09-30. Backend implementation is committed as `69b040a2590c0774cfaa29bd8b00cd59c5c8aa5f`; see API-08 handoff for exact behavior and offline evidence. The earlier claim that repository operational wiring is entirely unimplemented is superseded: explicit existing-owner injections and four typed read callbacks now exist. Actual deployed owner mapping remains unverified and is still an external gate.

No rendering changes were needed for this continuation. Added client contract assertions for available reconciliation provenance/revision/time and rejection of naive resource timestamps. Existing rendered regressions cover refresh retention, authority rejection, critical alerts and no invented history. The UI remains a preserved local worktree; backend review cannot certify unrelated frontend/user changes. Earlier desktop/mobile light/dark captures remain applicable to unchanged rendering.

Frontend gate before these added contract assertions: 42 tests, typecheck/build exit 0. A fresh contract rerun is required below before closure. Full offline repository run: 2001 passed, two explicitly recorded Windows environment skips; not full platform qualification. Overall Production readiness remains NOT READY pending actual owner composition, host/isolation/soak evidence, platform tests and existing governance validation failures. No live state, deployment, push or merge was performed.

Fresh frontend rerun including new assertions: 42 tests, typecheck/build exit 0, recorded by native task-done helper. Targeted client contract rerun: 11 passed. These prove local worktree bytes, not a committed UI SHA. API-08 comprehensive review found one serialization-isolation blocker; fix and delta review are tracked in its handoff.
