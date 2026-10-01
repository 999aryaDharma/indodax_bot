# CR — Complete active local application integration

Status: ACCEPTED for non-trading local implementation by owner /goal 2026-09-30. Owner separately approved guarded-control code/UI/tests on isolated sandbox runtime/database only. Live Production activation remains prohibited.

## Problem and evidence

LOCAL-APP-COMPLETION inventories real local gaps at 147197f. Active shell has six Research and four System placeholders. Existing domain services and detached editor are not connected; HTTP drafts/experiments are memory-only; missing draft accepted; run only relabels RUNNING; catalog/coverage/pair-batch/details are not fully wired. Production controls show guessed role/revision/IDs and have separate persistence/adoption defects. These justify corrective integration work, not rebuilding DONE domain services.

## Approved scope and impact

Reuse existing canonical services and JSON contracts; complete the active local UI, flows, isolated backend composition and evidence. Begin independently reviewable APP-01 catalog/durable pipeline API, APP-02 Research read UI and APP-03 System local read vertical slice. Later integration/lifecycle/detail units follow the same active goal and actual dependencies; admit before implementation. No DONE claim from placeholders or seeded qualification. Unknown source/time/cost/coverage remains explicit.

## Boundaries / architecture

No frozen authority change: Production app stays read-only; Research API executes only Research-owned domain operations in a separate process/root. Browser /research navigation is distinct from same-origin API /api/v1/research, proxied to isolated Research service. System local service reports only owned local diagnostics/injected source evidence; it never labels unknown ASUS/venue/backup state healthy. No source imports legacy live runtime, no writer credentials or unsafe deserialization.

Use isolated worktrees with exclusive owned paths for parallel workers. Root alone owns shared manifest/projections and shell/runtime integration. No git merge, push or deploy; reviewed local changes integrate only through explicit owned patches, preserving dirty user files.

Owner's subsequent live-data permission adds public, unauthenticated Indodax market/pair reads and existing-strategy shadow trials in isolated local Research state. This does not authorize real-money orders, private keys, modifying the running host, or adopting Research state into Production. Admit the bounded public-data/shadow slice with provider/rate/resource checks before starting long-running work; fetch all listed pairs does not mean concurrently activate all pairs/models. Keep actual source/time/cost eligibility and shadow-versus-live labels explicit.

At owner's request an independent session-bound review is scheduled for 2026-09-30 23:50 WITA (15:50 UTC). It checks remaining manifest entries and available local soak artifacts; no scheduler capability beyond the current session is claimed. Owner's claimed soak deadline is not verified PASS: duration, budgets, failures, isolation and recovery evidence remain required.

## Validation and completion

Behavior RED/GREEN, focused/affected integration gates, exact committed source and independent review; full release checkpoint after integrated flows. Platform skips and governance failures remain visible. Local run/user checklist and route/E2E matrix required. This CR does not certify external qualification or entire application completion.

## ADR assessment

APP-10 admitted under existing explicit sandbox-only guarded-control approval: fix concrete resume/NEW_RISK_PERIOD missing-authority false success. Missing/malformed/stale/UNKNOWN source blocks; no fake HEALTHY report, empty financial inputs, direct allocation bypass or synthetic APPLIED period. Reuse existing lifecycle/control authorities; default local wiring remains disabled. No new authority/schema/live activation/ADR change. Receipt durability, mutation/audit atomicity, adoption and UI binding remain later corrective units.

2026-10-01 corrective Workbench admission: APP-05 active editor and APP-06 thin owning draft operations consume frozen `2026-10-01-workbench-integration-contract.md`. Existing PipelineManifest/ArtifactRef/persistence and Production/Research authority unchanged. Additive validation/YAML/clone/publication endpoints expose already-DONE PipelineService behavior; no execution/training/source-of-truth/budget change. Experiments require a later separately admitted service/composition unit, not fake RUNNING or undocumented hash-only resolution. This is not rebuilding RW8-02 as DONE proof; detached editor fabrication/missing bindings are concrete defects. Root alone owns joint browser/startup integration and shared files.

APP-07 separately admits existing ExperimentService queue-only/execution extraction, immutable manifest-bound event injection and validated edit/clone/cancel publication corrections. Concrete defects: synchronous self-claim cannot compose with a preclaimed worker; pair-only global event callback aliases experiment datasets; model_copy updates bypass validation; validation publication lacks state/input fencing. Existing identities/stores/leases/workerLOW budgets retained, no new authority/daemon/engine or policy-byte verification. HTTP/real immutable runtime composition remains a following unit; no ADR identity/schema change is introduced by these additive compatibility seams.

APP-08 admits the concrete missing dataset-byte persistence/integrity defect: existing DatasetRegistry discards supplied partitions and checks metadata only. Reuse existing immutable publication helper and registry root; add a verified byte reader and strengthen readiness. Identity/schema/catalog remain unchanged; no new source-of-truth, scheduler, authority or ADR needed. Legacy catalogs remain metadata-readable but cannot qualify absent bytes; no automatic migration/repair. Dedicated isolated owner, no conflicts with APP05/06/07.

APP-09 admits lost collector source-event/availability evidence and absent decoder. Expand newly collected array rows with explicit complete v2 encoding while retaining old keys; existing immutable hashes/objects/catalogs untouched. Decode through APP08 verified bytes and existing CandleRecord/ParsedCandle, reject legacy missing evidence rather than synthesize it. No DatasetManifest schema, source-of-truth, authority, resource or frozen architecture change; normal new artifact bytes use new hashes/versions. No automatic migration/contraction, historical availability assumption, quote-volume estimate or execution qualification. Runtime composition remains a following unit. Migration skill requires explicit old/new reader compatibility and preservation proof.

Existing ADR-009/010/011/012 and frozen process/authority boundaries retained. Existing Research HTTP paths remain compatible; local development proxy uses a non-colliding browser API prefix. Any genuinely new identity/authority, worker resource budget, source-of-truth/schema or deployment change is escalated for a separate impact/ADR before implementation.
