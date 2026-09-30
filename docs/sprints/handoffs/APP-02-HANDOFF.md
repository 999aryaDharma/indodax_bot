# APP-02 handoff

Status: implementation committed; independent review pending. Owner `/root/app02_research_ui`.
Base `0fe5ea212bf3c4f5939966ff159591c11b208485`; source `9b5d34929c0561bb79455efa534d82dc06972405`.
Worktree `D:/bot-trading/.worktrees/local-app-ui`, branch `feat/app-02-research-read-pages`.
Coordinator-owned dependency commit `8082ed3defb6c84cba7118704f2ffcc565ee5f8f` adds jsdom 27.4.0; retain it in the review range.

## Delivered

- `frontend/src/api/research.ts` and `research.test.ts`: dedicated GET-only `/api/v1/research/*` client, known collections, URI encoding, bounded 50-item cursors, runtime validation, exact Decimal/hash strings, abort propagation and sanitized failures.
- `frontend/src/features/research/ReadPages.tsx`, `ReadPages.test.tsx`, `ReadPages.css`: exported `ResearchReadPage({collection})`, real selection/back, cursor navigation, current-page filter, retry, coverage and independently fenced collection/detail/coverage reads. All ten collections supported.
- Allowlisted metadata is escaped text. Uncomputed metrics/evidence remain UNKNOWN. Rank differs from qualification; portfolio shadow explicitly describes shared simulated capital.
- Baseline coverage plus additive durable ArtifactRef, actual periods/bar counts/duplicates/gap intervals/quality references are supported. Null exclusions remain unknown. No coverage percentage is invented.
- Existing presentation classes/Kumo/Geist are reused; scoped rem text and theme variables preserve shared ownership. No App/context/client/types/tokens/Vite/Production or dashboard.pen edits.

## Executed evidence

Windows, Node 24.11, installed Vitest 4.1.11, ReactDOM and jsdom 27.4.0; no new test framework.

- Baseline `npm test -- src/api/client.test.ts`: exit 0, 10 tests.
- Client RED `npm test -- src/api/research.test.ts`: exit 1, 20 behavioral failures against inert exported reads (not missing imports/environment).
- UI RED `npm test -- src/features/research/ReadPages.test.tsx`: exit 1, 5 behavioral failures against inert exported component (missing controls/loading/focus).
- Additive coverage RED: exit 1, 1 failed / 20 passed; actual durable coverage rejected before support was added.
- Committed source `9b5d349`: `npm test -- src/api/research.test.ts src/features/research/ReadPages.test.tsx`: exit 0, 28 tests, 2 files, no skips. Actual ReactDOM rendering, button clicks, DOM input events/focus, out-of-order deferred responses and unmount run in jsdom with real Kumo Button imports.
- Committed source `9b5d349`: `npm run typecheck`, `npm run build`, `rtk git diff --check`: exit 0. Production bundle builds; the exported feature is not yet shell-routed, so build does not imply routed browser acceptance.
- Impeccable context loaded DESIGN.md; mechanical detector on scoped component/CSS: exit 0, `[]`. No design-document changes.
- Ordinary sandbox worker spawn initially failed `spawn EPERM`; approved rerun completed. Git index required approved worktree write. No global process was killed.
- At handoff `b16107f`, `C:/Users/User/miniconda3/envs/ML/python.exe docs/quality/validate_planning.py`: exit 1, existing unrelated status/evidence inconsistencies (for example AGENT-01 status mismatch, RW8-01 DONE without evidence). None of those manifest/spec files are owned or changed here; coordinator must reconcile them. Diff-check still passes. Planning validator is not claimed PASS.

## Acceptance mapping and limits

AC0: 21 client tests cover all collections, encoding, malformed payloads, exact evidence, errors and aborts.
AC1–AC4: 7 interactive DOM tests cover loading/empty/unavailable/malformed/404/retry, detail/back/cursors/coverage, collection/detail/coverage races, unmount, precise Decimal/hash evidence, escaped hostile text and allowlisted metadata.
AC5: real focus and accessible labeled controls verified in DOM; scoped font sizes use rem and inherited theme tokens. Rendered desktop/mobile/light/dark screenshots were not captured: the feature has no active shell route in this isolated slice. Coordinator integration must verify rendered themes, mobile layout and direct routes. No screenshot or whole-app acceptance is claimed.

Fixtures are synthetic TEST ONLY, confined to tests, shaped by `research_api.py`, its coverage integration test and immutable ArtifactRef/DatasetPairCoverage contracts. Runtime has no fixture fallback.
No live account, credential, venue, host, order, ledger, runtime database, mutation, push, merge or deployment access occurred.
Independent reviewer/verdict remains pending; coordinator owns manifest status and shell/proxy integration.

## Accepted review fix batch

Comprehensive review requested changes for two Important findings on `f2a1d44`. One fix batch; final fix source `3498ad33265c105a723424d0b2e6ec22f7e84d52` (intermediate `971404e` superseded its coverage encoding after coordinator finalized APP-01 transport).

- F1: finite Decimal syntax accepts decimal exponents/signs without Number conversion; exact strings including `1E-8`, `0E-8` and `1E+9999` remain unchanged. NaN/sNaN/Infinity/malformed exponents are rejected.
- F2: legacy coverage requires `dataset_id === requestedId`. Canonical `artifact@<UTF8 base64url id>@<UTF8 base64url version>@<sha256>` requires valid Dataset ArtifactRef, `dataset_id === ref.id`, kind `dataset`, and exact canonical reconstruction. Wrong ID/version/hash/kind, missing reference, malformed or noncanonical lookup fails closed. DatasetManifest.to_artifact_ref supplies the domain identity; no lookup is interpreted as latest-version authority.
- Regression RED: focused client command exit 1, 7 failed / 27 passed against original blockers. Finalized canonical transport regression then RED exit 1, 1 failed / 33 passed against percent-decoding implementation.
- Final source tree, unchanged when committed as `3498ad3`: `npm test -- src/api/research.test.ts src/features/research/ReadPages.test.tsx`, `npm run typecheck`, `npm run build`, `rtk git diff --check`: all exit 0; 41 tests / 2 files, no skips. Build completed in 16.61s. These checks cover the fix and adjacent read/UI contracts, not a second full audit.
- One intermediate Vite build failed host allocation (`memory allocation of 1689780 bytes failed`, process exit -1073740791); final affected gate retry passes. No unrelated process stopped.
- Minor focus restoration after detail/back remains backlog. Independent delta review pending for the two accepted blockers; no self approval.
