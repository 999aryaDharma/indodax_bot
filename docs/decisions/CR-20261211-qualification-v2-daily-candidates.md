# CR-20261211 — Qualification v2 for daily candidates

Date: 2026-12-11. Status: **PROPOSED** (owner approved the direction 2026-12-11; independent review required before SOP G3 changes). Design: [ADR-019](ADR-019-qualification-v2-low-frequency.md).

## Change

For candidates with a 1d (or longer) decision bar, replace "≥100 closed forward trades" in G3 with: pre-registered unseen-data OOS, DSR > 0, ≥90% vs random timing, ≥90 days forward with zero decision mismatch vs replay, implementation shortfall measured, regime coverage (ramp step 1 until a regime flip is observed). Intraday candidates keep 90 days AND 100 trades.

## Existing inputs

- Pre-registered OOS: `docs/research/regime-switch-oos-2026-12.md` (commit `5a24a6a`, Amendment 1, frozen hashes). Verdict today: `NOT_RUN:EXTERNAL_DATA_NOT_FETCHED`; in-sample numbers are reference only.
- Statistics: `src/indodax_lab/evaluation/research_stats.py` (DSR/PBO, turnover hurdle).
- Forward shadow agents and Portfolio Shadow exist; a forward run of the *same plan engine* with a replay comparator does not.

## What does not change

G3 thresholds for intraday candidates; all other G3 minima; G6/G7; CR-20261022 (MANUAL_APPROVAL waiver). No candidate qualifies by this CR.

## OPEN

1. Ramp step sizes (step 1 and later) and who approves each step.
2. Shortfall: reported only, or a limit that blocks qualification.
3. Regime-flip definition for coverage (which regime rule, how many flips).
4. Classification rule for "daily candidate" when a candidate mixes timeframes.

## Impact

SOP G3 text (after acceptance), `evaluation/` qualification producers, a forward-vs-replay decision comparator, console Qualification page, readiness sign-off journal.
