# APP-04 — isolated local stack / shell integration handoff

Status: DONE for scoped local read-stack integration. Owner: /root. Independent reviewer: /root/app04_independent_review. Branch: feat/app-04-local-stack. Worktree: D:/bot-trading/.worktrees/local-app-integration.

## Source / provenance

- Accepted slice root commit: `48bfc31c2da9387d382e19fc66d1c3f8fab2d972`, exact APP-01 `f6ac383`, APP-02 `9c125719`, APP-03 `f437c59`, each independent spec/quality PASS.
- Preserved incumbent UI/user WIP baseline: `33eb8d88c32f1af58030e7fb9cfb46ea50e1ff89`. This snapshot preserves user changes, not new APP-04 authorship or a review approval of all existing UI.
- APP-04 code/run-guide commit: `1fc29aa587a4822e9eb145edd0caf176b69c7cb7`. Review the complete delta from `33eb8d88`, including this handoff's subsequent documentation commit.
- Sprint admission/spec: root `docs/sprints/local-application/APP-04-isolated-local-stack.md`; root manifest coordinator-owned. Final DONE waits on independent integration PASS and actual deferred gates, not passing component tests alone.

## Delivered

Shell binds every Research read collection and six System pages to their accepted components. Dedicated navigation, deep links/history, System branding, themes and existing readable tokens remain. Workbench currently opens pipeline inspection; **editing is not implemented/claimed complete**.

Vite uses distinct local API targets, specific prefixes before Production, Research API rewrite and no browser `/research` proxy. Scripts explicitly load TS configuration even when a user-generated `vite.config.js` exists. App build cache no longer writes through the shared node_modules junction. jsdom metadata reuses the already installed/reviewed dependency; no new dependency installation.

Research factory binds its own DatasetRegistry, StrategyService/Store, ModelRegistry and PipelineService with durable drafts, no registry seeding or Production state. Startup failure and normal shutdown close owned stores. Unowned experiment/paper collection endpoints return 503, suppressing the legacy memory-backed fake RUNNING path. System runs separately with only actual local process evidence.

Integration fixes: explicit null optional ArtifactRefs are accepted while malformed refs still rejected; Research refresh retains only same-request last-known evidence with STALE/error/retry. Different cursor/selection/collection is fenced and pending reads aborted. Existing System last-known behavior is reused conceptually, not new shared abstractions.

## Behavior RED/GREEN and final gates

Commands ran in this worktree; frontend cwd `frontend`. All fixtures/DBs test-only; no real keys, account requests, orders, live DB/host changes, push, merge or deploy.

1. Initial targeted routing/proxy/null-ref RED: 5 failed / 34 passed, exit1. Minimal integration then targeted GREEN:39 passed, exit0. Initial full suite exposed 2 obsolete route-count/default-port expectations; updated those intentional contract expectations, then96 passed.
2. Startup RED: seeded legacy defaults ignored real catalog and unsupported mutable collection returned200 rather than503 (2 failed). Durable factory GREEN. Startup resource failure RED proved missing pipeline close; minimal cleanup fix passed.
3. Resumed refresh RED on 2026-10-01: `npm test -- src/features/research/ReadPages.test.tsx --maxWorkers=1`, 1 failed / 7 passed, exit1; `last-known-id` disappeared during refresh. Fix then full suite caught one test expectation incorrectly naming the generic error instead of existing client `Research API is unreachable`; corrected assertion to the actual alert behavior, not the response retention requirement.
4. Final `npm test -- --maxWorkers=1`: **98 passed /13 files**,28.88s, exit0. Includes refresh failure/recovery and cursor fencing.
5. `npm run typecheck`: exit0. `npm run build`: exit0, Vite7.3.6,7.08s, no build warnings. Code matches1fc29aa; build outputs/caches unstaged.
6. Latest startup gate with Python3.12.13 `C:/Users/User/miniconda3/envs/ML/python.exe`, PYTHONPATH includes this worktree/src and this plan workspace, BLAS/OMP/MKL/NUMEXPR1; `-m pytest -q -p no:cacheprovider -p reviewed_slice_socket_deny tests/integration/lab/test_local_stack.py --basetemp D:/bot-trading/.worktrees/local-app-integration/.test-tmp-app04-20261001-startup`: **3 passed**,3.49s, exit0. One existing python_multipart deprecation warning. Earlier combined preview/startup gate5 passed; unchanged preview source belongs to preserved baseline.
7. `python -m ruff check` using ML interpreter on two new scripts and startup test: exit0. `rtk git diff --check`: exit0.
8. Safe repository backend checkpoint already ran once over immutable accepted domain/API code at33eb8d88/48bfc31: **2038 passed,2 skipped,14 warnings**,120.95s, exit0; APP-04 startup file excluded there and separately tested above. Full report/log in root `.superpowers/sdd/2026-09-30-local-application-completion/reviewed-slice-repository-gate.md` and `reviewed-slice-pytest.log`. Skips: Linux /proc VmHWM and Windows self-referential symlink privilege. Warnings:1python_multipart +13sklearn unknown iprint. This prior-SHA evidence is not relabeled as a full suite at1fc29aa.

Environment failures explicitly not behavior RED: managed sandbox esbuild `spawn EPERM`; lost PTY session after permission switch; plain default Python missing yaml/pyarrow; one test command used incorrect preview test path and collected nothing. These were resolved with restored user Full Access and the already-installed ML interpreter, not new dependencies or permission bypass.

## Actual local browser / service smoke

Owned local processes only: Production preview8120, Research8121 (explicit plan-local sandbox root), System8122, frontend5177. Earlier session verified SPA HTML200 deep links versus API JSON200 under distinct prefixes. No Production account data available, System infrastructure PID matched its actual service process; unknown sources stayed unavailable.

Chrome desktop/light/dark and mobile390px were inspected via MCP. Browser zoom100%, computed body/root/table type16px; desktop1482px document width matched viewport; mobile document did not overflow. Mobile Research navigation intentionally scrolls horizontally. Browser back/forward and workspace switching worked. Emitted viewport screenshots were inspected, but the saved `app04-research-viewportscreenshot-unqualified-20261001.png` was a scaled desktop capture and is **not responsive screenshot evidence**. No physical-device or cross-engine claim.

Fresh resumed Chrome tab259224749: real empty datasets loaded. Stopped only owned Research process; Refresh displayed `Last known evidence · STALE`, `Research request failed (500)` and Retry while retaining results. Restarted Research with identical owned root; Retry cleared error/STALE and recovered empty results. Observed actual server PID30312; no synthetic records or browser interception. This closes the previously interrupted restart/retry check.

## Run / pending work

See `docs/implementation/LOCAL-RUN.md` for four exact local commands and user checklist. Root currently preserves its user WIP and is **not** equivalent to this worktree until independently reviewed delta is copied with collision checks. In particular preserve root user @types/node/package/lock and generated config; copy integration script changes selectively.

Remaining application work: canonical Workbench editor and experiments, candidates/agents/tournament/shared paper portfolio/promotion requests, Production detail flows and separately authorized sandbox guarded controls, public-market shadow composition and final whole-app acceptance. External host/soak/security/recovery/qualification gates remain separate and unverified. Neither APP-04 nor this local preview establishes100% completion or deployment readiness.

Independent review: comprehensive spec/quality PASS at7776789, no Critical/Important blockers. Test-only compatibility delta0561694 also independently PASS; two extensionless config test imports now explicitly select TS, preserving user-generated JS. Root copy initially RED2failed96passed due to stale JS imports, then GREEN98passed13files28.83s; root typecheck0/build0(21.40s). Exact18 reviewed file blobs matched before coordinator closeout. User package @types/node and existing root WIP preserved; no whole-app verdict. Minor dependency warnings and automated history-traversal strengthening remain backlog. Full review report is in this plan's root workspace app04-independent-review.md; root manifest records exact review identity/source.
