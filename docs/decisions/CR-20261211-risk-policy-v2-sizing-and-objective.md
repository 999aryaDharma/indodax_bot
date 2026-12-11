# CR-20261211 — Risk Policy v2: volatility-target sizing, percentage drawdown budget, BTC-relative objective

Date: 2026-12-11. Status: **OWNER DECIDED IN PRINCIPLE; numbers OPEN; not implemented, not reviewed.**
Source: owner decisions 2026-12-11 on the audit flow proposal (`.local-app/audit-2026-12-10/REVISI-ALUR.md`, items 2 and 3; gitignored). Amends [Production Risk Policy v1](../implementation/PRODUCTION-RISK-POLICY-V1.md) §1, §4 and §14 once an implemented and reviewed release carries it. No ADR: this changes policy values inside the existing risk/sizing boundary (ADR-010 candidate-owned sizing within portfolio gates), not a process, interface or source of truth.

## 1. Decisions (owner, 2026-12-11)

1. **Objective.** The 5% net per calendar month target (§14) is replaced by: *follow BTC upside, lose less in crashes*. It is a reporting objective, never a sizing input, and no objective forces an entry.
2. **Sizing.** The IDR 4,000 maximum modeled risk per trade (§1) is replaced by volatility-target sizing inside a percentage drawdown budget: exposure is reduced progressively from −10% drawdown to −25%, and the book is flat at −25%.
3. **Vol target number: NOT decided (OPEN).**

## 2. Proposed contract (PROPOSED, for review)

- Target weight while a candidate is long = `min(cap, target_annual_vol / realized_annual_vol) × dd_scaler`; unknown volatility (warmup, hole) gives no entry, never a default. Research already has the pure function: `src/indodax_lab/pipelines/vol_target.py` (ddof 0, √365, rebalance band).
- `dd_scaler` = 1 above −10% drawdown, 0 at or below −25%, linear in between (shape PROPOSED; "progressively" is the owner's word). Drawdown is measured on the bot pool's flow-adjusted peak equity, the same basis as v1 §3/§4.
- The scaler only reduces exposure. Risk-reducing exits are never blocked by it.
- The same sizing code runs in backtest, shadow and Production (RUNTIME-PARITY); a backtest-only sizing is not evidence.

## 3. Evidence for the OPEN vol target

- Pre-registered regime-switch test (`docs/research/regime-switch-oos-2026-12.md`, commit `5a24a6a`) fixes a 40%/year target with a 30-day window and a 20% no-trade band. In-sample Indodax BTC/IDR 2021–2026: max drawdown 25.1% vs 73.8% buy-and-hold. The 2014–2020 OOS run is **NOT RUN** (external data not fetched), so 40% is an input, not a validated number.
- Audit 2026-12-10: vol-target sizing ≈ +0.4 Sharpe on BTC (Research estimate, not forward evidence).
- Known mismatches to settle with the number: the pre-registration uses ddof 1, `pipelines/vol_target.py` uses ddof 0; the pre-registration rebalances on an absolute band (|w* − w| > 0.20), `vol_target.py` (`rebalanced_weight`) on a relative one (|w* − w| > band × current weight).

## 4. What stays in force

All v1 numbers (IDR 4,000/trade, 10,000 open/pending, 8,000 cluster, 15,000 daily brake, IDR 100,000 absolute drawdown, one position per pair, ≤2 pair slots, ≤25% per pair, ≤50% deployed) remain binding until a release implementing v2 is reviewed and deployed. Nothing in this CR changes current runtime behaviour.

## 5. OPEN (owner/review)

1. Vol target value, window, ddof, rebalance band (absolute as pre-registered vs relative as in `vol_target.py`).
2. Does −25% (IDR 125,000 on the IDR 500,000 pool) replace the v1 IDR 100,000 floor (≈ −20%), or does the stricter of the two keep binding?
3. After flat at −25%: latch with a separately approved new risk period (as v1 §4), or automatic re-risk as drawdown recovers?
4. Do the 25%-per-pair / 50%-deployed caps and the IDR 10,000/8,000 risk ceilings stay alongside vol targeting? (The pre-registered rule allows up to 100% in BTC.)
5. Does v2 sizing apply to the current 1h Main agents (stop-based sizing today) or only to daily candidates?
6. Objective reporting: benchmark series (BTC/IDR hold, net of buy cost), upside/downside capture and drawdown-ratio definitions.

## 6. Impact

`risk/` sizing and drawdown state, `runtime/research_risk.py` parity, `portfolio/constructor.py` target weights, reporting (BTC benchmark), console Risk page. Requires tests first, the affected-subsystem gate (risk is a shared contract) and independent review.
