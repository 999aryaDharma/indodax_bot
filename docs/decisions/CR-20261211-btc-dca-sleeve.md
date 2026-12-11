# CR-20261211 — BTC DCA core sleeve with an IDR premium gate

Date: 2026-12-11. Status: **APPROVED IN PRINCIPLE by owner 2026-12-11; parameters OPEN; not built, not reviewed.** Source: audit flow proposal feature #12 (`.local-app/audit-2026-12-10/REVISI-ALUR.md`, gitignored).

## Change

A core sleeve that buys BTC routinely, separate from the active strategies, and skips a scheduled buy when the Indodax BTC/IDR price carries too high a premium over the global price.

## Dependencies

- **No daily-plan executor exists** (trader intervals 15m/1h/4h; no plan store). The sleeve runs as plan items, so it waits for that executor and either per-order approval or a standing mandate ([ADR-018](ADR-018-standing-mandate.md)).
- Premium inputs (global BTC close, USD/IDR) exist only as Research factors (`configs/factors/market_v1.yaml`, licences UNVERIFIED, not on ASUS). Production needs a verified, point-in-time source; stale or missing data = skip the buy, never assume zero premium.

## Boundaries

- Buys only; any sell rule needs its own decision.
- Counts against the one shared pool and every central limit (ADR-010); no separate cash quota unless the owner decides one.
- Below-minimum buys are skipped, never rounded up.

## OPEN

1. Sleeve size (share of pool or IDR per buy) and its cap.
2. Cadence (daily/weekly) and buy time.
3. Premium gate: formula, sources, threshold, staleness limit.
4. Pair ownership: the sleeve holds BTC continuously, while today one open position per pair blocks other BTC agents (ADR-011 Option B, `PAIR_OCCUPIED`). Needs a decision: sleeve holdings outside pair ownership (separate attribution), or a BTC sleeve that is the pair's owner.
5. Treatment under drawdown de-risk / flat at −25% (Risk Policy v2) and under a lapsed mandate.

## Impact

Plan executor, ledger attribution for sleeve holdings, reconciliation, reporting (sleeve vs active vs BTC hold), console. Needs tests and independent review before activation.
