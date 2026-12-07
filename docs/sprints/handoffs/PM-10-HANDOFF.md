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

## Independent review — first comprehensive pass (2026-12-07)

Reviewer: claude-code (Opus 5.5), not the implementation owner. Scope: `ccb1ce8` money path as it
stands on `dev` `d187c64` (`runtimes/production/{live,trader,baseline,release_agents}.py`,
`api/auth.py`, `deploy/phase1/{docker-compose.trading.yml,nginx-trading.conf}`,
`.github/workflows/deploy.yml` stack guard), plus the `TradingPipeline`/`OrderRouter` paths they
call. §5 side items (factors, MCP stdio, email, bar journal) were read only for imports/boundaries.
Fresh run: PM-10 suites 45 passed (Windows, Python 3.12). **Verdict: BLOCKING.**

- **Critical C1 — one failed read permanently disables the stop.** `LiveTrader._drive_exits`
  persists the exit order (`oms.create_order`, `live.py` ~704) *before* `_snapshot()` and
  `gate.authorize()`. If either raises (e.g. one ticker timeout in `_book()`), the order stays
  `NEW`; `NEW` is non-terminal and its only transition is `SUBMITTING` (`oms.py:46`). Every later
  sync sees it in `mine`, does not cancel it (not in `OPEN_STATES`) and `continue`s, so no exit is
  ever sent again; `_track_exits` also never disarms the pair and `rebaseline` is refused forever.
  Reproduced with the PM-10 harness: flaky `get_market_snapshot` once → after 5 healthy syncs no
  SELL, OMS holds `('exit-btc_idr-…', 'NEW')`. Root-cause fix direction: build snapshot + permit
  before persisting, or give `NEW` a terminal "not sent" transition and sweep `NEW` orphans in
  `sync()`; add the probe as a regression test.
- **Important I1 — same root in the entry path.** `TradingPipeline.execute_approved_proposal`
  creates the OMS order then calls `authority_gate.authorize` (`pipeline.py` ~875-887). A refusal
  leaves a `NEW` BUY; after the proposal expires `_execute_approved` records
  `EXPIRED_BEFORE_EXECUTION` but the order stays: `_reservations()` holds its cash and
  `_entry_block_reason` returns `PAIR_OCCUPIED` for that pair forever. Not probed; same fix as C1.
- **Important I2 — an automatic kill switch also removes every stop.** `_exits_allowed()` is false
  while the kill switch is active (`live.py` ~661), which is tested as intended for an owner kill
  (`test_the_kill_switch_stops_even_exits`). But the pipeline trips the same switch automatically
  on `ORDER_SUBMIT_UNKNOWN`, so one uncertain entry write leaves held positions without a stop
  until the owner resets it, while the owner may be unreachable 8-12 h. Needs an owner decision
  (owner kill vs automatic halt) recorded in the Risk Policy before G6.
- **Important I3 — forgeable operator identity on the host.** nginx forwards the client's own
  `Tailscale-User-Login` header to the trader (`nginx-trading.conf`), the console is published on
  host `127.0.0.1:8449`, and the trader trusts the header from loopback with
  `PRODUCTION_CONTROL` (`auth.py`, `control=True`). Any process on ASUS (Actions runners run as a
  host user) can approve BUY proposals or resume with a forged header; the approval HMAC is
  optional. Needs isolation (Serve to a socket/namespace no other host process reaches, or
  identity verified via Tailscale whois) or a mandatory signing secret, before the trading stack.
- Minor M1: `ExitBook.save` and `BaselineStore.save` replace without fsync (`live.py` ~126,
  `baseline.py` ~69); a power loss after rename can leave an empty file (fails closed at load,
  but exit authority is lost).
- Minor M2: `BotScopedClient` subtracts a total-based baseline from `available`; the owner's own
  coins on hold shrink the bot's free balance and can turn a real exit into a "dust" notice
  (`baseline.py` ~93, `live.py` ~687).
- Minor M3: any `UNKNOWN` order on any pair blocks exits on all pairs (`live.py` ~671);
  conservative and per policy, record it in the runbook.

Release verification (`release_agents.py`: digest-named artifacts re-verified after parse,
pipeline bound to candidate) and the deploy stack guard (`ASUS_DEPLOY_ARMED` +
`ASUS_TRADING_DEPLOY_ARMED`) showed no finding. One batched fix of C1/I1/I3 (+ owner decision on
I2) then delta-only re-review, per AGENTS.md.

## Fix cycle — batched fix of the first review (2026-12-07)

Actor: claude-code (Opus 5.5), the same session that wrote the review above, on the owner's
explicit instruction ("kerjakan semua yang masih menjadi masalah"). Because reviewer and fixer are
the same session here, **the delta re-review must be done by a different reviewer**; status stays
REVIEW.

- C1/I1 (root, shared): `OmsStateMachine` allows `NEW -> REJECTED` (a `NEW` order never reached
  the venue: `SUBMITTING` is persisted before any network call). `LiveTrader.sync()` now runs
  `_release_undispatched()` before exits/entries: every `NEW` order is rejected `NOT_DISPATCHED`
  unless it belongs to an approved, unexecuted, unexpired proposal (those are still retried).
  Tests: `test_a_failed_read_while_exiting_does_not_disable_the_stop`,
  `test_an_entry_never_dispatched_is_released_after_its_proposal_expires` (RED → GREEN).
- I2 (owner decision 2026-12-07, Risk Policy §16): `RiskEngine.kill_switch_reason()` reads the
  recorded reason; `_exits_allowed()` keeps exits running for `AUTOMATIC_HALT_REASONS`; owner /
  unknown / unreadable reasons and mode `HALTED` still stop exits. Tests:
  `test_an_automatic_kill_switch_still_lets_the_stop_out` (new),
  `test_the_kill_switch_stops_even_exits` (unchanged, still GREEN).
- I3: trading stack publishes no TCP port; nginx listens on `unix:/run/console/console.sock`
  (bind-mounted from `/run/indodax-console`, socket created 0755 by the root master, so only
  root/tailscaled can connect); stale socket removed at start; the deploy health check for the
  trading stack probes inside the stack; the runbook gives the `tailscale serve … unix:` command,
  marked UNVERIFIED on the ASUS Tailscale version (do not run the trading stack if unsupported).
  Test: `test_trading_console_is_reachable_only_through_a_root_only_socket`.
- M1: `ExitBook.save` / `BaselineStore.save` fsync before replace. M2: exits sell the bot-scoped
  `total` (no bot order rests on the pair at that point); test
  `test_the_owners_coins_on_hold_do_not_shrink_the_bots_exit`. M3: recorded in the runbook.

Evidence (Windows, Python 3.12, `C:/Users/User/miniconda3/envs/ML/python.exe`): live trader 29
passed; deploy artifacts 9 passed; gate `tests/unit/lab/{execution,control,risk,runtime}`
`tests/integration tests/architecture tests/security` 1273 passed, 7 skipped (pre-existing
Windows symlink / Linux `/proc` skips; confirm on CI 3.11 Linux); strict ruff clean on touched
files; `ruff --select=E9,F63,F7,F82` repo-wide clean. Not verified: Docker build/run of the socket
layout and Tailscale Serve `unix:` support (no Docker here; ASUS stays read-only for this).

## Delta re-review 1 (2026-12-07) and I3 follow-up

Independent subagent delta re-review of `ebee997`: **DELTA-BLOCKING**. C1, I1, I2, M1, M2 FIXED,
M3 documented. I3 NOT FIXED: nginx `chmod`s every unix listen socket 0666
(`ngx_open_listening_sockets`) and Docker creates a missing host bind dir 0755, so any host user
could still connect with a forged header; the "0755 / root-only" claim above was false. Minor: a
`/run/console` bind under the `/var/run` tmpfs may be hidden (unstable mount order); the `oms.py`
comment overstated the SUBMITTING invariant.

Follow-up (same fixer session): the socket moved to a named volume `indodax-trading-console`
mounted at `/console` (not under any tmpfs). Its host path is under `/var/lib/docker`, which is
`0710 root:root` on ASUS (read-only check 2026-12-07: a non-root `stat` of
`/var/lib/docker/volumes` is denied), so the directory is the access boundary regardless of the
socket's 0666. Tailscale on ASUS is 1.104.6 and `tailscale serve --help` documents `unix:`
targets. The runbook adds a non-root negative check. The `oms.py` comment is scoped to
`OrderRouter`. Deploy artifact test updated (named volume, `name:`, `/console` listen, no ports);
48 passed (deploy artifacts + OMS + live trader). Still not verified: a real Docker run (socket
creation inside the volume, health check output). Needs a delta re-review of this follow-up.

## Delta re-review 2 (2026-12-07): DELTA-PASS

Independent subagent re-review of `931b88a`: **I3 FIXED** (named-volume socket behind the
`0710 root:root` data root; no published port; trader API only on the container's loopback; the
identity header is trusted only from the nginx socket peer). No Critical/Important. 48 passed.
Minor backlog (not fixed, per AGENTS.md):
- M-a: runbook hardcodes `/var/lib/docker`; derive it with
  `docker volume inspect -f '{{.Mountpoint}}' indodax-trading-console` and check the data root
  mode there; the non-root negative check cannot tell "denied" from "wrong path".
- M-b: the deploy artifact test should also assert the volume has no `driver`/`driver_opts`
  (a bind-backed volume would reopen the 0666 exposure).
- M-c: runbook line "console read-only memakai port yang sama" is stale (trading has no port).
Unverified without Docker/ASUS: socket creation under `read_only`/`cap_drop: ALL`, the real data
root and its mode, Tailscale stripping client `Tailscale-User-*` headers, health-check output.

Review outcome: findings C1, I1, I2, I3 closed; PM-10 code is review-passed for the reviewed
scope. Not admitted to `sprint-manifest.json` (coordinator path). This is not authorization to
deploy the trading stack: L4 and G0-G7 still apply.
