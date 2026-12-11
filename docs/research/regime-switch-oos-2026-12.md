# BTC regime switch, out-of-sample test: pre-registration (2026-12-10)

Status: **PRE-REGISTERED**. This section was written and saved before any 2014–2020 data was
downloaded or any result computed. Results are appended below the line at the end; nothing above
that line may change after results exist. Script: `scripts/research_regime_switch_oos.py`.

## Why

The daily BTC regime switch (hold while the daily trend regime is bull, cash otherwise) is the only
positive result of the 2026-12 studies (`regime-switch-2026-12.json`, `swing-models-2026-12.md`):
robust over 16 EMA/ADX settings on Indodax 2021–2026 and beating random timing, but most of its
excess return comes from one decision (cash through 2022), and every setting was looked at on
that same data. The question here is whether the rule holds on BTC history nobody fitted it on.

Honest limit: the author knows BTC's broad 2014–2020 story (2014 bear, 2017 bubble, 2018 bear,
2020 recovery). "Out of sample" means no parameter, threshold or rule below was chosen on that data.

## Data (fixed before download)

- Primary price: Bitstamp BTC/USD daily OHLC from the public market-data endpoint
  `https://www.bitstamp.net/api/v2/ohlc/btcusd/?step=86400&limit=1000&start=<unix>` (no account,
  no Indodax endpoint). Fallback if unavailable: CryptoDataDownload's Bitstamp daily CSV.
  Requested range 2012-01-01..2020-12-31; 2012–2013 is warmup only and is never scored.
- FX: USD/IDR from ECB reference rates via Frankfurter (`https://api.frankfurter.app`), the source
  the repo's `usd_idr` factor already uses. Business days only; each day uses the latest rate
  published at or before it, at most 4 days old (no backfill, never a future rate).
- Currency of the verdict: **IDR** (BTC/USD x USD/IDR as of each day) if FX covers every evaluation
  day within the 4-day staleness; otherwise **USD**, and the report says so. The other currency
  is reported as information only and cannot change the verdict.
- Files land in `lab-data-external/<source>/` with source URL, sha256 and retrieval date recorded
  in a `SOURCE.json` beside them. Parsed as JSON/CSV only.
- A missing day restarts indicator warmup (as `runtime/regime_source.py` does); the report counts
  missing days.

## Rules (fixed)

- Settings: EMA length in {100, 150, 200, 250} x ADX(14)/100 threshold in {0.00, 0.10, 0.20, 0.25}
  = 16 settings. A setting is "bull" at a daily close when ADX >= threshold and close > EMA, with
  ADX and EMA computed as in `regime_source.py` (`features.technical.adx_di`, Wilder seeded by SMA;
  EMA `adjust=False`, `min_periods = length`). Warmup or non-finite = not bull.
- Signal: s_t = mean of the 16 bull indicators at the close of day t, in [0, 1].
- Sizing: volatility target 40% a year. sigma_t = std (ddof 1) of the last 30 daily close-to-close
  log returns x sqrt(365). Target weight w*_t = s_t x min(1, 0.40 / sigma_t), so at most 100%.
- Execution: decided at the close of day t, executed at the open of day t+1. Holdings are tracked
  in coin units and cash, so weights drift between trades. Trade only when
  |w*_t - w_actual| > 0.20, or when w*_t = 0 and any coin is held (full exit when no setting is
  bull). Trades go all the way to w*_t.
- Costs: 0.632% round trip, taker plus PPh: buy 0.2111%, sell 0.4211% of traded notional.
  Slippage and spread are NOT modelled (named limitation; Bitstamp 2014–2020 and Indodax spreads
  differ). As information only, the same run at 2x costs is reported.
- Buy and hold: buys at the open of the first evaluation day paying the buy cost, then holds.
  Neither side pays a final exit cost; both are marked at the last close.
- Evaluation window (OOS): 2014-01-01..2020-12-31. Sharpe = mean / std (ddof 1) of daily net
  returns x sqrt(365), rf = 0. Max drawdown from daily close equity.
- Two-year blocks (OOS): 2014–2015, 2016–2017, 2018–2019, 2020 (the last block is one year; the
  window has 7 years). Equity is continuous across blocks; Sharpe is computed inside each block.

## Acceptance (all five must hold; anything else is FAIL)

1. Ensemble Sharpe above buy-and-hold Sharpe in >= 3 of the 4 blocks.
2. Ensemble max drawdown <= 60% of buy-and-hold's max drawdown over the window.
3. Beats random timing in >= 90% of 1000 draws (seed 7): a draw keeps the ensemble's target-weight
   spells (runs with w* > 0, with their weight paths) and its flat gaps, shuffles the order of each
   independently, interleaves them starting with the same kind as the original, and runs the same
   execution and costs. "Beats" = ensemble net Sharpe greater than the draw's.
4. >= 80% of the 16 settings positive: each setting alone (its 0/1 indicator through the same
   sizing, band and costs) has net total return > 0 over the window. (A weak bar in a window where
   BTC rose many times over; kept as written.)
5. Deflated Sharpe > 0 counting all trials, i.e. DSR probability > 0.5 from
   `evaluation/statistics.compute_deflated_sharpe_ratio` (the DSR test statistic is positive
   exactly when the observed Sharpe beats the expected best of N null trials). Inputs: per-day
   Sharpe and daily net returns of the ensemble; N = 34 = the 16 in-sample settings + the runtime
   rule (regime-daily-adx-ema200-v1) already tried on Indodax, + the 16 settings + 1 ensemble run
   here; Sharpe variance = variance (ddof 1) of the per-day Sharpes of the 17 trials run here.

Also reported, not part of the verdict: PBO (`compute_pbo`, rows = 14 half-years, columns = the
17 trials, cells = mean daily net return), the 2x-cost run, the USD/IDR alternative currency, the
turnover hurdle (below), and trades per year.

## In-sample reference (Indodax BTC/IDR 2021–2026)

The same rules on Indodax BTC/IDR daily bars (complete UTC days resampled from the 1h dataset in
`lab-data-fetch2`), labelled **IN-SAMPLE**: these settings were looked at on this data. Evaluation
starts at the first day every setting is warm and ends 2026-12-08; blocks are start..2022-12-31,
2023–2024, 2025–2026; criterion 1 reads ">= 2 of 3 blocks". It is reference, not evidence.

## Turnover hurdle (applies to every candidate)

Before any backtest, a candidate is rejected when expected round trips a year x 0.632% exceeds a
plausible gross edge. The declared plausible gross edge for a long-only spot strategy is 10% a
year (`evaluation/research_stats.PLAUSIBLE_GROSS_EDGE_PER_YEAR`); the scripts print the hurdle.
Here round trips a year = sum of |traded weight| / 2 per year.

## Amendment 1 (2026-12-10, after independent review, before any OOS data was fetched)

Written after the in-sample reference below had been computed, but before any 2014–2020 byte was
downloaded. It only adds refusal conditions; no rule or acceptance bar above changes.

- A verdict needs the exact pre-registered window: the first evaluation day is 2014-01-01 and the
  last is 2020-12-31 (warmup data is allowed only before 2014-01-01), 0 missing days, and all four
  blocks present. Otherwise the currency's result is `NOT_RUN:INCOMPLETE_OOS_DATA:<reason>`
  (`WINDOW_START`, `WINDOW_END`, `MISSING_DAYS`, `BLOCK_MISSING`, `NO_EVALUATION_DAYS`), never a
  PASS or FAIL. Reason: the fetch loop pages by date whatever the API returns, and short data
  (e.g. ending 2019) used to make the 2020 block count as "not better" and allow a PASS on 3 of 4.
- If the ensemble's daily returns have zero variance, its Sharpe is NOT_ESTIMABLE: criteria 3 and 5
  then fail, never pass.

Frozen: pre-registration sha256 4367c2e8feb3437a8b4879e186eae5bb42500213f3ab7eb29e716d47d524176b = this file's raw bytes (CRLF) from the start through the line break ending the last line of Amendment 1; script sha256 c3154a063fecf0f4f358face2c5cab70b3e4c5b654f040564a37287c4ce0b121 (scripts/research_regime_switch_oos.py). Check both before the --fetch run.

---

## Results (appended 2026-12-10; above, only Amendment 1 and the Frozen line were added)

Run: `python scripts/research_regime_switch_oos.py --out docs/research/regime-switch-oos-2026-12.json`.
The JSON was regenerated with the frozen script (sha256 above); in-sample numbers are unchanged.

**OOS 2014–2020: NOT RUN, no verdict.** The download of the Bitstamp and Frankfurter data was
refused by the session's network permission (sandbox blocks outbound HTTPS; the request to run it
outside the sandbox was denied). The script fails closed: without `lab-data-external/*/SOURCE.json`
it writes `verdict: NOT_RUN:EXTERNAL_DATA_NOT_FETCHED` and never a PASS. To finish: the owner runs
`python scripts/research_regime_switch_oos.py --fetch` on a machine with internet, then the command
above. The rules above stay frozen.

**Indodax BTC/IDR, IN-SAMPLE reference (2021-09-07..2026-12-08, 0 missing days).** These settings
were looked at on this data, so a pass here is expected and is not evidence.

| | Ensemble | Buy and hold |
|---|---|---|
| Net total return | +122.5% | +15.5% |
| Sharpe (daily, x sqrt 365) | 0.75 | 0.29 |
| Max drawdown | 25.1% | 73.8% |
| Block Sharpe start-2022 / 2023–24 / 2025–26 | -0.36 / 1.68 / -0.16 | -1.09 / 2.22 / -0.50 |

Criteria (in-sample reading): 1 blocks 2 of 3 better (pass), 2 drawdown 25.1% <= 60% x 73.8%
(pass), 3 beats 92.1% of random-timing draws (pass), 4 all 16 settings positive (pass), 5 DSR
probability 0.88 with N = 34 (pass). PBO over the 17 trials 0.45 (information). At 2x costs: +92.4%.
Turnover: 4.4 round trips a year, hurdle 2.8% a year < 10% (OK); 31 trades a year (most are small
volatility rebalances past the 20% band).

It loses to buy and hold in the one bull block (2023–2024) and wins by being out of the two bear
blocks, so the earlier caveat holds: the excess comes from sitting out falls, not from
better entries.
