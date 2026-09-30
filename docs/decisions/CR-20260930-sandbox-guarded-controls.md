# CR — Correct guarded controls in isolated local sandbox

Status: ACCEPTED scope by explicit owner answer on2026-09-30; corrective sprint admission pending affected-contract analysis.

## Scope and safety

Correct code, UI and tests for existing guarded Production controls only in explicitly labeled isolated sandbox runtime/database. Canonical live Production composition remains read-only. No venue private credentials, real-money orders, live account mutations, ledger/state/ASUS changes, activation, push, merge or deploy. Sandbox receipts must not be presented as live Production actions.

## Defects justifying corrective work

Inventory found frontend guessed operator/revision/proposal/strategy identities, incomplete allocation draft, absent adoption routes, and process-local command receipt/proposal state lost at restart. Existing domain adoption/lifecycle/approval stores are reused rather than replaced.

Additional affected-flow inspection: ProductionCommandStore claims thread-safe but has no lock; route sequence is check/read/mutate/audit/save without a shared transaction. Resume treats absent gate owners as passing and reconciliation unknown attributes default healthy. Allocation propose derives policy figures from constants and accepts client qualification flags. These are concrete acceptance/safety defects, not authority to rebuild DONE features generally.

## Required corrective contract

Trusted server capabilities and actual sandbox source revision/IDs drive UI, never client defaults. Resume fails closed unless required recovery/risk/release/reconciliation evidence is configured, current and valid. Qualification/risk limits come from authoritative injected owners, not client booleans. Persisted proposals, command fingerprint/receipt and state transition obey atomicity, idempotency and revision fencing; audit/storage failure cannot yield an unaudited applied action or duplicate effect on retry/restart. Reuse existing durable owners where their semantics fit; assess any new receipt schema/source-of-truth under ADR before implementation.

Adoption proposal/approval binds exact account snapshot, assignments, expected revision and existing service gates. Only a sandbox snapshot is available to this runtime; synthetic fixtures are labeled, never production.indodax.account evidence. Existing frontend request contracts are reconciled with domain services rather than endpoints accepting unchecked payloads.

## Admission and evidence

Separate backend guarded-contract and UI capability/evidence units with explicit shared-file ownership after read-contract analysis. Tests use fake venue and temporary databases, prove absent/failed/stale gates, unauthorized principal, spoofed qualification, stale revisions, concurrent duplicate requests, conflicting payloads, audit/persistence rollback, restart receipt replay and adoption evidence mismatch. Affected risk/lifecycle/authority/security tests and repository gate required; independent comprehensive PASS, one batch fix/delta review policy.

This approval does not certify any guarded live workflow; live enablement remains outside local completion and requires a separate scope decision and external qualification.
