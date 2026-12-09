# CR-SCOUT-01: Scout, a daily altcoin watchlist (Research only)

Status: owner-authorized 2026-12-09 ("agents scouting ... mencari coin small cap yang potential").
Not independently reviewed.

## Change

A credential-free service (`indodax_lab.cli.scout`, `deploy/phase1/docker-compose.scout.yml`) reads
Indodax's public `/api/pairs` and `tradingview/history_v2` daily candles once a day, stores every
response's bytes before parsing (`<research root>/scout/wire`), scores every IDR altcoin with
policy `scout_v1` (`universe/scout.py`) and publishes one immutable report per run
(`scout/reports/<UTC stamp>.json`). The console serves the newest at `GET /research/scout`; the
Research page **Scout** shows it as player-style cards.

## Boundaries

- Watchlist only: it never creates an order, a candidate, an agent or a signal. A scouted coin
  reaches a shadow agent only through the normal path (dataset -> backtest -> candidate -> shadow).
- Closed daily bars only; exclusions (illiquid, short history, suspended, pegged, majors) are
  counted in the report, never silently dropped.
- `scout_v1` numbers (min 60 bars, median volume >= Rp 250 jt, weights, flag thresholds) were fixed
  before any result was seen; a change is a new policy version.
- Market cap is not measured: no cap source (CoinGecko/CMC) is approved, so "small cap" is not
  claimed. Adding one is a separate decision (license, rate limits, point-in-time history).

## Open

Wire bytes grow ~9 MB a run (~3 GB a year) and need a retention rule (OPS-03 style, dry-run first).
