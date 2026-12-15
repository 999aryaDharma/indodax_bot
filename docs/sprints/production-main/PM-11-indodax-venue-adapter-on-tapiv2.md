# PM-11 — Indodax venue adapter on TAPIv2

## Metadata

Status: REVIEW

Priority: P0 | Type: integration | Domain: production-main | Portfolio: CORE

Implementation Owner: agent session (Sonnet implementer, commits 10b58e0, e685172) | Independent Reviewer: agent session (separate Opus reviewer subagent)

Recommended Branch: `dev`

Requirements: FR-23 | Legacy tasks: none

External gates: Real money. Deploy and live smoke need the owner's authorization; the first live order is G6 manual micro-live.

Implemented on dev. A separate Opus reviewer subagent returned CHANGES_REQUIRED on 10b58e0 and PASS on the delta re-review of e685172. That is an agent review, not an external merge review; the owner authorizes merge and deploy.

## Goal

Production reads and writes Indodax with the TAPIv2 keys the venue now issues.

## Why This Sprint Exists

On 2026-12-15 Indodax issued only TAPIv2 keys (HMAC-SHA256 on `https://api.indodax.com`), the owner's legacy `/tapi` keys were deleted, and the live trader had to be stopped. The full rationale, probed wire facts and error table are in `docs/decisions/CR-20261215-indodax-tapi-v2.md`.

## Depends On

- PM-10 — Live trading with manual approval

## Unlocks

None.

## Required Reading

- `AGENTS.md`
- `docs/decisions/CR-20261215-indodax-tapi-v2.md`
- `docs/sprints/handoffs/PM-11-HANDOFF.md`

## Current Context

The legacy adapters (`indodax_readonly.py`, `indodax_trading.py`) stay as the `legacy` option. The live trader on ASUS is stopped until this ships.

## In Scope

A v2 read client and trading venue, an env-selected factory (`INDODAX_API_VERSION`, default `v2`) used at the five composition points, and tests against the live exchange shapes recorded in the CR addendum.

## Out of Scope

MARKET and MOC orders, STP modes, websocket, removing the legacy adapter, any OMS/router/reconciliation logic change, and the scripts in backlog item R8 (`scripts/g5_view_only_smoke.py`, `scripts/dev_server.py`).

## User / Actor Behavior

The owner installs one TAPIv2 key (view + trade, no withdraw) in both credential slots; the trader, console and operator CLIs work with it unchanged.

## Functional Requirements

FR-23: orders reach the venue only through the reviewed adapter, with every uncertain write held as UNKNOWN until reconciled.

## Domain Rules / Invariants

Uncertain write = UNKNOWN, never retried. `-2013` is never proof of absence. Money and quantities are Decimal. No withdraw, capital or fiat capability.

## Architecture / Design Contract

`execution/indodax_v2.py` (read client, factory) and `execution/indodax_v2_trading.py` (venue, a subclass of the legacy venue so the permit and SHADOW `isinstance` gates still apply; every protocol method is overridden). The writer module is imported lazily.

## Planned Files / Artifacts

- `src/indodax_lab/execution/indodax_v2.py`
- `src/indodax_lab/execution/indodax_v2_trading.py`
- `tests/unit/lab/execution/test_indodax_v2.py`
- Factory call sites: `runtimes/production/trader.py`, `runtimes/production/control_plane.py`, `cli/reconcile.py`, `cli/resolve_unknown.py`, `execution/read_only_smoke.py`

## Interfaces & Contracts

Same public surface and return types as `IndodaxReadOnlyClient` and the `TradingVenue` protocol. The canonical venue order id is the numeric `orderId` as a string; full ids are normalized with a symbol-prefix check.

## Data / Persistence Impact

None. The production ledger held zero venue fills at cut-over.

## API / External Contract Impact

The venue contract moves from legacy `/tapi` (SHA512) to TAPIv2 (SHA256, `X-APIKEY`/`Sign`).

## UI / UX Behavior

None.

## Implementation Steps

Tests first, then the read client, the venue, the factory and the call sites; then one review fix cycle (R1–R7).

## Required Tests

| Criterion | Test | Behavior |
|---|---|---|
| PM-11-AC0 | `tests/unit/lab/execution/test_indodax_v2.py` | Write error mapping: uncertain -> UNKNOWN, documented 4xx -> reject, 3xx -> uncertain |
| PM-11-AC1 | `tests/unit/lab/execution/test_indodax_v2.py` | Live-shape order rows parse; OrderRouter cancel and resolve_unknown_order succeed |
| PM-11-AC2 | `tests/unit/lab/execution/test_indodax_v2.py` | Read-only composition loads no writer module |

## Failure / Edge Cases

Timeout, transport error, 5xx, 3xx, non-JSON, a 2xx without `orderId`, error bodies keyed `msg` or `error`, positive error codes, a missing `Date` header, malformed or foreign full ids.

## Security / Privacy / Safety

Secrets are never logged. No redirects are followed on writes. The read-only console still refuses trading credentials.

## Concurrency / Idempotency

`newClientOrderId` = the OMS client order id; a duplicate is rejected by the venue (`-2010`), and a SUBMITTING order is never resubmitted.

## Performance Constraints

One HTTP call per write; venue rate limits are 300/min per endpoint.

## Observability

Every inconclusive lookup logs the venue code and message at WARNING.

## Migration / Backward Compatibility

`INDODAX_API_VERSION=legacy` restores the old adapter.

## Rollback / Recovery

Redeploy the previous image, or set `INDODAX_API_VERSION=legacy` with a legacy key.

## Acceptance Criteria

| Criterion | Behavior |
|---|---|
| PM-11-AC0 | Write error mapping: uncertain -> UNKNOWN, documented 4xx -> reject, 3xx -> uncertain |
| PM-11-AC1 | Live-shape order rows parse; OrderRouter cancel and resolve_unknown_order succeed |
| PM-11-AC2 | Read-only composition loads no writer module |

## Definition of Done

Review PASS (done), the owner authorizes deploy, the read-only smoke on v2 passes on ASUS, and the first live order passes G6.

## Reviewer Checklist

See `docs/sprints/handoffs/PM-11-REVIEW.md`.

## Commit Guidance

Explicit paths only; never `dashboard.pen` or the frontend fixtures.

## Handoff Requirements

`docs/sprints/handoffs/PM-11-HANDOFF.md` with SHAs, commands, exit codes and the fix-cycle map.

## Ready-to-Run Implementation Prompt

Implemented; see the handoff.
