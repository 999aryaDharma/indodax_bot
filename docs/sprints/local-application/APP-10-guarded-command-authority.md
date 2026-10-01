# APP-10 — Guarded command authority

## Metadata

Status: DONE
Owner: /root/app10_guarded_authority | Reviewer: /root/app10_independent_review | Branch: fix/app-10-guarded-authority
Domain: local-application | Tier: CORE | Priority: P0 | Type: corrective

## Goal

Fail closed on missing/malformed Production command authorities in approved local sandbox code/tests only.

## Why This Sprint Exists

Resume silently permits missing recovery/risk/release/reconciliation and clears paused state without a mode transition owner. NEW_RISK_PERIOD approval manufactures HEALTHY reports, empty positions/orders/reservations, hardcoded policy/prior IDs and synthetic period IDs or direct AllocationStore fallback. Concrete safety defects in DONE API04, not authority expansion.

## Depends On

- API-04 — Guarded Production portfolio and lifecycle commands
- PM-09 — Candidate exits and draining strategy replacement

## Unlocks

No mandatory dependent sprint.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/production/main/README.md`
- `docs/decisions/ADR-010-multi-strategy-production-and-guarded-controls.md`
- `docs/implementation/BOT-TRADE-PROGRAM.md`
- `docs/implementation/CONTRACTS.md`
- `docs/sprints/production-main/API-04-guarded-production-portfolio-and-lifecycle-commands.md`
- `docs/decisions/CR-20260930-local-application-completion.md`

## Current Context

Reuse existing canonical mode/risk/release/reconciliation interfaces and LifecycleManager.renew_risk_period guards. Default local wiring remains disabled; no live activation.

Trace-confirmed correction: no public canonical fresh risk/valuation source exists for resume (RiskEngine integrity/kill-switch alone cannot certify floor/daily-risk state; stored risk state lacks freshness, and allocation evaluation mutates state). Resume must return RISK_VALUATION_AUTHORITY_UNAVAILABLE without mutation, not invent a reader or positive authority fixture. Canonical resume source integration is a following active unit. AC2 positive proof covers real-owner renewal and preserved capability/revision/idempotency; this safety slice does not claim usable resume.

## In Scope

Only fail-closed resume and NEW_RISK_PERIOD approval owning router boundaries. Require recognized/callable explicit authorities and actual canonical fresh UTC reconciliation including zero UNKNOWN. Renewal uses actual authoritative positions/orders/reservations and current period/policy through existing owners; if binding is absent return blocked without mutation. Remove fabricated report/empty-state/default/direct-create/synthetic-success fallbacks. Correct affected fake success fixtures with explicit evidence, not weakened tests.

## Out of Scope

UI/adoption endpoints, receipt durability/CAS/audit atomicity redesign, other lifecycle commands, schema/authority/config/runtime changes, live keys/accounts/orders/host/deploy. These remain separately required next units.

## User / Actor Behavior

Approved sandbox operator receives actual owning-service success or specific rejection. Missing state/authority cannot unpause entries, increment revision or create a risk period.

## Functional Requirements

FR-23. APP-10-AC0: Missing malformed stale or UNKNOWN evidence blocks resume without mutation. APP-10-AC1: Renewal cannot bypass owning lifecycle and authoritative state guards. APP-10-AC2: Explicit valid sandbox authorities preserve intended success and existing capability/revision/idempotency contracts.

## Domain Rules / Invariants

Missing does not mean healthy/zero. Ordinary resume never resets peak or creates a period. Renewal preserves prior history and does not resume trading. No fake state or private payload exception leaks. Throwing/malformed authorities reject before irreversible router effects.

## Architecture / Design Contract

Thin router guards reuse existing owners; no duplicate financial policy/store. Recognition must match real public interfaces, not fake-only guesses. Missing canonical wiring blocks honestly until next integration. No new auth bypass/default capabilities.

## Planned Files / Artifacts

src/indodax_lab/api/routers/production_commands.py; new tests/integration/lab/api/test_production_command_missing_authority.py; narrowly corrected existing test_production_commands.py success fixtures; APP-10-HANDOFF.md. No shared contracts/dependencies/app wiring/lifecycle/store/UI/manifest edits.

## Interfaces & Contracts

Existing command URLs/receipt/error structures/capabilities unchanged. Stronger fail-closed unavailable authority rejection. Existing owning lifecycle signature reused; no live adapter instantiation.

## Data / Persistence Impact

Temp DB/in-memory fake state only. No schema or runtime migrations; no actual account source reads. Negative requests preserve current revision/paused state/risk history.

## API / External Contract Impact

Existing authorized command surface only; no new authority. Positive fake fixtures must provide canonical evidence.

## UI / UX Behavior

No UI edits; later UI consumes truthful rejection instead of fake APPLIED.

## Implementation Steps

Inspect all callers/public owner interfaces, baseline focused tests, behavioral RED missing-authority false success, minimum guards/removal of fallbacks, GREEN affected security/API/lifecycle tests, Ruff/diff, commit/handoff independent review.

## Required Tests

APP-10-AC0: Missing malformed stale or UNKNOWN evidence blocks resume without mutation. APP-10-AC1: Renewal cannot bypass owning lifecycle and authoritative state guards. APP-10-AC2: Explicit valid sandbox authorities preserve intended success and existing capability/revision/idempotency contracts. Parameterized missing/throwing/malformed gates, stale/future recon, UNKNOWN with healthy report, no mode mutation owner, allocation-store-only renewal, real residual positions/orders/reservations guard, peak/period/revision unchanged on rejection. Temp/fake only; real owner-positive case where feasible. Full safe checkpoint after reviewed integration.

## Failure / Edge Cases

Absent/malformed/throwing/future/stale authorities and unresolved orders reject; no state default. Existing cached receipt replay semantics do not authorize new mutation.

## Security / Privacy / Safety

Sandbox-only code/tests approved by user; no live keys, private account, host, orders/ledger/runtime DB, deploy or financial UI actions.

## Concurrency / Idempotency

Existing revision/request-ID contracts preserved; store durability/atomic audit are separate scoped defects, not claimed solved here.

## Performance Constraints

Bound HTTP checks existing owners; no scheduler/budget/daemon/dependency.

## Observability

Specific sanitized gate reasons and actual source identity, no fabricated success.

## Migration / Backward Compatibility

No schema migration; old fake permissive fixtures need explicit canonical state to test success. Live activation untouched; read routes unchanged.

## Rollback / Recovery

Never restore permissive authority defaults or unpause by rollback. Preserve existing live/runtime state, blocked responses honest.

## Acceptance Criteria

APP-10-AC0–2 focused/affected behavior proof, independent PASS and coordinator shared safety checkpoint; no live qualification.

## Definition of Done

Committed scoped source/handoff, behavior RED/GREEN, security/failure/affected tests, independent PASS and coordinator checkpoint. No whole-app/live/deploy claim.

## Reviewer Checklist

Full scoped diff and all authority/negative/positive cases, consolidate all Critical/Important together. Repository safety fix-cycle policy.

## Commit Guidance

Isolated worktree, owned paths only; no push/merge/deploy/self-approval.

## Handoff Requirements

Base/source SHA, command exits/skips, persistence proof, compatibility limitations and independent verdict.

## Ready-to-Run Implementation Prompt

Fix missing-authority false success using real owning contracts; sandbox tests only, no new authority or live activation.
