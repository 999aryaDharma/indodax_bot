# C14 daily trend ensemble, 2026-12 (Research only)

Status: research evidence, not a promotion. The rows come from a daily simulation, not the
runtime's hourly replay, and positions are 100% of equity, not what Risk Policy v1 would size.
Nothing here reaches Production.

## 1. Pre-registration (written before the first run, 2026-12-10)

**Rule** (`src/indodax_lab/strategies/c14.py`, `configs/strategies/C14_v1.yaml` 1.0.0):
Donchian breakouts on complete UTC daily bars built from the closed 1h bars (a day missing any
hour does not exist, and the channels restart after a missing day). The lookbacks are 10, 20, 40
and 80 days. For each lookback L, an up-trend starts when the close is above the highest high of
the previous L days, and ends when the close drops below the midpoint of that channel. Strength is
the share of lookbacks in an up-trend. The target goes LONG at strength >= 0.5 and back to FLAT
at <= 0.25, and only after 3 daily closes in the trade. There is a fixed 15% disaster stop that
never trails. The decision is made at the day's close and filled at the next day's open. After a
stop, the next day close that is still LONG buys again at the following open (C14 emits a BUY
only on the bar that closes the day, so the runtime would not re-buy within the hour). Fills are
exact (the open or the stop price): **no spread and no slippage are modelled**.

**Costs:** the only verified schedule in `configs/costs/indodax_idr_v1.yaml` is
`indodax_idr_2026_current`, taker on both legs (buy 0.2111%, sell 0.4211%, round trip 0.632%). It
is applied to every trade in every year. The older schedules are `evidence_verified: false`, so
2021–2025 use today's fee as a proxy. Plain C14 is also run at 1.5x and 2x that fee (a stress
added after review, reported in §2, not a variant).

**Variants** (each adds one thing to plain; 6 configurations in total, all reported, none chosen):

| variant | what changes |
|---|---|
| plain | C14 as above |
| no_min_hold | C14 without the 3-day minimum hold (shows what that turnover control does) |
| cost_gate | no entry unless expected move >= 2 x round trip; expected move = daily ATR14 / close x sqrt(20) |
| vol_target | weight = min(1, 50% / realized vol), from 30 daily returns (ddof 0, sqrt 365); rebalance only on a > 20% relative weight change |
| idr_premium | skip a buy while the Indodax premium over Binance close x USD/IDR is above the p90 of its prior 365 daily values (needs >= 90 known) |
| crowding | skip a buy at Fear & Greed >= 80, or funding above the p90 of its prior 365 daily values |

An unavailable factor blocks the buy (fail closed, named reason, `pipelines/entry_gates.py`). The
premium is measured at the latest moment both closes are known: Binance's day close (available a
minute after the day ends) against Indodax's 1h close at that same instant, with USD/IDR as-of that
instant. USD/IDR uses the factor's registered 4-day staleness, so a weekend reading uses Friday's
ECB fixing, since the FX market is shut. Anything older is UNAVAILABLE, and UNAVAILABLE blocks the
buy.

**Benchmark:** buy-and-hold from the first day C14 has a signal, with the same buy fee.

**Acceptance bars** (per pair, plain C14):
1. Sharpe (daily, annualized with sqrt 365) above buy-and-hold's;
2. max drawdown <= 60% of buy-and-hold's;
3. a positive return in >= 4 of the 6 years (SOL has 5 years of data, so >= 4 of 5);
4. <= 25 round trips per year per pair.

**Data exposure:** 2026 was already seen by two earlier studies (`swing-models-2026-12`,
`regime-switch-2026-12`). The 2026 column is not out-of-sample. The strategy family was also
picked knowing that crypto trend following is published as working over this period. No year here
is a clean holdout.

Data: `lab-data-fetch2` Indodax 1h candles (BTC and ETH from 2021-01-01, SOL from 2022-01-01, to
2026-12-08; no incomplete UTC day), plus `lab-data-fetch2/factors` (market_v1, licences
UNVERIFIED). Reproduce with
`python scripts/feature_c14_backtest.py --out <scratch>/c14.json` (about 40 s).

## 2. Results

Per-year figures come from one continuous equity curve. The window starts once all four lookbacks
are warm (BTC/ETH 2021-03-22, SOL 2022-03-22), so 2021 and SOL 2022 are partial years.
RT/yr = round trips per year.

### btc_idr (2021-03-22 → 2026-12-08)

| variant | net | CAGR | Sharpe | max DD | RT/yr | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 | yrs>0 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| plain | +179% | +19.7% | 0.77 | -41% | 6.5 | +11% | -33% | +63% | +141% | -7% | +1% | 4/6 |
| no_min_hold | +207% | +21.7% | 0.83 | -39% | 6.5 | +16% | -31% | +63% | +141% | -4% | +1% | 4/6 |
| cost_gate | +179% | +19.7% | 0.77 | -41% | 6.5 | +11% | -33% | +63% | +141% | -7% | +1% | 4/6 |
| vol_target | +186% | +20.2% | 0.82 | -41% | 6.5 | +8% | -30% | +61% | +142% | -7% | +4% | 4/6 |
| idr_premium | +198% | +21.1% | 0.81 | -41% | 6.3 | +19% | -33% | +63% | +141% | -7% | +1% | 4/6 |
| crowding | +198% | +21.1% | 0.81 | -41% | 6.3 | +19% | -33% | +63% | +141% | -7% | +1% | 4/6 |
| buy & hold | +7% | +1.3% | 0.27 | -74% | 0 | -18% | -61% | +155% | +131% | -4% | -41% | 2/6 |

### eth_idr (2021-03-22 → 2026-12-08)

| variant | net | CAGR | Sharpe | max DD | RT/yr | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 | yrs>0 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| plain | +174% | +19.3% | 0.65 | -47% | 6.3 | +78% | -4% | +30% | +20% | +25% | -17% | 4/6 |
| no_min_hold | +190% | +20.5% | 0.67 | -46% | 6.3 | +78% | +2% | +28% | +20% | +25% | -17% | 5/6 |
| cost_gate | +174% | +19.3% | 0.65 | -47% | 6.3 | +78% | -4% | +30% | +20% | +25% | -17% | 4/6 |
| vol_target | +132% | +15.8% | 0.62 | -41% | 6.3 | +62% | -12% | +29% | +22% | +18% | -13% | 4/6 |
| idr_premium | +164% | +18.5% | 0.63 | -47% | 6.3 | +64% | -4% | +30% | +26% | +25% | -17% | 4/6 |
| crowding | +174% | +19.3% | 0.65 | -47% | 6.3 | +78% | -4% | +30% | +20% | +25% | -17% | 4/6 |
| buy & hold | +3% | +0.6% | 0.35 | -78% | 0 | +109% | -65% | +91% | +53% | -9% | -47% | 3/6 |

### sol_idr (2022-03-22 → 2026-12-08)

| variant | net | CAGR | Sharpe | max DD | RT/yr | 2022 | 2023 | 2024 | 2025 | 2026 | yrs>0 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| plain | +220% | +27.9% | 0.73 | -58% | 6.6 | -41% | +423% | +38% | -28% | +5% | 3/5 |
| no_min_hold | +327% | +36.1% | 0.85 | -50% | 6.4 | -29% | +464% | +38% | -26% | +5% | 3/5 |
| cost_gate | +220% | +27.9% | 0.73 | -58% | 6.6 | -41% | +423% | +38% | -28% | +5% | 3/5 |
| vol_target | +139% | +20.3% | 0.71 | -48% | 6.6 | -30% | +174% | +55% | -23% | +4% | 3/5 |
| idr_premium | +146% | +21.0% | 0.62 | -58% | 6.6 | -55% | +423% | +38% | -28% | +5% | 3/5 |
| crowding | +144% | +20.9% | 0.62 | -58% | 6.6 | -55% | +423% | +38% | -28% | +5% | 3/5 |
| buy & hold | -15% | -3.5% | 0.40 | -92% | 0 | -88% | +922% | +95% | -32% | -48% | 2/5 |

### Acceptance (plain C14)

| pair | Sharpe > B&H | DD <= 60% of B&H | >= 4 positive years | <= 25 RT/yr | verdict |
|---|---|---|---|---|---|
| btc_idr | 0.77 > 0.27 yes | 41/74 = 0.56 yes | 4/6 yes | 6.5 yes | **PASS** |
| eth_idr | 0.65 > 0.35 yes | 47/78 = 0.59 yes (barely) | 4/6 yes | 6.3 yes | **PASS** |
| sol_idr | 0.73 > 0.40 yes | 58/92 = 0.63 **no** | 3/5 **no** | 6.6 yes | **FAIL** |

### Cost stress (plain C14, fee x1.5 / x2; added after the first results, at review)

| pair | net | Sharpe | DD ratio to B&H | positive years | bars still met |
|---|---|---|---|---|---|
| btc_idr | +148% / +120% | 0.70 / 0.62 | 0.58 / 0.60 | 3/6 / 3/6 | Sharpe, DD; **years fail** (2026 turns -1% / -2%) |
| eth_idr | +144% / +118% | 0.59 / 0.54 | 0.61 / 0.62 | 4/6 / 4/6 | Sharpe, years; **DD fails** |
| sol_idr | +190% / +162% | 0.69 / 0.65 | 0.64 / 0.65 | 3/5 / 3/5 | Sharpe only |

At 1.5x the fee neither BTC nor ETH clears all four bars any more: both passes sit on the edge.

Time in market (share of days long, plain): BTC 0.43, ETH 0.36, SOL 0.34.

Gate coverage (share of days a gate would allow a buy, BTC/ETH/SOL): cost gate 100% / 100% /
100%; IDR premium 91% / 92% / 90%; crowding 93% / 93% / 90%. A premium could be computed on
99.6% of days.

## 3. Verdict

- **C14 plain clears all four pre-registered bars on BTC and ETH, and fails on SOL** (drawdown
  ratio 0.63 against a 0.60 bar; 3 of 5 positive years). Unlike the 1h strategies and models in
  the earlier studies, it beats buy-and-hold after the real Indodax fee on risk-adjusted return
  and drawdown. It does so by being long on only 43% (BTC), 36% (ETH) and 34% (SOL) of days, in
  cash the rest, and by sitting out most of 2022 and 2026. It trades ~6.5 round trips a year, so
  fees are a modest drag, but not a negligible one: at 1.5x the fee both passes break (§2).
- **It is not a demonstrated edge.** No year is out-of-sample: 2026 has been seen three times,
  and the family was chosen knowing it is published as working on crypto. ETH passes the
  drawdown bar by 0.01. Every year uses today's fee as a proxy. There is no spread or slippage,
  and the passes do not survive a 1.5x fee. The simulation is daily (an intraday stop is checked
  on the daily low). In the runtime, Risk Policy v1 would size each
  position at ~5% of equity behind a 15% stop, so absolute returns there would be far smaller.
  The next honest step is forward shadow evidence (G3: >= 90 days AND >= 100 closed trades, which
  at ~6.5 trades a year per pair is years away). Daily trend is a low-frequency candidate. It will
  not produce trade-count evidence quickly.
- **Add-ons, one at a time** (none is adopted; changing C14 after this would be tuning on these
  results):
  - *Minimum hold (3 days)*: removing it **improved** all three pairs (BTC Sharpe 0.77→0.83,
    SOL 0.73→0.85, with lower drawdowns). The control that was meant to cut turnover changes
    almost nothing about turnover and holds losing trades a little longer. Logged for a future
    pre-registered version; C14 1.0.0 keeps it.
  - *Cost gate (2x round trip)*: **inert at daily frequency**. A daily-ATR expected move is always
    far above 1.26%. The gate matters for 1h strategies, not here.
  - *Vol target (50%/yr)*: lowers drawdown on ETH (-47%→-41%) and SOL (-58%→-48%, which would pass
    SOL's drawdown bar), but also lowers return and Sharpe on ETH and SOL. It slightly helps BTC.
    No consistent gain.
  - *IDR premium gate*: helps BTC (it skipped an early-2021 entry), hurts ETH and SOL. It is a
    weak, inconsistent filter, and fail-closed blocking costs entries.
  - *Crowding veto*: identical to plain on ETH, helps BTC (the same skipped 2021 entry), and hurts
    SOL (2022: -41%→-55%). Weak, as the literature says.

## 4. What is built and what is not

- Built: C14 strategy and daily table (`strategies/c14.py`); turnover controls
  (`strategies/turnover.py`); research entry gates as `gate_veto` behaviour that removes BUYs only
  (`pipelines/entry_gates.py`); vol-target sizing (`pipelines/vol_target.py`); the daily context
  builder (`runtime/context_features.py: build_c14_context`) and the row join
  (`strategies/c14.py: join_c14_context`); C14 has a built-in implementation entry and a pinned
  parameter model, but it is **not** listed as runnable.
- Not runnable: the catalog shows C14 as `C14_NOT_WIRED`. The feature builder
  (`backtest/feature_replay.py`), the replay and live context (`runtime/live_context.py`) and the
  fixed-stop exit list (`runtime/exits.py`) still need their C14 entries. Only then may C14 enter
  `RUNNABLE_COMPONENTS`. When it is wired, the targets need a fixed history anchor and a
  replay/live parity test, because the per-lookback states depend on where the history starts. Running the gates and the vol-target node inside `CandidateRuntime`
  needs a change request, because pipeline nodes carry no parameters today.
