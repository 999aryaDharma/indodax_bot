# Local application completion — owner goal 2026-09-30

## Goal and authority

Complete **all active local application scope**, not just Overview/API-08: pages, navigation, cross-feature flows, backend contracts, state/recovery, behavior/integration/type/lint/build/smoke evidence, independent review, runnable local stack and user checklist. Local-ready is not deploy-ready. Owner explicitly permits parallel agents with exclusive ownership and isolation.

Sources: frozen Production Main and Research Workbench, BOT-TRADE-PROGRAM, current specs and sprint manifest. Manifest is status/DAG authority, not proof that an app flow is integrated. DONE implementations are reused; only concrete defects justify corrective CRs. Historical Task15/35-task WIP and stale projection files are not the missing-code inventory.

Safety: no live keys, real-money orders, live ledger/runtime databases, ASUS changes, push/merge/deploy. Production account authority is never simulated as real. Research remains isolated. Owner separately approved guarded-control fixes and tests only in isolated local sandbox runtime/database, not Production activation. Subsequent live-data permission covers public Indodax pair/market reads and existing-strategy shadow trials in isolated local Research; private account/trading authority is not assumed.

Built-in goal tracker still retains the unfinished BLOCKED prior goal and rejects replacing its objective. Do not falsely complete it to clear the lock. This file records the owner's expanded objective and execution state while repository work continues.

## Evidence reused, not repeated

- API-08: initial code 69b040a, comprehensive review c664822, single F1 fix 147197fb77386ddddaeb3ba63267b714cda8bd69, independent delta PASS. Owner API/architecture 70 pass; independent delta 31 pass. Current full-release rerun remains a later integration checkpoint.
- Full offline repository before F1: 2001 pass, 2 explicit Windows environment skips (Linux /proc memory smoke and symlink permission). No required skip counted as PASS.
- UI worktree: 42 tests, typecheck/build pass; larger typography/light-dark/desktop-mobile captures and prior scoped UI review recorded in UI-REDESIGN-HANDOFF. Interactive whole-app E2E still missing. User WIP preserved, not certified by backend SHA.
- Two independent read-only inventories at 147197f: local_ui_inventory and local_backend_inventory. No live calls or files changed during inventory. Backend in-memory TestClient probes confirmed missing draft accepted, run only relabeled RUNNING, created experiment absent from list, restart lost state, coverage index 404 and missing adoption routes.

## Checklist per page/feature

Legend: I implemented; G concrete local gap; U correctly unavailable because authoritative source is absent; E external/authority gate. Passing narrow tests does not mean complete flow.

| Page / feature | UI | Backend | Integration | Tests still required | Blocker / next smallest work |
|---|---|---|---|---|---|
| Production Overview | I | I/U | I | Browser refresh/navigation/recovery | Actual live owner wiring E; no invented equity/P&L/history |
| Portfolio | I | I/U | I | Currency/authority/empty/browser | Valuation/attribution evidence contract G; live account E |
| Positions | I | I/U | I | Details/order linkage/browser | Strategy attribution/valuation read models G |
| Orders and fills | I/G | I | G fills/detail | Pagination/revision-race/filter/detail | Reuse fills/page; connect immutable order/fill detail |
| Reconciliation | I/G | I/U | I/G | Mismatch detail/stale/investigation | Authoritative delta detail reader G; host truth E |
| Risk | I/G | I/U | I/G | Units/limits/period evidence | Extend actual policy/exposure read contract; never infer healthy |
| Releases | I/G | I/U | I/G | Manifest/hash/qualification detail | Candidate-set/gate evidence views G |
| Audit Trail | I/G | I/U | I/G | Bounded history/filter/correlation | Latest event exists; history reader G |
| Operations | G | opt-in only | G/E | Capabilities/revision/idempotency/receipts | Hardcoded revision=1/operator/proposal/strategy IDs; canonical runtime commands off. Fix gated separately, hide ungranted controls |
| Manual approval / incidents | G | domain services exist | G/E | Evidence-bound workflows | Frozen target; read-only inspection safe, actions separately scoped |
| Research Workbench | G active; detached editor exists | G HTTP adapter | G | Form/YAML/graph, validation, reload/clone | Reuse editor/domain PipelineService; eliminate fake hashes/coverage |
| Datasets / Coverage / collection | G active | I domain/G HTTP | G | Catalog/coverage/immutable IDs/errors | Durable registry/collector adapters; browser coverage index is 404 |
| Strategies / Models | G active | I registries/G HTTP | G | Schema/identity/eligibility/detail | Bind registries, optional models remain disabled without gates |
| Pipelines | G active | I domain/G HTTP | G | Revision conflict/restart/registry checks | Replace memory draft repository with durable service adapter |
| Experiments / independent pair batch | G active | I domain/G HTTP | G | Create/run/cancel/failure/recovery/restart | HTTP currently accepts missing draft and merely sets RUNNING |
| Backtests / reports | G active | I partial domain/G report | G | Exact trades/costs/lineage/results | Existing report says FEES_UNKNOWN; no invented net metrics |
| Candidates / artifacts | G active | I registry/G HTTP | G | Freeze/package/hash/detail/eligibility | Read actual lifecycle; remove default QUALIFIED seeded source |
| Shadow agents / detail | G active | I factory/G adapter | G | Wallet/positions/trades/lag/incidents | Reuse AgentFactory; current fake agent-store interface mismatches |
| Tournament / Top 10 | G active | I service/G adapter | G | Cohort/exclusions/nulls/rank vs qualification | Bind real service, not candidate-ID sort or fabricated scores |
| Portfolio Shadow | G active | I simulator/G adapter | G | Shared capital vs isolated agents | Existing injected service ignored by HTTP repository |
| Promotion requests | G active | I domain/G HTTP | G | Request evidence and refusal gates | Research may request, never activate Production |
| System Market Data / Venue | G | G read contract | G | Namespace/freshness/source isolation | Separate Production/Research evidence; external feed qualification E |
| System Infrastructure | G | I lifecycle/G read surface | G | Local liveness/readiness/unknown host | Local process evidence only; ASUS capacity/backup/drills E |
| System Logs / Audit | G | G bounded read surface | G | Redaction/filters/pagination/recovery | Local owned logs only; never expose keys/arbitrary files |
| System Settings | G | G scoped config read | G | Actual config/no unauthorized edits | Read-only effective nonsecret configuration, no host controls |
| QuantOps MCP | Python dispatchers I | Transport G/E | G | Real transport/capability/firewall | Transport explicitly requires separate CR; not generic fallback |
| All routes / local startup | G | isolated composition G | G | Direct link/nav/back/forward/keyboard/E2E | 19 current routes: 9 Production, 6 Research placeholders, 4 System placeholders; missing target routes above |

Key evidence: frontend/src/app/context.ts:5-21 and App.tsx:64,193; production/pages.tsx:110-136; production/commands.tsx:339,658,667; frontend/api/client.ts:207,300; web/research/src/app.tsx:50,95 and workbench.tsx:100,445,565; src/indodax_lab/web/research_api.py:153,466,520,560,576; domain dataset_registry.py:267, pipelines/registry.py:30, experiment_service.py:264, candidates.py:95, paper/agents.py:112, tournament_service.py:242 and portfolio_shadow.py:261.

## Scope classification

- ACTIVE: frozen Research canonical flow, Production conservative read/control-client contract, current local shell/navigation, operational System evidence surfaces and owner-approved program flows. Existing implementations are reused.
- OPTIONAL/NOT AUTO-ACTIVE: manifest 18 EXTENSION and 12 EXPERIMENTAL entries (105 CORE before new integration admission). DONE optional models/strategies do not authorize scheduler activation, training or portfolio changes. Factors/canonical combined overview route need explicit active source mapping, not restoration merely from old UI plans.
- HISTORICAL: 35-task ordering, Task15 WIP, old current-state audits and roadmap-only IDs absent from current manifest. No invented READY claim.
- EXTERNAL: ASUS/Tailscale/process separation, live read-only account proof, actual costs/provider rules/data coverage, Lenovo ML/DL resource qualification, platform skips, QA-03 mixed-load/24h+ soak/recovery, PM-06 release gates, G3 >=90 days AND >=100 closed trades. No local fixture substitutes for these.
- GOVERNANCE GAP: legacy spec/status/evidence validation failures; some RW8/API04 handoffs use self-review by role rather than independent identity. Record and reconcile evidence; do not invent PASS or reopen/rebuild everything DONE.

## Dependency order and owners

1. Finish API-08 coordinator evidence/status/projections after delta PASS. Root owns shared manifest/docs; backend review is complete, do not repeat it.
2. Admit local application integration CR and independently reviewable units. Freeze Research API namespace to avoid /research browser-route proxy collision. Preserve existing user files and in-progress UI. One owner per shared shell/client and one per Research router.
3. Parallel independent work after contract/ownership freeze: Research catalog/coverage/durable pipeline adapters; frontend read-page/navigation integration; isolated local runtime/System read composition. Workers never edit another owner's files. No multi-writer manifest, API router, shell/client or Vite config.
4. Research durable experiment execution/results and pair-batch flow, then candidates/agents/tournament/portfolio/promotion-request adapters. Dependencies are actual service contracts, not historical task numbering.
5. Complete Production read detail/history and capability-correct Operations presentation. Guarded mutations/adoption/durable command receipts now have separate sandbox-only authorization; admit the corrective unit before code. Public-data/shadow integration uses existing services with bounded provider/resource checks; no live orders.
6. Whole-stack offline user scenarios, restart/recovery, interactive E2E, desktop/mobile light/dark100%, full integration checkpoint, independent PASS, runnable local docs/user checklist and truthful manifest evidence.

## Estimate and update rule

Initial medium-confidence Research-only effort: catalog/pipeline composition 2–5 engineering days, execution/results 2–4, candidate/shadow/tournament/portfolio adapters 2–5, frontend integration 3–7, cross-flow validation 1–3: **10–24 engineering days**, with overlapping work after ownership/contracts freeze. This is not an elapsed agent-session promise. Production/System reader expansion, guarded controls and external qualification are excluded from that range and must be sized from their contracts. Re-estimate after the first two vertical slices using actual RED/GREEN/review progress and discovered integration defects. One-night full-application completion is not supported by current evidence.

## Acceptance ledger

2026-10-01 checkpoint (supersedes initial gaps only where proven): APP01–04 previously independently accepted; APP05–08 now DONE after independent leaf/joint integration PASS at `d2b2f25`. Exact source131 frontend PASS,2163 Python PASS/6 explicit platform skips,typecheck/build PASS,510KB bundle warning. Actual MCP editor save/YAML/409/latest-revision clone/publish/outage/restart/reload/navigation and16px100% light/dark/mobile metrics exercised. Root foundation commit `27d265a`; shared user shell WIP remains preserved. Editor/dispatch/byte foundation only, not whole Research execution.

APP09 IN_PROGRESS: correct collector source-event/availability loss and decode complete verified candle evidence. Dedicated worktree/owner; no runtime changes. Canonical composition still needs exact policy/runtime references and versioned causal C07 regime evidence; numeric features alone cannot be called runnable C07. Guarded-control localization runs independently under existing sandbox-only approval. Candidate/agent/tournament/portfolio/promotion, Production detail/control integration, QuantOps transport and whole-app acceptance remain open.

Planning validator still reports seven legacy DONE-evidence gaps: RW6-01,RW7-02,RW8-01,RW8-02,PM-09,API-04,UI-03. New admission/DAG diagnostics clear; legacy gaps not hidden PASS. Forecast30–60minutes for next decoder/review batch only, not whole application.

- [x] Expanded owner goal recorded; two inventories combined; no completed work repeated.
- [x] API-08 code and fix independent PASS; coordinator records scoped DONE and affected projections, not overall app completion.
- [x] First-wave APP-01/02/03 CR/spec/DAG admission recorded; worktree claims follow. Remaining workflow slices require their own admission before implementation.
- [ ] All active pages wired; no placeholder or dead action masquerades as supported.
- [ ] Research canonical flow and durable restart/recovery exercised.
- [x] Production control authority boundary resolved: sandbox-only fix/test approved; implementation and independent review still pending.
- [ ] Relevant interactive and whole-stack evidence, all skips/failures explained.
- [ ] Independent reviews PASS on committed scoped changes.
- [ ] Local run guide + user test checklist + actual manifest/handoff evidence.
- [ ] Entire agreed local scope complete. Do not mark overall goal complete from a single sprint or suite.
