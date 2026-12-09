# Swing models and the C02 filter, judged on net money (2026-12-09)

Script: `scripts/research_swing_models.py` (rules in its docstring). Full numbers:
`swing-models-2026-12.json`. Fees: the verified taker schedule (`configs/costs/indodax_idr_v1.yaml`).

## Question

Can any model family turn a long-only Indodax spot strategy profitable after fees, if it trades
4h bars (1-day or 3-day holds) instead of 1h, or filters C02's entries with a threshold chosen on
net PnL?

## Design

- Data: Indodax 1h candles, BTC/ETH 2021-01-01..2026-12-08, SOL 2022-01-01..2026-12-08, resampled
  to complete 4h bars (a bucket missing an hour is dropped). 15 causal features (returns 4h..30d,
  ATR, EMA ratios, Bollinger, RSI, volume z, distance from the 7-day high, BTC returns).
- Train: decisions whose exit closes before 2025. Validation: 2025 (early stopping, threshold and
  config choice). Test: 2026, opened once for the chosen config of each family.
- Families: M01 logistic, M02 XGBoost, M03 random forest, M06 isolation-forest anomaly gate, and
  compact D01 MLP / D02 TCN / D03 ResNet-LSTM / D04 iTransformer (same families as the repo's,
  not the repo trainers; a passing family would be retrained with them). 2-8 trials per family,
  3 seeds, median and worst reported.
- PASS: 2026 median and worst seed net return > 0, median above entering at every chance, and at
  least 30 trades. Caveat: the M01 smoke run's 2026 numbers were seen before this note was written;
  the rules in the script were not changed after.

## Result: no family passes; the market fell by half

Buy and hold in 2026: BTC -43.6%, ETH -50.3%, SOL -51.5% (2025: -4.2%, -9.2%, -40.5%).

| Family | BTC median / worst | ETH median / worst | SOL median / worst |
|---|---|---|---|
| M01 logistic | -47.7% / -47.7% | -16.4% / -16.4% | +2.9% / +2.9% (27 trades) |
| M02 XGBoost | -53.3% / -59.8% | -8.8% / -9.2% | -17.5% / -22.7% |
| M03 random forest | -47.9% / -53.0% | -23.6% / -24.9% | -10.2% / -16.6% |
| M06 anomaly | -24.6% / -25.0% | -30.6% / -34.2% | -19.7% / -26.6% |
| D01 MLP | -30.9% / -38.4% | -7.7% / -8.1% | -8.8% / -10.2% |
| D02 TCN | -23.3% / -50.4% | -11.0% / -12.9% | -23.4% / -58.1% |
| D03 ResNet-LSTM | -5.0% / -22.2% | -1.1% / -22.6% | -23.5% / -25.9% |
| D04 iTransformer | -34.3% / -36.9% | -20.7% / -21.0% | -13.7% / -43.0% |

Entering at every chance lost 46-93% in 2026. The models lose less than that and mostly less than
buy and hold, but none makes money, and several had strong 2025 validation (D03 ETH up to +143%)
that did not carry into 2026: the validation-chosen thresholds are not stable across regimes.

C02 meta-label (M05 family, 1h, 24-bar exits): C02 alone lost 58-66% in 2026 with a 17-27% win
rate. The filter cut it to -6..-31% on 9-32 trades. No configuration was positive even on 2025
validation, so there was nothing to carry forward.

## What this means

- Long-only on Indodax spot cannot profit from a falling market; in 2026 the best available
  position was cash. The models' value so far is reducing losses, not producing gains.
- 2026 is now exposed: it cannot be used again to choose a regime filter or a threshold. The next
  honest evidence is forward shadow from 2026-12-09.
- Not done: C06/C07 filters (no vectorized signal replay exists outside C02), longer DL searches
  (the families tried show no stable signal to search around).

## Correction and follow-ups (same day)

The first run's 2026 (and all SOL) candles had a 4-day hole at every month start: history_v2
returns only its latest 650 rows and the backfill asked for whole months. Fixed in the adapter
(`VenueRowCapError`, 500-bar requests), data re-downloaded with no missing hour, every study rerun
with unchanged rules. Corrected numbers are in the JSON files; the table above is the first run.

- Corrected swing study: every family still FAILS (BTC -10..-51%, ETH -7..-39%, SOL -9..-38%
  median). C02 filter: base -61..-72%, filtered -1..-12%, still FAIL.
- Random baseline (`regime-switch-2026-12.json`): random entries with the same trade count and
  hold lose about as much; a model beat random in a median of ~1/3 of draws. The "smaller loss"
  comes from trading less in a falling market, not from choosing better entries.
- With market factors (funding, fear & greed, Indodax premium; `swing-models-factors-2026-12.json`,
  a second look at 2026): no PASS. SOL D03 +17.5% median but -17.4% worst seed on 17 trades: noise.
- Regime switch (runtime rule regime-daily-adx-ema200-v1, fixed in October; hold while `bull`,
  cash otherwise, taker fee per switch), net by year vs buy and hold:

| Pair | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 | Compounded |
|---|---|---|---|---|---|---|---|
| BTC switch / hold | +19 / +64 | 0 / -62 | +81 / +156 | +30 / +130 | -23 / -4 | +11 / -41 | +137% / +110% |
| ETH switch / hold | +40 / +414 | -16 / -65 | +33 / +91 | 0 / +52 | +10 / -9 | -5 / -47 | +64% / +149% |
| SOL switch / hold | | 0 / -94 | +280 / +921 | -23 / +94 | -12 / -33 | +4 / -48 | +168% / -57% |

  It is a risk control, not an edge: it sits out crashes and gives up much of every rally. Applied
  to C02 entries it does not make C02 positive in any year but one (SOL 2023, +3%).
