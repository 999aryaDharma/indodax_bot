# Local application completion execution plan

> Execute with parallel isolated workers as explicitly requested by owner. Coordinator owns shared contracts/integration/manifest; each sprint has one independent reviewer. Do not stop after the first wave or declare overall local-ready from a passing slice.

**Goal:** Complete the active local application in LOCAL-APP-COMPLETION, preserving separate Production/Research authority, truthful source evidence, design and user WIP.

**Architecture:** Thin adapters over existing durable services, active React feature pages, distinct same-origin API prefixes proxied to separate local processes. Reuse existing engines/editor contracts, not new persistence or fake runners.

**Tech stack:** Installed Python/FastAPI/Pydantic/SQLite, React/Vite/Vitest/Kumo/Geist. No new dependencies unless existing tools cannot satisfy verified acceptance.

**Spec:** docs/superpowers/specs/2026-09-30-local-application-integration-design.md; accepted CR and frozen system documents.

## Global Constraints

No live keys, real account calls, real-money orders, live ledger/database/runtime, ASUS changes, push, merge or deploy. Production and Research remain separate processes, state, credentials and authority. No fake data/health/authority/qualification. Existing user WIP preserved. DESIGN.md unchanged; dashboard.pen read-only through MCP. Optional models/strategies unactivated. Owner separately approved guarded-control code/UI/tests in sandbox local runtime/database only, not live activation. Owner subsequently permitted public Indodax pair/market reads and isolated existing-strategy shadow testing; these receive bounded admission/provider/resource checks, not private credentials or all-pair activation. Workers never spawn agents or approve themselves. Root alone edits manifest, projections, App/context/global tokens/Vite and cross-service startup integration. Behavior RED/GREEN; independent committed-SHA review before DONE. Repo one comprehensive blocking set and one normal fix cycle override skill multi-round defaults.

## Task 1: APP-01 — Research catalog and durable pipeline API

**Owned files:** src/indodax_lab/web/research_api.py; new src/indodax_lab/web/research_services.py; minimal public list methods only where absent in data/dataset_registry.py, strategies/store.py, pipelines/registry.py; dedicated tests/integration/lab/test_local_research_services.py and tests/unit/lab/web/test_research_services.py; docs/sprints/handoffs/APP-01-HANDOFF.md. Do not edit model/experiment/candidate engines, shared Production API, shell/client/System files or manifest.

**Consumes:** DatasetRegistry.get/find, StrategyService metadata/verified publications, ModelRegistry.list_models, PipelineService create/update/validate and store get_draft; existing Research collection/detail/coverage/draft endpoints.
**Produces:** explicit service-backed ResearchReadRepository/catalog mapping and API-compatible durable draft adapter. Existing constructors/contracts stay compatible for tests/legacy consumers; canonical composition must explicitly inject durable owners. list sources honor actual IDs/refs/status/eligibility; unknown source/error never appears as verified or fabricated zero. Pipeline adapter returns existing draft_id/revision/digest/manifest records from durable service; no second persistence layer. Missing pipeline_draft_id returns404 before experiment creation. Catalog/coverage/detail remain bounded/stable and do not execute models or fetch network.

- [ ] Read actual domain public interfaces and relevant RW1/RW2/RW8 handoffs; preserve previous DONE implementation.
- [ ] RED: service-backed catalog/detail/coverage, durable create/update/reopen, stale revision, unknown registry/hash refs, missing draft refusal; no import/dependency-only RED.
- [ ] Implement minimum adapters and necessary read methods; no private catalog/SQLite scraping from UI layer, no writer credentials, arbitrary code/pickle or fake artifact hashes/qualification.
- [ ] GREEN focused + affected RW8/pipeline/registry tests, Ruff/diff. Record exact source/commands/exits and skips. Commit owned paths only on isolated branch.
- [ ] Write handoff/report and self-review. Independent reviewer must PASS before coordinator marks APP-01 DONE.

## Task 2: APP-02 — Active Research read pages

**Owned files:** new frontend/src/api/research.ts and research.test.ts; new frontend/src/features/research/ReadPages.tsx, ReadPages.test.tsx and scoped CSS if required; docs/sprints/handoffs/APP-02-HANDOFF.md. Do not edit existing App/context/client/types/global tokens/Vite/Production files or detached workbench in this task.

**Consumes:** GET /api/v1/research/{collection}, /{collection}/{id}, /coverage/{dataset_id}; existing Research status/data JSON. Collections: datasets, strategies, models, pipelines, experiments, backtests, candidates, tournament, agents, portfolio-shadow. No query to Production. API integration is later Task4; this task uses actual existing contract-shaped fixtures, visibly test-only.
**Produces:** reusable exported ResearchReadPage({collection}) React component for all listed collection/detail/coverage flows; dedicated abort-aware client with runtime shape validation. IDs are encoded, data from metadata rendered via allowlisted fields, exact hashes/Decimal strings retained, missing metrics explicit. Cursor navigation, selected detail, dataset coverage and retry work; no placeholder ContextPage, fake content or dead action. Workbench editing/experiment mutation/advanced reports are later tasks, not claimed complete here.

- [ ] Use Impeccable and DESIGN.md/current TablePage/evidence primitives; preserve themes/rem typography100%; inspect read-only pen reference through MCP if visual detail needed.
- [ ] RED client behavior and UI state/selection/cursor/generation fencing, invalid/malformed/error/empty/unknown states; tests must execute relevant behavior, not claim click coverage from static markup.
- [ ] Build clean read views with keyboard focus, labels, filters, details/back, source/eligibility evidence and bounded pagination; no new dependencies or global style drift.
- [ ] GREEN focused tests/typecheck/build, self-review and handoff/owned commit; independent PASS. Browser full routing acceptance deferred explicitly to integrated stack, not fabricated.

## Task 3: APP-03 — Local System read vertical slice

**Owned files:** new src/indodax_lab/web/system_api.py; tests/integration/lab/test_local_system_api.py; new frontend/src/api/system.ts and system.test.ts; new frontend/src/features/system/ReadPages.tsx and ReadPages.test.tsx plus scoped CSS if necessary; docs/sprints/handoffs/APP-03-HANDOFF.md. No shared App/context/Vite/global CSS/Production/Research router edits.

**Consumes:** existing API envelope/provenance and evidence vocabulary, explicitly injected owned local read sources only. No Production financial objects/credentials; no arbitrary file paths/host control. Actual local API process diagnostics may use stdlib pid/version/monotonic/UTC; unknown host/feed/backup qualifiers remain UNAVAILABLE.
**Produces:** create_system_app factory, GET-only /api/v1/system overview/market-data/infrastructure/logs/audit/settings reads and SystemReadPage({page}) frontend/client. Sources are distinct local/Production/Research and never borrowed between authorities. Unconfigured readers explicit unavailable, bounded logs/audit with redaction; local process observation proves only that process, not whole-host or venue readiness. Reuse safe local diagnostics/log data mechanisms; no speculative persistence/collector/metrics daemon.

- [ ] RED real local diagnostic scope, absent/throwing/stale sources, wrong namespaces, redaction/bounds and GET-only contract; client/UI loading/empty/unavailable/error/retry/detail behavior.
- [ ] Implement minimal explicit readonly sources and pages using design primitives; no fabricated health/counts/timestamps or platform inference.
- [ ] GREEN focused backend/frontend/typecheck/build/lint/diff; owned commit/handoff; independent PASS. Report which host/feed scenarios are external.

## Task 4: APP-04 — Isolated stack and shell integration (after consumed slice code PASS)

Admission correction: Tasks1–3 explicitly defer whole-stack browser/proxy acceptance here, so requiring their final DONE before this integration creates a circular verification gate. APP-04 depends on the already-DONE shared shell/API contracts; each consumed slice must have independent code PASS before its implementation is copied. No slice is marked DONE early. Cross-stack and repository acceptance close together after integration and review.

**Coordinator-owned:** frontend/src/app/App.tsx, context.ts, frontend/vite.config.ts; scripts/dev_research_server.py, scripts/dev_system_server.py and local run docs/tests. Preserve user WIP in these paths. Keep Production preview read-only and separate. Proxy API prefixes only, not /research browser URLs. Stitch reviewed feature components, direct routes/nav/back/forward, meaningful run scripts/ports and local user checklist. Test processes/state/authority separation, deep links, failed service recovery and route smoke. No fake real-account fixtures.

## Task 5: Research canonical mutable workflows (subplans/admission after Task1)

Reuse durable ExperimentService/job runner/results rather than RUNNING relabel; bind Workbench form/YAML/graph to exact registries and coverage; real create/run/cancel/fail/recover/restart/clone/compare/per-pair results and immutable downloads. Domain report extensions prove exact chronology/costs once; unknown costs remain unknown. No training/sweeps or resource admission without policy. Admit independently reviewable backend/UI units after actual interfaces read; not a placeholder task accepted as DONE.

### Task 5d: APP-08 — Verified dataset byte foundation

**Spec:** docs/sprints/local-application/APP-08-verified-dataset-partitions.md. Corrective admission under accepted CR, unchanged identity/schema/source/authority. Existing goal approval and explicit parallel execution retained; no repeated permission request.

**Files:** DatasetRegistry only; new test_dataset_partition_bytes.py, minimal justified dataset/collector fixture updates; APP08 handoff. Owner app08_dataset_bytes in isolated local-app-dataset-bytes base0561694; root owns shared admission, next composition and release gate.

**Interfaces:** consumes existing publish_immutable_bytes, DatasetManifest/ArtifactRef/catalog. Produces read_partitions(ref: ArtifactRef)->tuple[bytes,...] and actual-byte validate, existing return/error types. root/partitions/<sha256>.bin; bytes before catalog, no clobber/shared-content deletion, no automatic repair/refetch. Historical metadata remains visible but missing objects cannot pass readiness.

- [ ] RED: reopen loses supplied bytes; metadata-only validate falsely passes; missing/mismatched bytes and interrupted publication cannot authorize dataset readiness.
- [ ] Implement minimal persistence/verified reader using existing helper and existing single writer. Verify exact manifest ref/hash/schema, hash-count alignment, every object byte hash and safe nonredirected path.
- [ ] GREEN: targeted new test plus dataset registry versions, selectable collector and Research read-adapter suites; ML Python BLAS1. Cover extension parent preservation, object/catalog failure retry, orphan reuse, missing/corrupt/false hash and symlink escape; explicitly report platform skip.
- [ ] Ruff owned paths and git diff --check exit0; commit scoped source/handoff and independent comprehensive spec/quality review. Root full checkpoint later, no premature DONE.

### Task 5e: APP-09 — Causal dataset reader

Spec `docs/sprints/local-application/APP-09-causal-dataset-reader.md`; APP08/DATA07 DONE. Owner `/root/app09_causal_dataset`, isolated local-app-causal-dataset base `d2b2f25`; exclusive collector/newdecoder/newtests; root owns shared runtime/contracts/manifest. Expand-only new rows retain complete actual candles and source-event identity, preserving old array keys and immutable bytes. Strict all-or-nothing decoder; missing legacy availability unavailable, no fake close-time availability/quote volume/regime. Behavior RED lost evidence, focused/affected GREEN and independent committed review; no execution/qualification claim. Migration skill requires compatibility/preservation evidence, no destructive contraction.

## Task 6: Candidate / paper / promotion request application flows

Reuse immutable candidate registry, AgentFactory, TournamentService, PortfolioShadow and promotion-request services. Expose package/inspect/request and isolated research lifecycle under existing authority. Truthful cohort/Top10/exclusions/age/trades/qualification, isolated wallets versus shared portfolio, details/incidents/lag. Never activate Production or infer qualification from rank. Subplan/spec/DAG per independent unit before code; no duplicate fake store.

## Task 7: Production details, System sources and separately authorized controls

Complete bounded fill/order trace, reconciliation deltas, risk-policy units, release candidate/gate details, audit history, approval/incident inspection using authoritative read contracts. Operations hides ungranted controls and never guesses role/revision/IDs. Guarded actions/adoption/durable receipts have explicit owner approval for sandbox code/UI/tests only; admit a separate scoped sprint and preserve canonical live activation prohibition. Real host/data/security/backup qualification remains external. QuantOps transport has separate required CR.

## Task 8: Whole-local-app acceptance checkpoint

Exercise LOCAL-APP-COMPLETION smoke matrix, actual interactive E2E, all active routes and cross-feature lifecycle/restart/error scenarios; full safe suite/type/lint/build; explicit platform skips. One independent final comprehensive review on integrated scoped committed changes, then one batch of blockers and delta review. Update all relevant manifest/handoffs/projections only from proof. Publish local run guide/user checklist and separate external gates. Do not complete overall goal if required local rows remain open.
