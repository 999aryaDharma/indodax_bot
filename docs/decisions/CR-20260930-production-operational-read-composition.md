# CR-20260930 — Production operational read composition

Status: ACCEPTED by the owner on 2026-09-30 ("Aku setujui semuanya"). Not deployment authorization.

## Request and current evidence

The owner requested a readable dashboard at browser zoom 100% and backend integration toward production readiness. The local UI now consumes one validated `/api/v1/production/snapshot`; its preview does not fabricate financial or qualification evidence. See `docs/sprints/handoffs/UI-REDESIGN-HANDOFF.md` for scoped tests and review. This does not finish operational integration.

Current inspected repository facts:

- `src/indodax_lab/runtimes/production/control_plane.py` composes the Indodax view-only account provider and allow-listed Tailscale identity, but injects no mode store, execution store or risk engine.
- `src/indodax_lab/api/app.py` already supports explicitly injected Production-owned services. Reuse that composition surface rather than introduce another trading authority.
- `src/indodax_lab/api/services/production_read.py` reports reconciliation, release, fills and audit as unavailable; equity history and several dashboard metrics have no authoritative read contract.
- `ExecutionStateStore.__init__` initializes database/WAL state. `DurableModeStore` has RECOVERY startup semantics. Neither is an appropriate sidecar reader to instantiate against live files merely to populate the dashboard.
- `deploy/ibs.service` points to the legacy `src/main.py` entrypoint. This is a repository template, not evidence of what currently runs on ASUS. Canonical code must not import legacy flat modules; the architecture test enforces that boundary.
- ADR-012 records a target storage layout, explicitly not a command to move existing state. No live path, credential, database or host configuration was inspected.
- Manifest API-07/UI-09 are DONE, QA-03 is REVIEW, and PM-06 is PLANNED. No status change is made by this proposal.

## Proposed scope

Integrate the dashboard with explicitly identified Production-owned operational read sources. Preserve the existing single-snapshot API, Decimal strings, UTC timestamps, resource provenance and fail-closed capability policy.

First establish the actual runtime ownership contract: identify the owning entrypoint and approved service/export sources for mode, OMS, risk, reconciliation, release and audit. Do not infer deployed ownership from legacy service templates or target paths. Existing in-process service injection is the first reuse option; if a separate-process reader is required, approve its publication/read contract before implementation.

Each source must specify namespace, revision, source observation time, freshness policy, financial authority and unavailable/corrupt behavior. An API response timestamp cannot substitute for the time of the underlying observation. Positions and account equity must not gain financial authority merely because a database exists. Explicitly absent history remains absent until its backend contract is implemented and qualified.

## Impact and boundaries

Affected implementation surfaces would be the Production runtime composition, existing read service/contracts, their focused integration tests, and the dashboard client only where a reviewed contract requires it. Exact paths and sprint admission follow owner acceptance; this document does not claim a READY sprint or authorize editing locked PM-06 scope.

No live host changes, database migrations, writer-store startup, credential inspection, venue writes, guarded-command activation, Research authority reuse, merge/push or deployment are included. Production remains the sole owner of orders, ledger, risk and reconciliation. A host cutover or storage migration requires a separate scope and rollback evidence.

## Required acceptance evidence

- Fake Production sources feed one snapshot with exact Decimal values and traceable source revisions/times; missing sources remain unavailable.
- Anonymous, spoofed and Research identities cannot obtain Production data or controls. Read composition exposes no writer capability.
- Read startup and repeated reads cannot create a database, change journal/WAL configuration, reset execution mode/risk state or mutate financial state.
- Corrupt, mismatched, stale and unavailable sources fail closed; refresh cannot relabel old values as current truth.
- Snapshot refresh performs one private account read, not one per UI panel; races and cancellation cannot install obsolete snapshots.
- Independent review and required subsystem gates apply to the exact committed implementation SHA. Local UI review is not release qualification.

External evidence remains separate: Tailscale Serve identity and exclusive proxy reachability; Production/Research isolation on ASUS; measured mixed-load/24-hour soak, unattended incident/recovery evidence and the remaining release gates. A night of local development cannot substitute for those artifacts or the candidate 90-day AND 100-closed-forward-trade gate where applicable.

## Owner acceptance and remaining configuration

The owner accepted this read-only integration scope. Implementation may proceed in the repository under the boundaries above. Actual deployed runtime/endpoint or approved source mapping must still be identified before connecting a live environment; no API keys are requested. Acceptance does not assert deployment identity or satisfy external host/release gates. Full Production readiness remains unproven until integration and the required evidence are verified.
