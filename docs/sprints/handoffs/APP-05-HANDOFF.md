# APP-05 — active Workbench editor handoff

Status: DONE for the scoped editor. `/root/app05_independent_review` delta PASS at `a94f713` resolves I1/I2; joint mount `d2b2f25` independently PASS. Fresh joint gate: 131 frontend PASS,2163 Python PASS/6 explicit platform skips,typecheck/build PASS (510KB bundle warning). Actual MCP browser save/YAML/409/latest-revision clone/publish/restart/recovery and100%16px light/dark/mobile metrics passed. Three accepted Minor items remain backlog. Runtime and whole-app/deploy readiness not claimed. Earlier pending statements below are historical worker evidence.

## Source and ownership

- Worktree: `D:/bot-trading/.worktrees/local-app-workbench`; branch: `feat/app-05-active-workbench`.
- Base: `0561694268d0cef08908954dbaa010489745dfa0` (accepted APP-04 integration).
- Code commit: `8e92638b3a3d4b325bb20081e96766c7046953a0`.
- Owned code: `frontend/src/features/research/Workbench.tsx`, `Workbench.css`, `Workbench.test.tsx`; `frontend/src/api/researchWorkbench.ts`, `researchWorkbench.test.ts`.
- Requirements: root `docs/sprints/local-application/APP-05-active-workbench-editor.md` and `docs/superpowers/specs/2026-10-01-workbench-integration-contract.md`; those newer admission documents were read from the coordinator checkout because they are absent from this base. No copies or shared admission edits made.
- Dependencies confirmed DONE by coordinator: APP-01, APP-02, APP-04, RW8-02. APP-06 frozen HTTP contract permits this isolated frontend slice; its code acceptance and actual browser integration remain coordinator gates.

## Delivered behavior

`WorkbenchPage` exports the active editor for coordinator mounting. Actual bounded catalog pages/detail/coverage reuse existing Research reads and encoded opaque IDs. Dataset evidence remains distinct from immutable reference identity; selected dataset pair/timeframe constraints come only from returned manifest fields. Dataset references are not incorrectly inserted into component_refs: the owning validator binds only TA/model components there. Empty, unavailable, partial and unknown sources remain explicit; no default BTC, hashes, registry versions, coverage, costs or qualification claims.

One manifest drives native identity fields, exact JSON reference/parameter fields, typed node/edge controls and accessible SVG. The port rules reuse the detached editor and owning validator. Graph coordinates stay local; Enter/Space selects and arrow keys move layout. Schema/graph/cycle validation remains owning-server authority. Incomplete user-created manifests contain empty missing identities and cannot be submitted. Field JSON shape and finite-number guards preserve unparsed input and prevent Infinity from silently becoming null during JSON serialization.

Server-only YAML import returns the canonical parsed manifest/report/digest. Rejected YAML remains local, unsaved and distinct from form/graph. Server export explicitly exports a saved revision; subsequent form edits label the YAML snapshot stale. Form/graph changes serialize only semantic fields. All mutation responses validate durable ID/revision/digest/manifest and exact ArtifactRefs including schema_version.

Validate, create/PATCH save, reload, clone and publish use only `/api/v1/research`. Save adopts returned revision without guessing. Pending duplicates are disabled and guarded synchronously; abort/edit generation checks fence late results. Newer edits survive pending save/reload and failed mutations. Conflict disables overwrite and offers explicit Reload saved or Clone saved. Clone uses a new backend identity while preserving local edits. Publish displays exact immutable identity and says publication is not runtime or Production qualification. Existing immutable catalog manifests can reopen as unsaved input. No Run action.

## Evidence

Environment: Windows PowerShell; Node `v24.11.0`, npm `11.6.1`; installed shared node_modules junction; React19, Vitest4.1.11/jsdom27.4.0, TypeScript5.9, Vite7.3.6. Native npm commands retained exact test/build output; RTK used for git/search/diff. No installs or dependency metadata changes.

All commands used worktree `frontend` unless noted. REDs ran against explicitly uncommitted working deltas over base0561694, not falsely attributed to a previous immutable SHA.

1. Baseline `npm test -- --maxWorkers=1 src/api/research.test.ts src/features/research/ReadPages.test.tsx`:45 passed, exit0.
2. Initial behavior RED `npm test -- --maxWorkers=1 src/api/researchWorkbench.test.ts src/features/research/Workbench.test.tsx`:2 failed, exit1. Missing real registry empty state and missing malformed draft rejection were observed against executable minimal stubs, not missing-module errors. Initial implementation GREEN:2 passed, exit0.
3. Expanded contract/DOM gate initially19 passed/1 failed because a synthetic test handler loaded revision9 while its assertion incorrectly expected7. Corrected the assertion to returned revision9. This fixture mismatch is not behavior RED.
4. YAML snapshot behavior RED: same focused command,22 passed/1 failed, exit1; form edits left the old parsed YAML digest presented without stale-snapshot labeling. Added stale label; affected gate68 passed, exit0.
5. Nonfinite parameter behavior RED `npm test -- --maxWorkers=1 src/features/research/Workbench.test.tsx`:15 passed/1 failed, exit1; exponent1e999 parsed as Infinity and remained submittable. Recursive finite JSON guard fixed it. Affected gate70 passed, exit0.
6. Dataset semantic-binding RED `npm test -- --maxWorkers=1 src/features/research/Workbench.test.tsx -t 'distinguishes unavailable registries'`:1 failed,15 deliberately unselected, exit1; actual dataset-constraint action was missing. Replaced orphan-producing dataset component action with actual pair/timeframe constraints.
7. Final affected gate `npm test -- --maxWorkers=1 src/api/researchWorkbench.test.ts src/features/research/Workbench.test.tsx src/api/research.test.ts src/features/research/ReadPages.test.tsx`:70 passed/4 files,11.75s, exit0, no skips. These exact working/staged source bytes became8e92638.
8. `npm run typecheck`:exit0. Final `npm run build`:exit0, Vite7.3.6,7.17s. This build compiles the feature through TypeScript, but bundling its mounted route awaits coordinator App integration; no claim that the unmounted route was browser-tested.
9. `rtk git diff --cached --check`:exit0 on code commit scope. Impeccable context loaded incumbent DESIGN.md; `impeccable.cmd detect --json --target frontend/src/features/research/Workbench.tsx`:exit0,`[]`. Incumbent tokens/themes,16px body and responsive single-column fallback preserved. No design-system writes, images, dashboard.pen edits or spawned reviewers.

10. Post-commit8e92638 `npm test -- --maxWorkers=1 src/api/researchWorkbench.test.ts src/features/research/Workbench.test.tsx`:25 passed/2files,6.05s, exit0, no skips. This is exact immutable-source focused proof, distinct from the pre-commit affected gate.

No frontend lint script/config exists; TypeScript static check and scoped diff gate were used. Backend/release/host suites were not appropriate to this frontend-only owner; root owns shared checkpoint and real integrated gates. Only the three generated TypeScript/config build files created by these commands were removed; they are regenerable.

## Remaining gates and limits

Coordinator mounts WorkbenchPage and runs the actual APP-06 backend/browser save/reload/conflict/validation workflow, both themes and desktop/mobile inspection after independent code PASS. Browser screenshot/visual verdict and independent comprehensive reviewer identity are intentionally absent, not fabricated. The Impeccable reviewer/documenter steps are delegated to coordinator by the explicit no-helper/no-reviewer ownership brief; incumbent DESIGN.md remains unchanged.

Required comprehensive review: full owned diff/spec/quality surface at code8e92638 plus this handoff commit. No self-approval, manifest status edit, merge, push or deployment. No live keys/private account/orders/ledger/runtime DB/host authority accessed. Disposable build outputs/caches were not committed.

## Consolidated fix cycle 1 — frozen I1/I2

The independent comprehensive report reviewed054d13e/code8e92638 and froze exactly Important I1/I2, Critical0. Reviewer `/root/app05_independent_review`; coordinator accepted the blockers. This single fix batch changes only Workbench.tsx and its DOM tests, code `60b2091735d071451b6cb6382e6a4c4f41383d26`. Delta review must compare054d13e to the returned handoff commit, verifying I1/I2 and adjacent async/CAS contracts rather than conducting a second full audit.

- I1: explicit Clone saved now reads the latest draft identity and clones with its returned revision, without calling adopt or replacing any local form/JSON/YAML/layout. A signal check between read and clone prevents an obsolete read from issuing a subsequent mutation. Any newer CAS race remains an explicit409 with retained local state.
- I2: run tracks its active operation name; changing or clearing pipeline selection cancels only a pending Load pipeline, increments its generation and synchronously clears operation/pending/busy state. Old read completion cannot adopt or clear a newer operation. Dataset/strategy selection does not cancel a pending Save draft.
- Regression RED over054d13e plus uncommitted tests: `npm test -- --maxWorkers=1 src/features/research/Workbench.test.tsx -t 'refreshes current identity|cancels obsolete pipeline load'`:3 failed,16 intentionally unselected, exit1,5.64s. Clone sent7 despite server8; both switch-to-B and clear-selection kept A's load signal un-aborted. These are behavior RED, not fixture/import failures.
- Same targeted GREEN after minimal patch:3 passed,16 intentionally unselected, exit0,5.85s. Test models server7 to8 advancement, Save7 conflict, clone CAS requiring8, actual new clone identity and retained unsaved form/invalid JSON/unparsed YAML/local SVG layout. Both selection cases load B successfully before a deliberately late A response; B remains current.
- Adjacent added evidence: second CAS conflict during clone remains explicit; unmount aborts the identity read and prevents clone mutation; dataset and strategy selection leave pending save un-aborted and it completes at returned revision8.
- Affected gate before code commit, exact bytes committed60b2091: `npm test -- --maxWorkers=1 src/api/researchWorkbench.test.ts src/features/research/Workbench.test.tsx src/api/research.test.ts src/features/research/ReadPages.test.tsx`:76 passed/4files,11.74s, exit0, no skips.
- Scoped diff check exit0; Impeccable craft-floor read immediately before UI patch; detector exit0,`[]`. Existing16px body/themes unchanged. Ruff is inapplicable to this TS-only patch; no frontend lint configuration added.

- Exact post-code60b2091: `npm test -- --maxWorkers=1 src/api/researchWorkbench.test.ts src/features/research/Workbench.test.tsx`:31 passed/2files,6.29s, exit0, no skips. `npm run typecheck`:exit0. `npm run build`:exit0, Vite7.3.6,6.55s; TypeScript included, mounted new route remains coordinator gate. Three regenerable build cache/config outputs were removed, no source edits after proof.

Final handoff SHA is recorded in the coordinator report. The three reviewed Minor items remain backlog: prior-context YAML snapshot labeling on immutable reopen, textarea error association and graph node viewBox bounds. Browser/App/actual backend integration remains coordinator-owned and pending. No shared files, API contract/backend, shell mount, dependencies or Production authority changed.
