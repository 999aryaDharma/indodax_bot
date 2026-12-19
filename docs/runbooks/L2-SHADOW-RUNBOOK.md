# Runbook: L2 homelab shadow on ASUS

Status: **DEPLOYED on ASUS 2026-12-07 ~11:58Z** (owner decision, repo `faceddc`). Research root =
restore version `547404fe…` under `/srv/storage/trading-bot/research-versions/versions/` (same hash
as the dev rehearsal), bundle `staging/lenovo-20261207T115509Z`. First cycle: 303 events, feed
cursors at the 12:00Z bar, RSS ~236 MB of 384, no restart/OOM. Agents' own `cursor` column is
written at checkpoint, so `list` may show `None` mid-run; `agents/feed_state.json` shows progress.
**Correction ~14:40Z:** that first run was invalid. The image had no `configs/`, so every agent
failed `STRATEGY_CONFIG_NOT_FOUND` on every event and the feed swallowed it (0 events in every agent
store). Fixed in `deploy/phase1/Dockerfile` (+ the feed now logs agent faults). The empty stores and
feed cursor were reset and L2 restarted: 100 warmup events per agent, ETH 6 / SOL 2 virtual orders.
Forward evidence counts from this restart. Check health with
`docker exec indodax-shadow-shadow-1 python -c ...` counting `events_inbox` per store, not `list`.

**2026-12-08: model-gated agents added.** Research root is now restore version `6b252d68…`
(ASUS root backed up, restored on Lenovo, then `install_models.py` + `mvp_flow.py --models-only`,
then backed up and restored on ASUS). 17 agents:
- the 3 TA candidates;
- 14 model-gated ones: C02/C07 per pair × M01/M02/M06 (SOL: M02 only); cohort `cohort-ml-<pair>`.

Every gated backtest is net-negative after fees. 2024 in that window was the models' calibration
year, so the backtest is optimistic. Shadow cap is 2g (one sandboxed model worker per gated
agent) and warmup is 400 bars (the gate needs 400 contiguous bars).

Fixed on the way:
- `agent-mvp-eth-c02` v1 halted on a duplicate simulator fill id after a restart. It is
  retired, and v2 runs the same candidate.
- The gated v1 agents had only a 100-bar warmup, so they could not decide. They are retired, and
  v2 replaced them.

The shadow tournament (Research → Tournament, Shadow arena; 6 cohorts `cohort-mvp-<pair>` and
`cohort-ml-<pair>`) reads each agent's RUNNING version and computes return, drawdown and closed
trades from the agent's own store (`paper/agent_evidence.py`, read-only). Bars that closed before
the agent's first event are warmup: the virtual trades on them are not counted as trades, but a
position opened in warmup and still held is in the starting equity, so its later price moves and
its forward exit count in return and drawdown. Since
2026-12-08 ~12:30Z every simulated fill pays the schedule's taker fee (`configs/costs`, buy
0.2111% / sell 0.4211%; `run` refuses to start if the schedule cannot be read). Since the
2026-12-08 evening redeploy a live fill takes the taker VWAP of the public Indodax book at that
moment (`SimulatorVenueAdapter(book=...)`), so slippage is measured, not assumed; an unreadable book
refuses the fill. Until 2026-12-10 "live" was judged by the order's creation time, which the feed
stamps with the fetch time, so warmup BUYs on days-old bars filled at the current book (audit C1):
evidence from before that fix has wrong warmup fill prices. Now "live" means the bar closed at most
`LIVE_BAR_AGE` (10 min) before the fill; older bars (warmup, catch-up after an outage) fill at the
bar price. Agents on one pair share one book request per bar (`cli.shadow.shared_book`).

Forward evidence (`forward_evidence`) also reports `catch_up_bars` (forward bars processed more than
10 min after they closed) and `catch_up_trades` (trades with an end on such a bar, left out of
`closed_trades_count`), plus `code_version` and `code_segments`: each image carries its commit
(`GIT_SHA` build arg, OCI label `org.opencontainers.image.revision`, env `GIT_SHA`), the feed records
in `agents/agents.sqlite` table `agent_code_versions` the first bar each commit processed per agent,
and the evidence splits forward bars and counted trades (by entry) by commit. An image built without
the arg records `unknown`. A missing hour between two closed bars is logged (`feed gap`), returned in
the cycle report and kept as the agent's `coverage_gap`; no bar is invented.

The System API page `/api/v1/system/shadow` (source `research.shadow-health`, needs
`SHADOW_AGENTS_DIR`, set in the trading stack's `system-console`) shows each agent's lifecycle and
incidents and each pair's last bar age: WARN when a pair has no new bar for more than 2 intervals or
an agent is HALTED, UNAVAILABLE when `agents.sqlite` or `feed_state.json` is missing.

**TA+DL (2026-12-08):** D03 ResNet-LSTM ONNX gates for BTC and ETH (sealed-2025 AUC 0.56 / 0.51)
were trained on Lenovo (`train_deep_model` in `scripts/train_first_models.py`), packaged, installed
in a restored copy of this root, and `mvp_flow.py --models-only` added only the new C02/C07 × D03
agents (cohort `cohort-dl-<pair>`); existing agents are skipped. The image now carries
`onnxruntime`.

**SOL raised to 10 agents (2026-12-20):** C02 × M01/M06/D03 and C07 × M01/M06, chosen before any result
was seen (C07 × D03 left out so SOL matches ETH at 10). The models were trained on Lenovo from 1h bars
resampled from closed 5m bars: sealed-2025 AUC 0.53 (M01) and 0.51 (D03), near random. Backtests
2024–2025, marked at the last close, taker fees at the unverified historical rates (`configs/costs`):

| Agent | Orders | Before fees | After estimated fees |
|---|---|---|---|
| C02 + M01 | 957 | −2.5% | −87% |
| C02 + M06 | 1037 | +8.4% | −86% |
| C02 + D03 | 881 | +3.2% | −76% |
| C07 + M01 | 8 | −1.0% | −1.6% |
| C07 + M06 | 6 | −0.6% | −1.1% |

Holding SOL returned +31% over the same window. No edge: these agents run for forward evidence only.
Cohorts `cohort-ml-sol_idr-20261219` and `cohort-dl-sol_idr`. Running agents: BTC 11, ETH 10, SOL 10.

`docker logs indodax-shadow-shadow-1` shows one line per cycle that published bars or failed
(quiet polls are not logged); `errors` there names the failing pair and step. Each event's
model-gate decisions are kept in the agent store's snapshot (`state_snapshots`, key `gate`).
A daily verified bundle of this root goes to `/srv/storage/trading-bot/backups/research`
once the owner has run `install-backup-timer.sh`.

Portfolio Shadow is one run by design: the exact
Production set (BTC-C07, ETH-C02, SOL-C02) on one shared pool, replayed over history.

To add agents later, run the backtests on Lenovo and merge only the results:
[OFFLOAD-TO-LAPTOP](OFFLOAD-TO-LAPTOP.md). The shadow feed stays up and warms up a late agent by itself.

L2 = the owner's candidates (BTC-C07, ETH-C02, SOL-C02) run as forward shadow agents on live
**public** 1h closed bars, each with a virtual IDR 500,000 wallet. No key, no Production state, no
order. This is the only source of G3 forward evidence (>= 90 days AND >= 100 closed trades per
unchanged candidate): the clock starts when this runs, not before. The candidates have **no edge**
in the 2024-2025 backtest (MVP-02 §2); L2 measures them, it does not endorse them.

## Preconditions

- QA-03 AC6 finished and recorded (never start a workload during a qualification window).
- Owner permission for this host action (given 2026-12-07: "gas, berarti deploy l1 l2").
- `/srv/storage` has space; the shadow stack is capped at 384 MB and 0.5 CPU.

## 1. Dev machine: build and rehearse the research root

```bash
python scripts/mvp_flow.py --state-root .local-app/mvp-research
python -m indodax_lab.cli.backup_state --source .local-app/mvp-research --out-root staged-l2 --host lenovo
```

Rehearse what ASUS will do: restore the bundle into an empty temp root, then
`python -m indodax_lab.cli.shadow --research-root <published root> list` shows three RUNNING
agents and `... run --pairs btc_idr,eth_idr,sol_idr --interval 1h --max-cycles 1` ends `ok: true`.

## 2. Transfer and restore on ASUS

Copy the one bundle directory (`staged-l2/<bundle>/`) to `/srv/storage/trading-bot/staging/`.
The restore verifies every checksum and publishes one immutable version:

```bash
sudo install -d -o 10001 -g 10001 /srv/storage/trading-bot/research-versions
cd <repo>/deploy/phase1
export INDODAX_RESEARCH_DIR=/srv/storage/trading-bot/research-versions   # only for this step
docker compose -f docker-compose.shadow.yml build
docker compose -f docker-compose.shadow.yml run --rm --no-deps \
  -v /srv/storage/trading-bot/staging/<bundle>:/bundle:ro \
  -v /srv/storage/trading-bot/research-versions:/out \
  shadow python -m indodax_lab.cli.restore_state --bundle /bundle --target /out
```

It prints `{"ok": true, "restored_root": "/out/versions/<hash>", ...}` (exit 2 with a named error
for a checksum mismatch, or for a target that holds anything other than earlier restores:
`versions/` and `active.json`). A crash mid-restore can leave `/out/.active-<hex>.tmp` (and, under
`versions/`, a `.staging-<hash>-<hex>` directory): neither is ever active. Delete them by hand
before the next restore (a leftover `.active-*.tmp` makes the CLI refuse the target as
`TARGET_NOT_EMPTY`); never delete `active.json` or a finished `versions/<hash>`.
The printed `restored_root` is the research root:
`export INDODAX_RESEARCH_DIR=/srv/storage/trading-bot/research-versions/versions/<hash>`.

**Context window change (2026-12-10).** `cli.shadow run` now fetches 400 days of causal context by
default (was 240). The daily regime of C07/C10/S06 agents (and C13) can differ from what the
240-day window gave, so the first shadow deploy with this code starts a new evidence segment for
those agents: do not join their forward evidence across that deploy.

## 3. Start and verify

```bash
sh compose-up.sh docker-compose.shadow.yml    # GIT_SHA from REVISION (filled by git archive) or this checkout's HEAD[-dirty]
docker compose -f docker-compose.shadow.yml logs -f shadow     # first poll within a minute
docker compose -f docker-compose.shadow.yml run --rm --no-deps shadow \
  python -m indodax_lab.cli.shadow --research-root /research list   # cursors advance hourly
docker stats --no-stream                                        # stays under 384 MB
```

Put `INDODAX_RESEARCH_DIR` in `deploy/phase1/.env` on the host so a restart uses the same root.
The run is bounded (24 h) and `restart: unless-stopped` starts the next day's run. Stop with
`docker compose -f docker-compose.shadow.yml down` (SIGTERM, flushes at a poll boundary).

## Rollback

`down` the stack. The research root is the only thing written; the staged bundle stays as the
source. Nothing in Production state, keys or the console stacks is touched.

## Seeing it in the console

The trading stack (`docker-compose.trading.yml`) runs `research-console`: the Research Workbench
API over the same root (`INDODAX_RESEARCH_DIR`), GET/HEAD only, no credentials, no Production
state, no resumption of orphaned experiments. nginx forwards `/api/v1/research/` to it only after
the trader's identity check passes (`auth_request`), so the Research pages (Agents, Candidates,
Experiments, Tournament, Portfolio Shadow) show the L2 evidence. If it is down, only those pages
fail. The shadow feed stays the only writer of the agent stores.
