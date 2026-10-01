# APP-09 — Causal dataset reader

## Metadata

Status: DONE
Owner: /root/app09_causal_dataset | Reviewer: /root/app09_independent_review | Branch: feat/app-09-causal-dataset
Domain: local-application | Tier: CORE | Priority: P1 | Type: corrective

## Goal

Preserve actual source-event identity and UTC availability in collected bytes and decode verified canonical candles for later experiment composition.

## Why This Sprint Exists

SelectableCollector drops availability/source/ingestion/quality and writes empty event IDs because CandleRecord lacks source_event_id. APP08 persists bytes but no canonical candle decoder exists. Concrete integration defect; do not rebuild DONE collection.

## Depends On

- APP-08 — Verified durable dataset partitions
- DATA-07 — Selectable public collection and coverage workflow

## Unlocks

No mandatory dependent sprint.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/production/research-workbench/DOMAIN-AND-LIFECYCLE.md`
- `docs/implementation/CONTRACTS.md`
- `docs/decisions/CR-20260930-local-application-completion.md`
- `docs/sprints/handoffs/APP-08-HANDOFF.md`

## Current Context

Reuse ParseBatch.items/ParsedCandle, CandleRecord, DatasetRegistry.read_partitions and exact DatasetManifest. JSON/Pydantic only; no new registry/engine/dependency.

## In Scope

Expand NEW collector array rows with encoding=selectable-candle-v2 and full candle model_dump(mode=json) from actual ParsedCandle. Retain old event/open/close/o/h/l/c/v keys; event must use actual ParsedCandle.source_event_id. Add read_dataset_candles(registry,ref)->tuple[ParsedCandle,...] in data/dataset_candles.py, verified dataset/partition lineage in metadata. Validate everything before any return.

## Out of Scope

RuntimePlan compiler/execution, historical availability assumptions, volume/price estimates, regime/features, HTTP/UI/startup, fees, live fetch invocation, credentials/host/deploy. Never replace actual ingestion availability with close time.

## User / Actor Behavior

Read newly collected exact candles after reopen or receive explicit unavailable/quality rejection. Missing v1 evidence never becomes default availability/event identity.

## Functional Requirements

FR-19. Full stored fields and actual event ID survive reopen; strict finite Decimal/UTC/closed-bar/source/quality checks; duplicate-key and conflicting redundant fields reject; manifest count/pair/timeframe/endpoints agree. Byte order is validated, not sorted to conceal defects.

## Domain Rules / Invariants

No fabricated event ID, source, UTC availability, liquidity, regime or quote volume (keep None). Strict positive finite OHLC, nonnegative finite volume, chronology; unique events/increasing non-overlapping bars across partitions. Reject missing legacy evidence, malformed/unknown encodings and incompatible metadata/gaps/quality rather than claim runtime eligibility. Actual retained future ingestion availability stays future; no historical inference assumption is introduced.

## Architecture / Design Contract

Pure decoder over APP08 exact byte verification; reuse existing ParsedCandle/CandleRecord. Do not weaken their global validators. No new locks/stores/daemon or mutable experiment context.

## Planned Files / Artifacts

src/indodax_lab/data/selectable_collection.py; new src/indodax_lab/data/dataset_candles.py; new tests/integration/lab/test_dataset_candles.py; minimal existing collection assertions if needed; APP-09-HANDOFF.md. Worker must not touch DatasetRegistry, runtime, shared contracts/router/startup/manifest.

## Interfaces & Contracts

Additive read_dataset_candles(registry,ref)->tuple[ParsedCandle,...], existing collector return types/old payload keys retained. Stable DatasetQualityError-compatible diagnostic, no raw payload leakage.

## Data / Persistence Impact

Expand-only new payload fields produce normal new immutable content hashes/versions. Never rewrite old objects/catalog or repair silently. Old bytes remain readable metadata, but cannot supply missing v2 evidence to this reader.

## API / External Contract Impact

Additive Python reader, stricter actual readiness proof; no authority/network.

## UI / UX Behavior

No UI or verified/runtime-eligible flag changes.

## Implementation Steps

Baseline then behavior RED lost availability/empty event in actual fake-transport collection (method absence alone insufficient). Minimum writer expansion+decoder; GREEN focused/affected, Ruff/diff, commit/handoff independent review; coordinator shared-interface checkpoint.

## Required Tests

APP-09-AC0: Actual collector source identity and availability survive immutable reopen. Exact collector-derived values/identity/UTC/Decimal/quality survive reopen.
APP-09-AC1: Legacy malformed incorrect or future-to-close altered evidence cannot produce replay records. Malformed/legacy/nonfinite/duplicate/order/overlap/count/pair/timeframe/coverage mismatch rejects all-or-nothing; no future-to-close time alteration.
APP-09-AC2: Legacy immutable bytes and old consumers preserved; new retry does not fetch or mutate. Existing tests remain compatible. Temp data/fake transport only. Reuse APP08 and DATA07 affected tests.

## Failure / Edge Cases

Missing/empty/wrong bytes, invalid digest, corrupt metadata/object, wrong hash count, identity/schema mismatch, orphan and redirected objects reject.

## Security / Privacy / Safety

Configured sandbox root only; reject traversal/symlink-redirection. No live/private state/host/network/pickle/execution/raw rewrites.

## Concurrency / Idempotency

Existing single writer and publication helper; no new locks/multiprocess promise/daemon.

## Performance Constraints

Verify bytes per read, no parser/model dependency; BLAS1 and serialized full suites.

## Observability

Stable integrity/missing errors, no raw payload logs; record Windows directory-fsync limitations.

## Migration / Backward Compatibility

Existing array/keys preserved for legacy readers; full v2 explicitly marked. New reader accepts complete v2 only. No migration/contraction; old/new roots safely coexist. Recollection requires explicitly new version, not same-version overwrite.

## Rollback / Recovery

Select prior compatible code/namespace; retain old and new artifacts. No destructive repair, history rewrite or evidence reclassification.

## Acceptance Criteria

APP-09-AC0–2 actual collector/decoder proof, no market/runtime qualification.

## Definition of Done

Committed scoped handoff, RED/GREEN and affected persistence/security tests, root checkpoint and independent spec/quality PASS. Not whole-app DONE.

## Reviewer Checklist

Full scoped byte/manifest/path/publication/legacy/failure evidence, consolidated blockers once, repo fix-cycle policy.

## Commit Guidance

Isolated worktree, owned paths only; no push/merge/deploy/self-approval.

## Handoff Requirements

Base/source SHA, command exits/skips, persistence proof, compatibility limitations and independent verdict.

## Ready-to-Run Implementation Prompt

Fix lost source-event/availability evidence and decode exact candles; no invented historical availability or downstream execution.
