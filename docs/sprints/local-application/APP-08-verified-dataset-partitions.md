# APP-08 — Verified durable dataset partitions

## Metadata

Status: DONE
Owner: /root/app08_dataset_bytes | Reviewer: /root/app08_independent_review | Branch: feat/app-08-dataset-bytes
Domain: local-application | Tier: CORE | Priority: P1 | Type: corrective

## Goal

Persist and reopen exact dataset partition bytes before historical runtime composition.

## Why This Sprint Exists

DatasetRegistry discards supplied bytes and validate compares catalog hashes, not actual bytes. SelectableCollector supplies bytes but reopened experiments cannot retrieve them. Concrete defect in DONE behavior, not a domain rebuild.

## Depends On

- RW1-01 — Reusable immutable dataset registry
- DATA-07 — Selectable public collection and coverage workflow
- APP-01 — Research catalog and durable pipeline API

## Unlocks

APP-09, APP-11

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/production/research-workbench/DOMAIN-AND-LIFECYCLE.md`
- `docs/implementation/CONTRACTS.md`
- `docs/decisions/CR-20260930-local-application-completion.md`

## Current Context

Reuse DatasetManifest/ArtifactRef/catalog and data.publication.publish_immutable_bytes. No new registry/schema/engine/dependency.

## In Scope

Persist provider bytes; add read_partitions(ref: ArtifactRef)->tuple[bytes,...] in manifest order; validate reopened bytes; temp-store regression tests.

## Out of Scope

HTTP/UI/startup/collector/network/event parsing/runtime/policy/compiler/fees/qualification/migration/live state/host/deploy.

## User / Actor Behavior

Collect once, reopen without refetch, extend preserving parent bytes. Missing legacy bytes are unavailable, never synthesized.

## Functional Requirements

FR-19. New partitions require nonempty bytes of type bytes; declared SHA when present must match, otherwise compute from bytes. Never hash metadata as substitute. Persist bytes before catalog. Verify all partitions before returning any.

## Domain Rules / Invariants

Storage root/partitions/<sha256>.bin, validated lowercase64hex only; never IDs/versions as paths. No clobber, no parent mutations. Missing/corrupt/redirected objects or metadata hash disagreements fail readiness; zero bars reject.

## Architecture / Design Contract

Existing single writer and no-clobber publication helper. Catalog failure may leave reusable orphan immutable objects, not a successful dataset; never delete shared objects. read_partitions verifies requested exact kind/id/version/hash/schema against canonical reconstructed manifest ref, stored hash/count alignment, safe path and actual payload SHA. validate uses this same integrity boundary with existing QualityReport/zero-bar error types.

## Planned Files / Artifacts

src/indodax_lab/data/dataset_registry.py; tests/integration/lab/test_dataset_partition_bytes.py; minimal existing dataset/collector fixture corrections only if fictitious hashes conflict with bytes; APP-08-HANDOFF.md. No shared router/startup/manifest or another owner file.

## Interfaces & Contracts

Add read_partitions(ref: ArtifactRef)->tuple[bytes,...]. Existing method return types/exceptions remain. Return bytes, no executable/deserialized objects.

## Data / Persistence Impact

Objects inside existing root; no manifest/identity/schema/catalog migration. Old metadata stays readable but absent bytes fail readiness. No automatic repair. Metadata-only external partition JSON cannot authorize new publication; record fail-closed compatibility change.

## API / External Contract Impact

Additive Python reader, stricter actual readiness proof; no authority/network.

## UI / UX Behavior

No UI or verified/runtime-eligible flag changes.

## Implementation Steps

Behavior RED: discarded bytes and false metadata-only readiness. Minimal correction, GREEN affected dataset/collector/read-adapter checks, Ruff/diff, committed handoff and independent review; root full checkpoint later.

## Required Tests

APP-08-AC0: Exact partition bytes survive reopen and extension without refetch or parent mutation.
APP-08-AC1: Corrupt missing redirected and false-hash partitions never validate as ready.
APP-08-AC2: Publication failure preserves catalog truth and immutable bytes across retry.
Test bytes/type/hash mismatch before catalog, missing legacy objects, manifest tampering, all-or-nothing reads, symlink escape, conflict/no-clobber, object/catalog failure/retry, identical reuse and parent preservation. Explicit platform skips only.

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

Identity/schema/catalog unchanged. Legacy metadata visible, not ready without bytes; provider/CLI limitations explicit.

## Rollback / Recovery

Bytes before catalog; immutable orphans reusable, shared/parent objects never deleted on catalog rollback.

## Acceptance Criteria

APP-08-AC0–2 actual temp-file proof, not market/runtime qualification.

## Definition of Done

Committed scoped handoff, RED/GREEN and affected persistence/security tests, root checkpoint and independent spec/quality PASS. Not whole-app DONE.

## Reviewer Checklist

Full scoped byte/manifest/path/publication/legacy/failure evidence, consolidated blockers once, repo fix-cycle policy.

## Commit Guidance

Isolated worktree, owned paths only; no push/merge/deploy/self-approval.

## Handoff Requirements

Base/source SHA, command exits/skips, persistence proof, compatibility limitations and independent verdict.

## Ready-to-Run Implementation Prompt

Correct actual storage/proof with existing helpers, no runtime/HTTP or metadata qualification.
