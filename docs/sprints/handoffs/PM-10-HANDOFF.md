# PM-10 handoff — Live trading with manual approval (CR-20261022)

Status: **REVIEW** (implementation owner: agent session 2026-10-22; independent reviewer: none yet — AGENTS.md forbids self-approval). Base: `0049ba9` + working tree (uncommitted at handoff time).

## Scope delivered (CR-20261022 §1–3, gap register C1–C6)

| Item | Where |
|---|---|
| Release bundle: Research exports candidates as immutable digest-named artifacts; Production re-verifies every artifact and builds the same `CandidateRuntime` (no Research import, no Research store) | `src/indodax_lab/runtimes/production/release_agents.py`, `src/indodax_lab/cli/export_release.py` |
| Bot slice of a shared account: genesis baseline, bot-scoped balances/orders/fills, explicit journaled rebaseline (refused with open bot orders) | `src/indodax_lab/runtimes/production/baseline.py` |
| Live trader: closed bar → candidate evaluation → Risk Policy v1.2 sizing (SIM-02 manager, IDR 4,000 stop risk, 25%/pair, 2 slots, daily 3%, drawdown 20%, persisted) → plan-bearing proposal; owner approval (Telegram or console) → liquidity/drift gates → `TradingPipeline.execute_approved_proposal` with `ExecutionSnapshot` + single-use permit → venue; fills → ledger/OMS via the existing coordinator; exits armed from real fills, executed automatically as marketable sells and repriced; entry TTL cancel; UNKNOWN resolution; one position per pair across agents (`PAIR_OCCUPIED`); stale/warmup bars never decide | `src/indodax_lab/runtimes/production/live.py` |
| Process: env composition, single-writer OS lock, feed + sync threads, Telegram runner + notifications, API with guarded commands, resume authority, RECOVERY + paused entries at every start, `rebaseline` subcommand | `src/indodax_lab/runtimes/production/trader.py` |
| Console: agents, approvals, orders/positions, reconciliation from the trader; `/resume` delegates to the trader's gates; allow-listed operators get `production.control` only in the trader composition | `api/routers/production_commands.py`, `api/auth.py` |
| Public order book for the J6-7 gate | `src/indodax_lab/market/depth.py` |
| Defect fix (also hit `cli reconcile --auto-ingest`): open-order expectation was computed before fill ingestion, so a just-filled order halted reconciliation | `execution/reconciliation_coordinator.py`, `cli/reconcile.py` |
| Deploy: trading compose (single writer, separate env file with the trade key, project name `indodax-trading`), nginx allowing POST only under `/commands/`, Phase-1 observation root | `deploy/phase1/docker-compose.trading.yml`, `deploy/phase1/nginx-trading.conf`, `deploy/phase1/docker-compose.yml` |
| CI portability: drive-letter state root and `Path.is_junction` (3.12-only) in tests | `tests/integration/lab/api/test_production_routes.py`, `tests/unit/lab/orchestration/test_maintenance_fail_closed.py` |
| Runbook | `docs/runbooks/LIVE-TRADING-RUNBOOK.md` |
| §5 C04/C12 in Production: release `cross_pair` agents on an aligned multi-pair frame (C11 refused `STOP_LOSS_REQUIRED`) | `release_agents.py`, `live.py`, `cli/export_release.py --cross-pair` |
| §5 MCP stdio transport (read tools only, audited, 256 KiB cap) | `src/indodax_lab/mcp/stdio_server.py` |
| §5 Email notifications (informational only) | `src/indodax_lab/control/email_notify.py` |
| §5 Fundamental/on-chain factor registry + point-in-time store, Factors page coverage | `features/external_factors.py`, `cli/ingest_factors.py`, `configs/factors/`, `web/factor_reader.py`, `frontend/src/features/research/FactorsPage.tsx` |
| §5 Shared Market Runtime, smallest slice: one feed owner journals closed bars; Research consumers read by cursor (`cli.shadow run --journal`) | `market/bar_journal.py`, `cli/market_runtime.py` |

## Evidence (Windows, Python 3.12, `C:/Users/User/miniconda3/envs/ML/python.exe`)

- `tests/integration/lab/test_production_live_trader.py` 22 passed (simulated exchange: approval gating, fill → exit arming, automatic stop exit at best bid, TTL cancel, expiry, drift block, kill switch, exits while paused/red, restart, owner trade → halt → rebaseline, process composition, web approval → order, resume gates, single-writer lock, read-only console refuses the trade key).
- `tests/integration/lab/test_production_release_agents.py` 6 passed; `tests/unit/lab/runtime/test_production_baseline.py` 5; `tests/unit/lab/market/test_public_depth.py` 7; coordinator regression in `tests/unit/lab/execution/test_fill_ingestion.py`.
- Affected subsystems (api, control, execution, runtime, architecture, security, recovery): 766 passed.
- `ruff` strict on all touched paths and `E9,F63,F7,F82` repo-wide: clean.

## Not done / not verified

- Not admitted to `sprint-manifest.json`: admission needs a full sprint spec (the validator's ~35 headings) and is the coordinator's single-writer path; this handoff and CR-20261022 are its inputs.
- `.github/workflows/deploy.yml` was **not changed**: the session's safety classifier refused the edit (production deploy). A reviewed proposal (frontend built on the runner and rsynced, `vars.ASUS_DEPLOY_STACK` readonly|trading, health = app shell 200 + API 403) is in the session report for the owner to apply.
- Never run against Indodax or Docker. Unproven venue semantics (J4): `trade` BUY limit with coin amount, price/qty precision and minimums per pair, fee currency in fills (non-IDR fees fail closed).
- Models are not shipped in the bundle (candidates with ML/DL nodes fail closed `RELEASE_RUNTIME_UNRESOLVED`).
- Shared Market Runtime is REST polling into a journal: no WebSocket owner, no shared feature/prediction cache, no deployed unit; the trader keeps its own feed. Factor sources/licences are UNVERIFIED and nothing is ingested. Email and Telegram never ran against a real server/bot.
- Exits are decided at bar close (hourly); an intrabar crash is exited at the next close.
