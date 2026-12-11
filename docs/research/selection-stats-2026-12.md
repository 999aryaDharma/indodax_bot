# Trials counted, DSR/PBO, time-valid fees and the turnover hurdle (2026-12-10)

Audit follow-up (`.local-app/audit-2026-12-10/LAPORAN.md`). Research scripts now report how many
trials were counted and give a deflated Sharpe (DSR) and PBO, or `NOT_ESTIMABLE`, using
`evaluation/statistics.py` unchanged through `evaluation/research_stats.py`. "Deflated Sharpe > 0"
means DSR probability > 0.5.

## What changed in the scripts

- `scripts/research_swing_models.py`: every config x horizon of every family run is a trial, times
  the 8-quantile threshold search, so the count is configs x 8 (seeds are reported as median and
  worst, not chosen). DSR is computed per seed (pairs pooled within a seed, so seeds never add
  observations) on the chosen config's 2025 validation trades; median and worst seed are reported.
  The trial Sharpe (median over seeds), its variance and the PBO matrix (rows = 2025 months,
  columns = all trials; a month with no trade is flat, 0) come from every trial. The report names
  the variance source (`cross_trial:N`, or the statistics.py `FALLBACK_0.5`). trade is flat, 0) come from every trial. C02 meta-label: `trials_counted` = configs x 6 thresholds.
- `scripts/research_regime_switch.py`: N = 21 (runtime rule on 3 pairs + the 16 EMA/ADX settings
  already looked at + C02 with and without the regime). DSR on each pair's daily switch returns;
  PBO over the 3 pairs by half-year (weak: 3 columns).
- Fees: both scripts used today's verified rate for every year. They now use the taker rate in force
  at each trade's entry and exit (`backtest/costs.lookup_cost(..., allow_unverified=True)`); the
  report lists every interval used with its `evidence_verified` flag. All intervals before
  2026-09-21 are **unverified** (12 of 14 used); results before then rest on legacy evidence.
  The C02 meta-label still uses today's round trip for the TAKE/SKIP training label (a modelling
  choice), but money uses the time-valid rates.
- Turnover hurdle (pre-backtest rule, `research_stats.turnover_hurdle`): reject when expected
  round trips a year x 0.632% > 10% a year (the declared plausible gross edge of a long-only spot
  strategy). Printed per family and per C02 year.

## Results of the reruns

`swing-models-dsr-2026-12.json` (tabular families M01/M02/M03/M06 rerun with the new fees and
statistics; DL families not rerun, their earlier FAIL stands; 2026 was already exposed, so this
rerun adds no test evidence, only the statistics):

| Family | Validation trades per seed | DSR probability median / worst seed | Deflated Sharpe > 0 | Hurdle (round trips/yr x 0.632%) |
|---|---|---|---|---|
| M01 logistic | 130 (deterministic, 1 seed) | 0.028 / 0.028 | no | 27% -> REJECT_TURNOVER |
| M02 XGBoost | 143-152 | 0.042 / 0.005 | no | 31% -> REJECT_TURNOVER |
| M03 random forest | 120-126 | 0.18 / 0.10 | no | 26% -> REJECT_TURNOVER |
| M06 anomaly | 100-116 | 0.0002 / 0.0002 | no | 22% -> REJECT_TURNOVER |

Trials counted 176 (22 configs x 8 thresholds); PBO 0.75. Every family still FAILS on 2026, and
C02 meta-label still FAILS (base -62..-72%, filtered -1..-12%). C02 alone: ~210 round trips a
year, hurdle 133% a year -> REJECT_TURNOVER before any backtest.

`regime-switch-2026-12-v2.json` (switch with time-valid fees, N = 21): DSR probability BTC 0.82,
ETH 0.64, SOL 0.81 (all > 0.5), PBO 0.60 over 3 pairs. Caveat: the trial Sharpe variance comes
from only 3 series, and the 16 settings' series are not in this script, so this DSR is optimistic.
The pre-registered OOS test (`regime-switch-oos-2026-12.md`) is the real check; it has not run yet
(data download blocked in this session).

Historical replay (Workbench experiments) now fills at the next bar's open instead of the signal
bar's close (`evaluation/replay_venue.py`); run evidence digests from before 2026-12-10 are not
comparable with new runs.
