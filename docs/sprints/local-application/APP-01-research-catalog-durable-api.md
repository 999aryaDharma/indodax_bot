# APP-01 — Research catalog and durable pipeline API

## Metadata

Status: IN_PROGRESS
Owner: /root/app01_research_services | Reviewer: independent reviewer required | Branch: feat/app-01-research-services
Domain: local-application | Tier: CORE | Priority: P1 | Type: integration
Admission requires coordinator manifest entry; READY means local implementation prerequisites, not real-data readiness.

## Goal

Bind Research catalog reads and pipeline drafts to existing durable domain services with truthful identity and validation.

## Why This Sprint Exists

RW8 HTTP interfaces exist, but catalog and draft defaults use in-memory repositories. Local composition needs durable owners, not another persistence layer.

## Depends On

- RW1-01 — Reusable immutable dataset registry; DONE in manifest.
- RW2-01 — Durable versioned strategy registry; DONE in manifest.
- RW2-02 — Model registry and offline training services; DONE in manifest.
- RW2-03 — Typed declarative pipeline composer; DONE in manifest.
- RW8-01 — Research read models and dashboard navigation; DONE in manifest.
- RW8-02 — Workbench form and graph editors; DONE in manifest.

## Unlocks

No mandatory dependent sprint admitted yet. Planned isolated stack composition and canonical Workbench workflows consume this adapter after independent PASS.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/production/main/README.md`
- `docs/production/research-workbench/README.md`
- `docs/production/research-workbench/DOMAIN-AND-LIFECYCLE.md`
- `docs/implementation/CONTRACTS.md`
- `docs/decisions/CR-20260930-local-application-completion.md`
- `docs/superpowers/specs/2026-09-30-local-application-integration-design.md`
- `docs/superpowers/plans/2026-09-30-local-application-completion.md`
- `docs/sprints/handoffs/RW1-01-HANDOFF.md`
- `docs/sprints/handoffs/RW2-01-HANDOFF.md`
- `docs/sprints/handoffs/RW2-02-HANDOFF.md`
- `docs/sprints/handoffs/RW2-03-HANDOFF.md`
- `docs/sprints/handoffs/RW8-01-HANDOFF.md`
- `docs/sprints/handoffs/RW8-02-HANDOFF.md`
- `docs/specs/20-testing-strategy.md`

## Current Context

The 2026-09-30 local completion plan authorizes adapters and tests only. Source inspection shows create_research_app accepts injectable repositories, while PipelineDraftRepository stores drafts in memory. A referenced missing pipeline draft currently falls through to experiment creation. Dependency DONE evidence is historical; no fresh product tests are claimed here.

## In Scope

Explicit service-backed ResearchReadRepository catalog mapping for datasets, strategies, models and pipelines; durable draft adapter; minimum missing public list methods; missing referenced draft refusal. Preserve other existing collection readers.

## Out of Scope

Model execution/training, experiment/candidate engine changes, real job runner integration, mutable lifecycle expansion, Production API, shell/client/System, startup/proxy changes, manifest writes, live keys/account calls/state, host access or deployment.

## User / Actor Behavior

Researchers list and inspect real registry identities and dataset coverage, create/update drafts, and reopen them after service reconstruction. A stale revision or unknown reference reports failure without changing a draft.

## Functional Requirements

FR-19: immutable composable Research registries and exact pipeline validation. FR-22: manifest-backed Research read surfaces, with no direct Production activation. These are the master-spec requirement identities; this slice does not complete all associated workflows.

## Domain Rules / Invariants

Retain actual ArtifactRef IDs/version/hash, draft ID/revision/digest and source status/eligibility. Never fabricate hashes, zero metrics, timestamps, verified state or qualification. Registry observation is not feed freshness. No imports, arbitrary pickle, network fetches or model execution during reads. Research cannot borrow Production owners or credentials.

## Architecture / Design Contract

Reuse DatasetRegistry.get/find, StrategyService metadata/verified publications, ModelRegistry.list_models and PipelineService.create/update/validate plus PipelineDraftStore.get_draft. Expose missing public list operations at their domain owner, never scrape private catalogs/SQLite in web code. Canonical composition explicitly injects durable owners; legacy constructors and existing tests remain compatible. Service validation must resolve exact registry references before mutation.

## Planned Files / Artifacts

Owned: src/indodax_lab/web/research_api.py; new src/indodax_lab/web/research_services.py; minimal public list additions only where absent in src/indodax_lab/data/dataset_registry.py, src/indodax_lab/strategies/store.py, src/indodax_lab/pipelines/registry.py; tests/integration/lab/test_local_research_services.py; tests/unit/lab/web/test_research_services.py; docs/sprints/handoffs/APP-01-HANDOFF.md. Any broader ownership change requires coordinator agreement before editing.

## Interfaces & Contracts

Retain direct /research/{collection}, /research/{collection}/{item_id}, /research/coverage/{dataset_id} routes and existing draft endpoints. Collection success remains {status, data: {collection, items, next_cursor, total_count}}; detail/coverage/draft success remains {status, data}. Draft records retain draft_id, revision, digest and manifest. Preserve HTTP 404 for missing draft and 409 STALE_DRAFT_REVISION. A supplied nonexistent pipeline_draft_id must return 404 before any experiment creation, including when other payload fields exist. Stable unavailable/validation errors must not expose raw exception secrets.

## Data / Persistence Impact

No new schema, duplicate store or migration. Existing domain services own transactions, canonical hashes and durability. Tests use temporary Research roots only. Reopening existing stores must retain revisions and manifests.

## API / External Contract Impact

Additive adapter injections retain compatibility. Invalid registry/hash references fail through domain validation. Unconfigured or throwing sources remain unavailable; configured empty sources may report genuine empty collections. Frontend /api/v1/research proxy composition belongs to a later sprint.

## UI / UX Behavior

No frontend edits. Return sufficient domain evidence for clients to distinguish registered, verified, compatible and runtime-eligible states without qualification inference.

## Implementation Steps

Read public owners/callers; write targeted behavior RED; implement minimum adapters/list methods and missing-draft refusal; GREEN; affected registry/pipeline/RW8 checks; self-review, owned commit and handoff; independent comprehensive review before coordinator marks DONE.

## Required Tests

Planned mappings, not execution evidence:

- APP-01-AC0: Service-backed catalogs preserve actual identities and eligibility without execution or network fetches — test_service_catalog_identity_and_no_execution in tests/unit/lab/web/test_research_services.py.
- APP-01-AC1: Dataset detail and coverage preserve quality lineage and distinguish absent or failed sources from empty data — test_dataset_detail_coverage_and_source_failure in tests/integration/lab/test_local_research_services.py.
- APP-01-AC2: Durable draft create update and reopen retain exact revision digest and manifest — test_pipeline_draft_survives_reopen in tests/integration/lab/test_local_research_services.py.
- APP-01-AC3: Stale revisions and unknown or mismatched registry refs cannot mutate durable drafts — test_pipeline_invalid_refs_and_stale_revision_are_atomic in tests/integration/lab/test_local_research_services.py.
- APP-01-AC4: Missing referenced draft returns 404 before experiment creation — test_missing_pipeline_draft_refuses_experiment_creation in tests/integration/lab/test_local_research_services.py.
- APP-01-AC5: Existing Research envelopes constructors and bounded stable pagination remain compatible — test_research_adapter_legacy_contract_and_pagination in tests/unit/lab/web/test_research_services.py.

Run focused files, affected existing RW8/pipeline/registry tests, Ruff and diff-check. Public interface changes require the repository gate under AGENTS.md and testing strategy. Record exact commands, source SHA, exits and every skip.

## Failure / Edge Cases

Corrupt/missing artifacts, unknown hashes, invalid graph ports/cycles, mismatched versions, duplicate IDs, stale concurrent editors, failed source callbacks and invalid cursor/limit remain explicit. No default dataset/pipeline may replace an invalid reference.

## Security / Privacy / Safety

No Production financial readers, credentials, order calls, live databases or ASUS changes. Use fake network and temporary stores. Validate bounded payloads using existing declarative parsers; redact errors.

## Concurrency / Idempotency

Reuse durable expected_revision compare-and-update semantics. Failed validation and stale writes leave original bytes/revision unchanged. Catalog reads do not acquire execution authority or publish artifacts.

## Performance Constraints

Existing collection limit 1–500 and stable cursor ordering remain bounded. No heavy loading, background workers, new dependencies or per-item network queries.

## Observability

Stable reason codes and actual source identity/revision where supported. No market observation time inferred from HTTP response time.

## Migration / Backward Compatibility

Keep existing create_research_app and repository consumers usable; durable canonical wiring is explicit. No change to published immutable bytes or default legacy test semantics beyond missing-draft defect correction.

## Rollback / Recovery

Revert owned adapter commit; existing domain stores remain authoritative and intact. Omitted sources return explicit unavailable rather than synthetic data. Never rewrite runtime state for rollback tests.

## Acceptance Criteria

APP-01-AC0 through APP-01-AC5 require the exact behaviors and planned tests listed in Required Tests. No pass is claimed until those tests execute on the delivered SHA.

## Definition of Done

Committed owned paths, handoff with RED/GREEN and required gates, independent exact-SHA PASS and coordinator manifest update. Local DONE does not qualify real data, host capacity, provider licenses/costs or Production operation.

## Reviewer Checklist

Inspect full scoped diff, service identity/transaction contracts and all acceptance mappings in one comprehensive pass. Confirm no private-store scraping, fake execution, fabricated evidence or authority crossing. Consolidate all blockers; follow one batch fix cycle and delta review policy.

## Commit Guidance

Use isolated assigned worktree; stage only owned paths. Suggested subject: feat(app-01): bind research reads and drafts to durable services. No push, merge or deploy.

## Handoff Requirements

Exact SHA, actual paths, commands/exits, RED/GREEN, skips/environment, source mapping, deviations, independent reviewer/verdict and remaining external gates. Clearly defer experiment execution and stack integration.

## Ready-to-Run Implementation Prompt

Implement APP-01 in its isolated worktree using existing durable services, exact registry identities and fake/temp tests. Preserve legacy contracts, reject missing draft references before creation, and return explicit unavailable sources. Touch only owned paths; submit committed SHA and handoff for independent review.
