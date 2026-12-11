# ADR-018 — Standing mandate: a signed limit envelope for daily plans

Status: **PROPOSED** 2026-12-11. Owner approved the direction (decision 3 of 2026-12-11); requires independent review and SOP G6/G7 evidence before any money moves under it.
Related: [CR-20261211-standing-mandate](CR-20261211-standing-mandate.md), [ADR-010](ADR-010-multi-strategy-production-and-guarded-controls.md), [CR-20261022](CR-20261022-manual-approval-live-trading.md), `docs/production/main/SOP-AND-GATES.md` G6/G7. Supersedes nothing until ACCEPTED.

## Context

Today every entry is a per-order proposal (TTL 10 minutes) that the owner must tap; exits run automatically (CR-20261022). The owner is offline 8–12 hours a day, so daily-bar candidates would expire most of their plans. The owner wants to sign limits once and let a daily plan execute inside them. Executing without per-order approval is, in substance, mode `AUTONOMOUS_LIMITED` (G7), not `MANUAL_APPROVAL`.

## Options

- A. Keep per-order approval only. Safe, but daily plans mostly expire.
- B. Longer per-order TTL only. Still one tap per order; does not bound turnover.
- C. **Standing mandate** (chosen): a signed, immutable, narrowing envelope; plan items inside it execute, items outside it need approval.

## Decision (proposed)

1. **Mandate object.** Versioned, immutable, content-hashed; fields: max weight per pair, max daily turnover, price bands (max deviation of an order price from the reference price), max orders per day; bound to a release id and candidate set. Signed by the owner once through the existing command path (request id, reason, expected revision, exact-bytes approval, idempotent receipt; `control/command_store.py`, `control/approval.py`).
2. **Narrowing only.** Validation rejects a mandate any field of which is looser than the central limits of the active release's risk policy. The pre-write gate applies the stricter of mandate and central limit. A mandate never widens anything.
3. **Inside the mandate:** each item of the daily plan executes without per-order approval, still through the full pre-write gate (mode, market, clock, reconciliation, zero UNKNOWN, release, risk).
4. **Outside the mandate:** the item becomes an owner approval with TTL 12 hours; on expiry it is dropped, never executed.
5. **Risk-reducing exits are always pre-approved** (as CR-20261022 already does for exits), subject to no UNKNOWN orders and quantity ≤ venue balance, and to Risk Policy §16/§17: while HALTED by the owner only protective stop-loss exits run.
6. **Lapse.** The mandate lapses (no new plan entries until re-signed) on: drawdown breach (the v1 floor, or the v2 budget once released), a manual kill switch, a release change. Restart enters RECOVERY; the mandate is not a resume, explicit Resume is still required.
7. **Scope.** Only daily-plan candidates run under a mandate. The current 1h agents keep the per-order proposal flow.

## Why alternatives were rejected

A and B do not meet the 8–12 h offline constraint; B also leaves turnover and order count unbounded.

## Contract, security, data impacts

New persisted object (mandate versions + lapse events) in the Production state, single writer (the trader). New plan store and executor (not built: no `1d` interval in `runtimes/production/trader.py`, no `control/daily_plan.py`). Console: show active mandate, lapse reason, plan items inside/outside. No new credential; no withdrawal; Research cannot create or sign a mandate.

## Migration and rollback

Additive. Rollback = revoke the mandate (a lapse event); the trader returns to per-order approval. No old evidence is relabelled.

## Consequences and residual risk

Orders execute while the owner sleeps; losses inside the envelope are not individually approved. Bounded by the mandate, central limits and the drawdown lapse. A defect in validation that lets a mandate widen a limit is Critical.

## Acceptance evidence required

Independent review of this ADR and its implementation; tests: looser-than-central mandate rejected, stricter-of applied, outside item needs approval and expires at 12 h, exits pass when mandate lapsed, lapse on drawdown/kill/release change, restart does not resume; G6 evidence (one candidate, manual micro-live) and G7 qualification of the candidate (G3 or Qualification v2, ADR-019).
