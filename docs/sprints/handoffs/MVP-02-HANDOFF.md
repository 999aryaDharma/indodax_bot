# Handoff MVP-02 — real backtests, H3, cross-pair shared cash, Production backup

Implementer: Claude session 2026-10-09 (owner: "selesaikan semua yang masih tersisa di level code
dulu"). **Not independently reviewed**; not committed, not pushed. Manifest status unchanged.

## 1. Defect found first: the shared kernel never traded (I3)

Reading the MVP-01 evidence files showed every experiment order was a BUY: no run had a single
SELL. The kernel used by experiments and forward shadow agents:

- passed every raw intent through (`risk_stage=lambda intents, _: intents`): a strategy's
  placeholder `desired_qty` 0.1 BTC (~IDR 167 M) against IDR 500,000;
- never applied a simulator fill to cash or positions (the store's `apply_fill` had no caller);
- never opened exit state (`open_position` had no caller), so stops / trailing never fired;
- stamped order times with the event's `event_time`, which for a replayed dataset is the time the
  candle was **collected** (2026-10-09): a 2-year window looked like one day, Sharpe never ran.

**The MVP-01 order counts (BTC 9 / ETH 1470 / SOL 1507) are not backtests.** Those roots are kept,
renamed, as evidence of invalid runs: `.local-app/mvp-research.INVALID-unsized-kernel-2026-10-09`
and `.local-app/mvp-research.SUPERSEDED-collection-time-window-2026-10-09`.

Fix (shared, Research only; the Production `TradingPipeline` does not use this kernel):

- `runtime/research_risk.py`: kernel risk stage = SIM-02 `PortfolioRiskManager` with the Risk
  Policy v1.2 numbers (one position per pair, 0.8% of starting cash risked to the intent's stop,
  25% of equity per pair, 2 pairs, daily brake 3%, drawdown halt 20%, minimum IDR 10,000 never
  rounded up). Entries without a stop are refused. The strategy's `desired_qty` is a cap.
- `runtime/kernel.py` `keep_positions=True`: fills are settled in the store ledger (gross; fees
  stay a report-level estimate), BUY fills arm the RP-02 trailing/breakeven state (entry stop and
  target, ATR(14) at the decision bar), SELL fills shrink/clear it; the exit state is snapshotted
  in the same transaction as the event acknowledgement (`ExecutionStateStore.acknowledge_event(...,
  runtime_state)`, `latest_runtime_state()`), and agents restore it on restart; an UNKNOWN latch
  blocks new BUYs. Order and fill times are market time (`observation.close_time`).
- Experiments (`ExperimentService(risk_stage_factory=research_risk_stage)`) and agents
  (`AgentFactory(book_keeping=True)`) use it. `book_keeping=False` keeps the old external-fill mode
  for a venue that reports fills later.

Limit kept on purpose: fills are at the decision bar's close (no next-open delay, no slippage).
The conservative judge with next-open fills remains `backtest/engine.py` (`cli/run_backtest`).

## 2. Results with the fix (real data, 1h, 2024-01-01 → 2026-01-01, IDR 500,000 per candidate)

From `.local-app/mvp-research.SUPERSEDED-collection-time-window-2026-10-09` (sizing and exits
already correct there; only the window/Sharpe metadata was wrong, which does not change trades):

| Candidate | Round trips | Win rate | Gross P&L | Net P&L (ESTIMATED fees) | Max DD | Profit factor |
|---|---|---|---|---|---|---|
| BTC-C07 | 6 | 33% | −2,301 (−0.46%) | −7,025 (−1.4%) | 0.6% | 0.52 |
| ETH-C02 | 323 | 29% | −76,671 (−15.3%) | −321,620 (−64%) | 19.6% | 0.72 |
| SOL-C02 | 265 | 31% | −89,762 (−18.0%) | −282,115 (−56%) | 19.5% | 0.72 |

ETH and SOL stop at the 20% drawdown halt. Fees are estimated from the unverified 2026 schedule
(D1) and dominate C02: about IDR 245k of fees on 323 round trips. None of the three has an edge
in this window; this is a research result, not a defect.

The Portfolio Shadow (H3) numbers of that root are **invalid** (pairs replayed in collection
order, one "day" for the daily brake); the corrected replay runs in market time but the re-run
was stopped by the host for low memory before it finished (see §6).

## 3. H3: the exact candidate set on one pool

`paper/portfolio_history.py`: `ExitBook` (exit state armed/shrunk from the shared book),
`ExitArmedEvaluator` (one candidate runtime on one pair, intents re-labelled with the portfolio
owner id), `owner_policy` (Production allocation policy v1.2 defaults, one owner per pair),
`replay_portfolio` (history in market time: each candle available at its close; the dataset's
collection time is provenance). `scripts/mvp_flow.py` step 4 runs it into `<root>/portfolio_shadow`
(the console's Portfolio Shadow page reads that store). `PortfolioShadowService.portfolio_state`
is a new read-only accessor.

## 4. Cross-pair strategies, ADR-016 slices 2-4

`evaluation/shared_cash.py` + `cli/shared_cash.py`: `SharedCashManifest(mode="shared_cash")`
accepts only C04/C11/C12 and ≥ 2 distinct IDR pairs (USDT refused, B5); identity = canonical
manifest (sorted pairs, strategy, capital, window, policy). `run_shared_cash` replays cross-pair
frames (slice 1) through one Portfolio Shadow pool under policy v1.2, exits first, exits armed by
fills, and reports per-pair counts and an aggregate apart (realized P&L UNAVAILABLE with a reason
when nothing closed). C11 emits entries without a stop, so the Production policy refuses every one
(`MISSING_OR_INVALID_STOP`). Not wired into the console's experiment API; ADR-016 still DRAFT.
Catalog blockers for C04/C11/C12 now point at the shared-cash run.

## 5. Production state backup (L3/L4)

`cli/backup_state.py` (one verified OPS-02 bundle of every top-level entry of a state root; never
deletes), compose `backup` job (profile `jobs`, state mounted `:ro`, `network_mode: none`),
`deploy/phase1/indodax-production-backup.{service,timer}` (daily 03:30 UTC, `Persistent=true`).
`operations/backup.backup_sqlite_db` now opens the source database read-only (`mode=ro`). No trader
unit: no live trading process is authorized before G6. Docker-side behavior is UNVERIFIED here.

## 6. Tests and what was not run

New: `test_position_keeping.py` (5), `test_portfolio_history.py` (1), `test_shared_cash.py` (5),
`test_backup_state.py` (3). Updated fixtures (toy prices → IDR-scale; isolation tests use the
external-fill mode; report-mechanics tests use a pass-through stage): `test_agent_isolation.py`,
`test_experiment_lifecycle.py`, `test_experiment_dispatch.py`,
`test_canonical_experiment_execution.py`, `test_durable_experiment_api.py`.

- Full suite on the kernel fix (before H3/shared-cash/backup): 3180 passed, 7 skipped, 0 failed.
- After the later changes: the 15 directly affected files, 144 passed. The full suite was not
  re-run after them (host memory).
- Ruff strict on every new/touched module clean; new modules added to the CI strict step.
- **Not run:** the corrected MVP flow re-run (H3 in market time, Sharpe over the real window) and the
  three real-data shared-cash runs — stopped by the host for low memory; re-run with
  `python scripts/mvp_flow.py --state-root .local-app/mvp-research` then
  `python -m indodax_lab.cli.shared_cash --research-root .local-app/mvp-research --strategy c04
  --pairs btc_idr,eth_idr,sol_idr` (also c11, c12). The partial root `.local-app/mvp-research`
  holds one unfinished experiment and should be removed or moved before the re-run.
