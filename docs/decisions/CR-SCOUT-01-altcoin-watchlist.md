# CR-SCOUT-01: Scout, a daily altcoin watchlist (Research only)

Status: owner-authorized 2026-12-09 ("agents scouting ... mencari coin small cap yang potential").
Not independently reviewed.

## Change

A credential-free service (`indodax_lab.cli.scout`, `deploy/phase1/docker-compose.scout.yml`) reads
Indodax's public `/api/pairs` and `tradingview/history_v2` daily candles once a day, stores every
response's bytes before parsing (`<research root>/scout/wire`), scores every IDR altcoin with
policy `scout_v2` (`universe/scout.py`) and publishes one immutable report per run
(`scout/reports/<UTC stamp>.json`). The console serves the newest at `GET /research/scout`; the
Research page **Scout** shows it as player-style cards.

## Boundaries

- Watchlist only: it never creates an order, a candidate, an agent or a signal. A scouted coin
  reaches a shadow agent only through the normal path (dataset -> backtest -> candidate -> shadow).
- Closed daily bars only; exclusions (illiquid, short history, suspended, pegged, majors) are
  counted in the report, never silently dropped.
- `scout_v1` numbers (min 60 bars, median volume >= Rp 250 jt, weights, flag thresholds) were fixed
  before any result was seen; a change is a new policy version.
- ~~Market cap is not measured~~: superseded by `scout_v2` below.

## scout_v2 (2026-12-09, owner: "cari cara orang lain bagaimana scout/screening koin, kita terapkan,
potential bagger")

Market data source: CoinGecko's keyless public API `/coins/markets` (market cap, FDV, 24 h volume,
ATH change), one call per 250 coins, bytes stored first under `scout/wire/coingecko/`. The pair ->
coin mapping is the `coingecko_id` Indodax publishes per pair in `/api/pairs` (no symbol guessing).
CoinGecko is attributed on the page; keyless use is rate-limited and for non-commercial research.
If CoinGecko cannot be read the run fails and the previous report stays (no report without caps).
Values are current snapshots, not point-in-time history: fine for a forward watchlist, not for a
backtest of the scout itself.

Rules (fixed before any v2 result was seen; sources in `universe/scout.py`):
- eligible: IDR pair, not BTC/ETH/SOL or pegged, >= 60 closed daily bars, Indodax median volume
  >= Rp 250 jt/day, market cap known and <= USD 1 bn;
- OVR = 25 % size (smaller cap ranks higher; Liu-Tsyvinski-Wu size factor) + 25 % momentum (30 d
  and 7 d return ranks; their momentum factor) + 20 % float (market cap / FDV; CoinGecko low-float
  study, Keyrock unlock study) + 15 % activity (24 h volume / market cap bands: < 1 % 0, < 2 % 35,
  < 5 % 70, <= 30 % 100, above 50) + 15 % trend (EMA20/EMA50);
- an attribute without data (e.g. no FDV) is shown as unknown and the others are reweighted;
- flags: PUMP, THIN_LIQUIDITY, VOLATILE, NEW_LISTING, LOW_FLOAT (< 0.5), DEEP_DRAWDOWN (< -90 %
  from ATH).

Track record: every report stores every pair's last close. The page shows, for reports at least
7 days old, how their top 10 picks moved to the newest close versus BTC over the same days (mean
return, beat-BTC rate, best/worst); a pick with no price now is counted as missing. This is the
scout's only evidence; it says nothing until the first picks are 7 days old (2026-12-16).

First live run (2026-12-09): 446 pairs, 28 liquid enough on Indodax, 13 above USD 1 bn, 4 without
market data, 11 scored. The binding constraint is Indodax liquidity, not the screen.

## Open

Wire bytes grow ~9 MB a run (~3 GB a year) and need a retention rule (OPS-03 style, dry-run first).
