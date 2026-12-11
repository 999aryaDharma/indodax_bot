# CR-20261211 — Standing mandate for daily plans

Date: 2026-12-11. Status: **PROPOSED** (owner approved the direction 2026-12-11; independent review and G6/G7 evidence required before any money moves under it). Design: [ADR-018](ADR-018-standing-mandate.md).

## Change

The owner signs limits once (max weight per pair, max daily turnover, price bands, max orders per day). Inside the mandate the daily plan executes without per-order approval; outside it, the owner approves with TTL 12 hours; risk-reducing exits are always pre-approved; the mandate lapses on drawdown breach or manual kill (and on a release change: proposed by the author, not an owner decision); the mandate only narrows central limits.

## Classification

Effectively `AUTONOMOUS_LIMITED` (SOP G7). CR-20261022 waived G3 only for `MANUAL_APPROVAL`; it does not cover this. Prerequisites: G6 evidence with one candidate, G7 qualification of every candidate running under the mandate (G3, or Qualification v2 for daily candidates once ADR-019 is accepted).

## Dependencies (not built)

- Daily-plan executor: the trader supports 15m/1h/4h only (`runtimes/production/trader.py` `INTERVALS`); no plan store.
- Risk Policy v2 sizing ([CR-20261211-risk-policy-v2](CR-20261211-risk-policy-v2-sizing-and-objective.md)) for target weights; until then v1 limits.
- Venue execution semantics (J4) for maker-first orders and price bands.

## Not in scope

The current 1h Main agents keep per-order proposals (TTL 10 minutes). The daily decision time is not fixed at 07:05 WIB (owner rejected that proposal 2026-12-11).

## OPEN

1. Mandate values (the owner signs them; no default).
2. Maximum mandate lifetime / periodic re-sign.
3. Reference price and band semantics for price bands.
4. Whether a drawdown de-risk step of Risk Policy v2 (not only a breach) lapses the mandate.
5. Notification of plan items outside the mandate (approvals bot, 12 h TTL vs 8–12 h offline window).

## Impact

`control/` (mandate validation, plan approvals), `runtimes/production/` (plan executor, 1d interval), Production state (mandate + lapse journal), console, tests. Safety-critical: affected-subsystem gate plus independent review.
