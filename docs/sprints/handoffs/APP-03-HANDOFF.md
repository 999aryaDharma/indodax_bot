# APP-03 handoff

Status: DELTA_REVIEW pending after one batched fix cycle. Current source: `57cf67f73a9e5c1df40fa989876a93a0be4cc82a`; prior source `1dfa9ad6b196018a59b9e902b061bfb066c7227b`; initial source `670c4e87042afbd4dab21f88a83176593a6679e7`. Base `0fe5ea212bf3c4f5939966ff159591c11b208485`; coordinator-only dependency commit `33c16e6fc3691f8744f628b7fdb91d7e5ebe438a` is also on this branch. No merge, push, deployment or live access occurred.

## Integration contract

`create_system_app(readers=None, *, secrets=())` exports six GET-only routes under `/api/v1/system`: overview, market-data, infrastructure, logs, audit and settings. Import the factory from `indodax_lab.web.system_api`; no startup integration is included. `SystemReadPage({page})` and `getSystemRead(page, query, signal)` expose matching frontend routes and abortable reads.

The shared ApiEnvelope contains `{page, process, sources}`. Its provenance is `local.system-api`; its revision identifies this app instance only. Process is null except overview/infrastructure, where `{scope: "local-api-process", pid, python_version, uptime_seconds}` describes this local API instance (elapsed monotonic time since factory creation, not OS process age). No host readiness is inferred.

Explicit reader keys: `production.market-data`, `research.market-data`, `local.infrastructure`, `local.logs`, `local.audit`, `local.settings`. Callbacks return `SourceSnapshot(source, revision, observed_at, items)`. Each detached item is `{id, label, text, detail?}`, strings only. Each source response contains shared ResourceEvidence, items and next_cursor. Observation must be aware, non-future and at most 60 seconds old; output normalizes UTC. Mismatched namespace, malformed, failed, absent and stale sources publish unavailable with no items. Other owners survive independent failures. Local host/backup/clock remain explicitly unconfigured; they have no admitted reader implementation.

Query: limit 1–100 (default 50), decimal cursor 0–10000/max 5 characters, filter max 128 characters. Unknown/duplicate parameters reject 422; no paths are accepted. Owners supply at most 1000 records; each raw string at most 65536 characters. Response strings redact explicit secrets and common credential patterns before truncation to 2048 characters. IDs max 128, duplicate IDs rejected; only `log_level`, `timezone`, `environment`, `api_version` setting IDs survive. Numeric cursor provides bounded detached-page navigation; no cross-read atomicity is promised.

## Verification

Python: Windows, `C:/Users/User/miniconda3/envs/ML/python.exe`; `PYTHONPATH=D:/bot-trading/.worktrees/local-app-system/src`. Fake callbacks only. Node uses coordinator-managed existing node_modules junction/jsdom 27.4.0.

- Initial behavior RED: backend 4 assertion failures against empty factory; client 3 assertion failures against unsupported read stub; DOM pages 3 failures against page-only stub. Missing dependencies/imports were not counted as RED.
- `python -m pytest tests/integration/lab/test_local_system_api.py tests/unit/lab/api/test_common_contracts.py -q -p no:cacheprovider`: exit 0, 9 passed on final source bytes. Existing python_multipart pending deprecation warning remains.
- `npm test -- src/api/system.test.ts src/features/system/ReadPages.test.tsx`: exit 0, 6 passed on final source bytes. Real ReactDOM/act events exercise all pages, loading/unavailable/empty, error/retry/filter/detail, text escaping and late-response fencing; no static markup claims or component mocks.
- `npm run typecheck`, `npm run build`: exit 0 on final implementation. Build uses Vite 7.3.6. Final fixture-only correction was subsequently covered by focused tests.
- `npm test`: exit 0, 35 tests/7 files at initial implementation; subsequent final validation change covered by focused 6 tests. Combined repository backend gate is coordinator-owned and remains pending.
- `rtk ruff check src/indodax_lab/web/system_api.py tests/integration/lab/test_local_system_api.py`, `rtk git diff --check`: exit 0.
- Impeccable context and mechanical detector ran; detector returned no findings. Existing DESIGN.md/tokens and semantic tables are inherited. No shared design files changed.

## Remaining gates

Shell/proxy/startup integration, independent review, full backend/public-contract checkpoint and actual light/dark desktop/mobile browser capture remain pending with coordinator. CSS and DOM semantics are evidence, not screenshot/contrast qualification. Real ASUS/venue/Production/Research feeds, host inventory, clock, backups, authentication and source-owner deployment remain external and unqualified. This factory adds no host/private account/financial DB/order/restart authority.

Owned files: `src/indodax_lab/web/system_api.py`, `tests/integration/lab/test_local_system_api.py`, `frontend/src/api/system.ts`, `frontend/src/api/system.test.ts`, `frontend/src/features/system/ReadPages.tsx`, `frontend/src/features/system/ReadPages.test.tsx`, `frontend/src/features/system/system.css`, this handoff.

## First review — one batched fix cycle

Independent review of `bc45eac558d198b5fb05fb6174ff5c45c019b277` returned CHANGES_REQUESTED with frozen F1–F4. All four are addressed together; delta review remains pending.

- F1: System now delegates all redaction to the central `redact_text` helper. Quoted JSON/Python keys and escaped quoted values, short credentials, Authorization values/schemes and formatter exceptions are redacted before response truncation. `rg` covered every central-helper caller (System, observability formatter, security export) before editing. Root explicitly expanded ownership to `src/indodax_lab/security/redaction.py` and `tests/unit/lab/security/test_redaction.py` for this shared fix.
- F2: each owner observation is checked against a clock captured after the callback. Envelope time is captured after all callbacks; an earlier observation becoming stale during a later read is discarded independently. Deterministic clock regressions cover callback +20ms observation, genuinely future observation and another callback advancing time by 61 seconds. No sleep/timing luck is used.
- F3: returned cursors are honored on all System pages. First-page control works beyond logs/audit; real DOM regression clicks market-data Next/First. Query state and filter draft reset on context/page change.
- F4: same-page data remains visible during pending and failed refresh, labelled Last known/STALE rather than current AVAILABLE/FRESH. Page changes hide the prior page immediately; existing generation/abort fences remain. Actual DOM regression exercises pending refresh, failure and page switch.

Meaningful RED: quoted-key/authorization unit tests, logging caller and System JSON response assertions failed before redaction correction; deterministic +20ms clock regression failed with pre-callback clock and passed with post-callback clock. Two new DOM regressions failed against reviewed pagination/refresh behavior. An additional response-completion stale test demonstrated EMPTY versus required PARTIAL before its fix.

Final delta verification on the fix source bytes:

- Worker: own-worktree `PYTHONPATH`, installed ML Python; `python -m pytest tests/unit/lab/security/test_redaction.py tests/integration/lab/test_local_system_api.py tests/unit/lab/observability/test_observability.py tests/unit/lab/api/test_common_contracts.py -q -p no:cacheprovider --tb=short`: exit 0, 25 passed. Ruff on all four changed Python/test paths and `rtk git diff --check`: exit 0. Existing python_multipart warning remains.
- Coordinator, unchanged frontend delta: `npm test -- src/api/system.test.ts src/features/system/ReadPages.test.tsx --maxWorkers=1`: exit 0, 8 passed. `npm run typecheck`, then `npm run build`: both exit 0 (13.44s build).
- Coordinator, own-worktree `PYTHONPATH`, BLAS threads 1: `python -m pytest tests/unit/lab/security/test_boundary_fail_closed.py -q -p no:cacheprovider --basetemp=D:/bot-trading/.worktrees/local-app-system/.test-tmp-app03-root --tb=short`: exit 0, 11 passed (9.67s).

Worker managed-token Vite spawn EPERM and temp-directory WinError5 are environment failures, not behavioral RED. Coordinator supplied successful focused gates. Heavy full backend/release checks remain serialized and pending; no full-suite PASS is claimed for this fix. Existing integrated visual/external gates remain unchanged.
