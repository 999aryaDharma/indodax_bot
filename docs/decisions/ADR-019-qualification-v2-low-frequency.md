# ADR-019 — Qualification v2 for low-frequency (daily) candidates

Status: **PROPOSED** 2026-12-11. Owner approved the direction (decision 4 of 2026-12-11); requires independent review before SOP G3 is amended.
Related: [CR-20261211-qualification-v2](CR-20261211-qualification-v2-daily-candidates.md), `docs/production/main/SOP-AND-GATES.md` G3, [CR-20261022](CR-20261022-manual-approval-live-trading.md), [ADR-018](ADR-018-standing-mandate.md).

## Context

G3 requires ≥90 calendar days AND ≥100 closed forward trades per unchanged candidate. A daily candidate trading ~15 times a year needs about 7 years to reach 100 trades, and 90 days of P&L does not prove an edge either way. The 2026-12 research found one robust daily result (BTC regime switch, `docs/research/regime-switch-oos-2026-12.md`), whose out-of-sample test was pre-registered (commit `5a24a6a`) and is still NOT RUN.

## Options

- A. Keep 100 trades for all candidates: daily candidates can never qualify in a useful time.
- B. Drop the trade count without a replacement: no statistical bar at all.
- C. **Replace the trade count for daily candidates** with statistical evidence fixed in advance plus a forward operations proof (chosen).

## Decision (proposed)

A candidate whose decision bar is 1d or longer qualifies for G3 when all hold:

1. **Unseen-data OOS, pre-registered:** rules, data source, window and acceptance frozen (sha256 of the pre-registration and script) before the data is fetched; the run passes its own acceptance. `NOT_RUN` is not a pass.
2. **Deflated Sharpe > 0** (DSR probability > 0.5) counting every trial tried on any data, via `evaluation/research_stats.selection_statistics` (over `evaluation/statistics.py`).
3. **Random-timing test:** beats ≥90% of random-timing draws (same execution and costs).
4. **≥90 calendar days forward with zero decision mismatch** between the forward run and a replay of the same closed bars by the same plan engine. Any mismatch restarts the count after a fix and a new candidate version.
5. **Implementation shortfall measured** (decision price vs actual or simulated fill, per order) and reported.
6. **Regime coverage:** if no regime flip was observed in the forward window, the candidate may run only at ramp step 1 until a flip is observed (steps build on Risk Policy §13 staged launch; sizes are [CR-20261211-qualification-v2](CR-20261211-qualification-v2-daily-candidates.md) OPEN item 1).

The other G3 minima stay: no unresolved risk breach, no unresolved ledger/reconciliation incident, restart/recovery shown, candidate unchanged. **Intraday candidates keep ≥90 days AND ≥100 closed trades.**

## Why alternatives were rejected

A makes daily candidates unqualifiable; B removes the evidence bar. C keeps a bar but measures what a 15-trade-a-year strategy can actually show.

## Contract implications

SOP G3 gets a daily-candidate branch; the qualification read model needs per-candidate OOS verdict, DSR, random-timing percentile, decision-mismatch count, shortfall series and regime-flip flag. Rank is still not qualification.

## Security/data/compute impacts

OOS data comes from outside Indodax (e.g. Bitstamp, ECB rates): stored with source URL and sha256, parsed as JSON/CSV only, Research only. No Production credential involved.

## Migration and rollback

Additive branch of G3; existing intraday evidence untouched. Rollback = remove the branch; daily candidates fall back to 100 trades.

## Consequences and residual risk

Fewer forward trades back the decision; the bar rests on pre-registration discipline (C4: 2021–2026 Indodax data is already exposed, so OOS must use other history). Known author knowledge of broad BTC history limits how "unseen" 2014–2020 is.

## Acceptance evidence required

Independent review; the ramp-step sizes and shortfall limit decided; a qualification read model test per criterion; no candidate is marked qualified until its OOS verdict is PASS.
