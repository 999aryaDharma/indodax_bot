# Isolated local application preview

This connects the Production console, durable Research catalogs/workbench/lifecycle and local System diagnostics on your machine. It is **not a deployment qualification**: nothing here proves Production readiness.

## One command

Use the project's interpreter (`C:/Users/User/miniconda3/envs/ML/python.exe`, Python 3.12.13; plain `python` here lacks PyYAML/pyarrow) from the repository root:

```powershell
& C:/Users/User/miniconda3/envs/ML/python.exe scripts/dev_stack.py                      # Production read-only preview
& C:/Users/User/miniconda3/envs/ML/python.exe scripts/dev_stack.py --production demo    # FAKE Production sources, every workflow
& C:/Users/User/miniconda3/envs/ML/python.exe scripts/dev_stack.py --production live    # REAL read-only account + LOCAL sandbox controls
```

It starts Production (8120), Research (8121), System (8122) and the UI (5177), points the frontend proxy at exactly those ports, seeds a **fresh** Research state root (`.local-app/research`, never wiped), waits until every service answers and stops only its own processes on Ctrl+C. Busy ports are reported, never freed (`--production-port/--research-port/--system-port/--ui-port` to change them, `--no-seed` to skip seeding, logs in `%TEMP%/indodax-local-app/logs`).

Open `http://127.0.0.1:5177/production/operations`, `/research/experiments`, `/system/infrastructure`.

### What each Production mode shows

| Mode | Balances, open orders, fills | Guarded commands |
|---|---|---|
| default preview | unavailable unless view keys are in the environment | not enabled (read-only) |
| `--production demo` | **invented** demo data (`X-Indodax-Demo: fake-sources`, console banner) | local sandbox |
| `--production live` | **your real account**, read-only: balances (`getInfo`), open orders, fills of the last ~7 days for held assets | **local sandbox**: pause, resume, kill switch, allocation and adoption change local state only |

`live` is the mode for testing every feature against your real balances while nothing can reach the exchange:

- Credentials come from `INDODAX_VIEW_API_KEY`/`INDODAX_VIEW_SECRET_KEY` (preferred, view-only) or `INDODAX_API_KEY`/`INDODAX_SECRET_KEY`, taken from the process environment first and then `.env` (`--env-file` to change it). Only those four names are read, only the Production backend process receives them, and values are never printed or logged.
- The Indodax client used here has no method that places or cancels an order or withdraws; it only knows `getInfo`, open orders and trade history. Even so, prefer a view-only key.
- The console shows a **LOCAL SANDBOX** banner and every response carries `X-Indodax-Local-Sandbox`. Displayed balances are real; the controls are not.
- Orders, positions, reconciliation, release and audit stay **UNAVAILABLE** because there is no local authority for them; nothing is invented. `resume` stays blocked (no risk-valuation authority).
- Adoption proposals and approvals read your real account and open orders and are stored in a temporary local database. Use a small test quantity.

Demo mode never reads credentials and cannot be combined with `--api-key`/`--live`.

## Two environments, one toggle

The sidebar has an **Environment** toggle, `Main | Research`. It shows only the active environment's menu, so the Research Workbench cannot be reached from Production Main's sidebar and vice versa; the shared System console (Infrastructure, Logs, Settings) stays in both. The toggle remembers the last page of each environment, and Ctrl/Cmd+K can still jump anywhere (the toggle follows the page you land on).

- **Main** (Production): Live Agents, Approvals, Portfolio, Positions, Orders, Fills, Risk, Reconciliation, Indodax, Releases, Audit, Operations.
- **Research** (Workbench): datasets, pipelines, strategies, models, experiments, backtests, candidates, tournament, shadow agents, portfolio shadow, promotions.

## Agents and approvals (Main)

- **Live Agents** lists the strategy agents grouped by pair, with their analysis stack (`TA`, `TA+ML`, `TA+DL`, `TA+ML+DL`; `UNKNOWN` when the source does not say), status, holding and pending approvals. Several agents may appear under one pair; the console never hides one. Note that the Production lifecycle (`ADR-010`) currently enforces *exclusive* pair ownership, so the real registry will not report two agents on one pair until a decision changes that. Only `--production demo` and the sandbox below show that case.
- **Approvals** shows each proposal an agent wants to place with its full plan: entry, quantity, notional, stop loss (and distance), take profit, risk if stopped, reward:risk, rationale and a countdown. Approve or reject needs an operator reason (8+ characters) and a confirmation; the decision is bound to the exact proposal hash you reviewed, so a changed plan cannot be approved by mistake. A proposal without a plan says so and never shows an invented stop loss. The menu item shows the pending count.
- The same decision authority backs **Telegram**: the first decision wins, whichever channel it came from.

### Try it locally (live account, sandbox decisions)

`--production live` has no real agents, so the sandbox lets you inject pretend agent signals. They create proposals only; nothing reaches the exchange.

```powershell
$body = '{"pair":"btc_idr","side":"buy","quantity":"0.0001","entry_price":"1000000000","stop_loss":"980000000","take_profit":"1040000000","strategy_id":"local-ta-ml","agent_kind":"TA+ML","rationale":["Breakout above 4h range"],"ttl_seconds":900}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:5177/api/v1/production/sandbox/simulate-signal -ContentType 'application/json' -Body $body
```

Then open `/production/approvals`. `--production demo` comes with ready-made agents and proposals.

### Telegram approvals (optional)

Create a **separate** bot with BotFather (do not reuse the legacy bot: Telegram lets only one process poll a bot, so sharing its token would steal the legacy bot's updates), then set before starting the stack:

```powershell
$env:INDODAX_APPROVAL_BOT_TOKEN = '<token of the new bot>'
$env:INDODAX_APPROVAL_CHAT_IDS  = '<your numeric Telegram id>'   # comma-separated allow-list
```

Both are required; the legacy `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` are never read and nothing is read from `.env`. Each pending proposal is sent to the allow-listed chats with its plan and ✅/❌ buttons (marked SANDBOX locally). Unknown users and chats get no reply and change nothing; the token is redacted from every message and error.

## Tournament and Indodax health

- **Tournament** has two arenas, `Live shadow` and `Experiments`, and every board is **per pair**: shadow cohorts are grouped by their pair (a cohort without a pair is listed separately as not fairly comparable), and experiments only share a board when they trade the same single pair on the same dataset. Experiment PnL is *gross realized* PnL because no fee schedule is bound to trial results yet, and rank is evidence for review, never a promotion decision. `Cohort registry` opens the older cohort list and qualification actions.
- **Indodax** (Venue) shows request count, errors, error rate, latency and last success/error that this process actually observed over its own calls. It makes no extra calls, an idle window reads `NO OBSERVATIONS`, and the API key's permission scope is `UNAVAILABLE` because Indodax does not expose it.
- **Operations** gains *Reset Kill Switch* while the switch is engaged: it requires typing `RESET`, fresh healthy reconciliation, zero UNKNOWN orders and a verified mode journal, and it never resumes trading. In `live` it is BLOCKED (there is no local reconciliation authority); `demo` shows the success path.

## Verify the running stack

```powershell
Set-Location frontend
$env:LIVE_STACK_URL='http://127.0.0.1:5177'
npm test -- live-smoke        # renders every route against the live stack; fails on any error state
```

Without `LIVE_STACK_URL` the smoke test is skipped. If a page fails, the message names the route and the error text; check `%TEMP%/indodax-local-app/logs/<service>.log`.

## Manual start (only if you need separate terminals)

## Prerequisites

Use the project's installed Python dependencies and frontend dependencies. The verified Windows interpreter is `C:/Users/User/miniconda3/envs/ML/python.exe` (Python 3.12.13). Plain `python` on this machine points to a different environment missing PyYAML/pyarrow; do not use that interpreter for these commands. No credentials or `.env` file are needed.

Run from the repository root (APP-04…APP-13 are integrated here; worktrees are no longer required). Open four PowerShell terminals. These ports must be free; do not stop unrelated processes to free them. Port mismatches between the frontend proxy and the backends are the usual cause of `ECONNREFUSED` proxy errors, which is why `dev_stack.py` exists.

## Start

Terminal 1 — Production **preview**, no real account or controls:

```powershell
$env:PORT='8120'
& C:/Users/User/miniconda3/envs/ML/python.exe scripts/dev_server.py
```

Terminal 2 — Research, its own new local state directory:

```powershell
& C:/Users/User/miniconda3/envs/ML/python.exe scripts/dev_research_server.py --port 8121 --state-root D:/bot-trading/.local-app/research
```

Keep this directory separate from every Production/runtime database. Registries start genuinely empty; no sample accounts, strategies, models or datasets are silently seeded. Existing durable pipeline drafts reopen from the same Research root. Unsupported mutable collection endpoints return `503 RESEARCH_SOURCE_UNAVAILABLE`, not fabricated execution.

Terminal 3 — System, GET-only local process evidence:

```powershell
& C:/Users/User/miniconda3/envs/ML/python.exe scripts/dev_system_server.py --port 8122
```

Terminal 4 — frontend:

```powershell
Set-Location frontend
$env:BACKEND_PORT='8120'
$env:RESEARCH_API_PORT='8121'
$env:SYSTEM_API_PORT='8122'
npm run dev -- --host 127.0.0.1 --port 5177 --strictPort
```

Open `http://127.0.0.1:5177/research/datasets`. Defaults without overrides are Production 8001, Research 8101 and System 8102. The three backend ports must differ. Proxies apply only to API prefixes; browser `/research/...` deep links serve the app, not API JSON. Stop only these terminals with Ctrl+C.

## User test checklist

- [ ] Open/reload `/research/datasets`, `/research/pipelines` and `/system/infrastructure` directly.
- [ ] Use Research navigation, browser Back/Forward and System navigation. No Production account values appear in Research/System.
- [ ] Empty catalogs show no records. Unconfigured experiment/paper sources show an error/unavailable state, never successful execution.
- [ ] System infrastructure reports its actual API process; feed/host/backup readiness stays unavailable without an authoritative source.
- [ ] Stop only the Research terminal. Click Refresh on datasets: error and explicitly STALE last-known results remain. Restart with the same root, then Retry: error/STALE clear.
- [ ] Switch light/dark, reload, inspect at browser zoom 100%; body type is 16px. Narrow-window navigation remains usable.
- [ ] Production preview shows account data unavailable and offers no live mutation authority.

## Verification commands

```powershell
Set-Location frontend
npm test -- --maxWorkers=1
npm run typecheck
npm run build
```

Backend checks use the existing offline test environment and temporary databases, never this running Research root or live databases. APP-04 handoff records the exact commands, source revisions, skips and limitations. Do not infer Production readiness from this preview, test data, rank or a healthy local process.


## Live shadow feed (Research, public data only)

`python -m indodax_lab.cli.shadow --research-root <research root> run --pairs btc_idr,eth_idr --interval 1h --max-seconds 3600` feeds **closed** public candles into every RUNNING agent whose manifest declares `canonical_feed_identity = indodax:public:BTC/IDR:1h` (and the matching pair). It needs no credentials and places no orders.

- A run must be bounded (`--max-cycles`, `--max-seconds` or `--max-requests`); it stops with a named reason and on Ctrl+C / SIGTERM.
- A durable cursor (`feed_state.json` in the agents root) means a restart neither replays nor skips bars. A pair with no RUNNING agent costs no request, and a failing source backs off exponentially without advancing the cursor.
- Exact response bytes are kept under `--wire-root` (default `<root>/wire`) before parsing.
- `--root <agents root>` registers no behavior, so agents **advance coverage only** (no intents, no trades). `--research-root <research root>` instead composes each agent from its candidate: candidate (lineage-verified) → runtime plan → published pipeline → strategy component → `CandidateRuntime.evaluate`, exactly as an experiment does. A missing link halts that agent (`AGENT_BEHAVIOR_UNRESOLVED`); it never degrades to a no-op. The seeded synthetic dataset triggers no C07 entries, so signal *production* is demonstrated only as identical decisions to the experiment path, not yet on live data.
- `deploy/lab-shadow.service` runs this feed in 24 h bounded runs and restarts it.

## First launch: what gets registered from this machine

`dev_stack.py` runs `scripts/bootstrap_first_launch.py` and `scripts/train_first_models.py` before the services start (idempotent; skip with `--no-seed`, or use `--synthetic-seed` for the old fake demo lifecycle). Nothing touches Production state, credentials or the network.

| Kind | Registered | Source |
|---|---|---|
| Datasets | BTC/IDR and ETH/IDR 1h (Q4 2025), BTC/ETH/SOL 5m (Dec 2025) | real partitions in `lab-data-*`, published through the real collector (wire record, quality report, hashes). `--full` registers the whole history (experiments then take longer: about 7 ms per 1h bar, 34 ms before the replay speed-up) |
| Strategies | C01, C02, C03, C05, C06, C07, C09 and S02 on BTC, ETH and SOL (24 manifests) | the components the Research runtime can run end to end (`strategies/store.py: RUNNABLE_COMPONENTS`) |
| Pipelines | one published technical pipeline per strategy | `pipe_<pair>_<component>` |
| Models | `M01_btc_idr`, `M01_eth_idr` (logistic, `portable_bundle_json_v2`); `M06_btc_idr`, `M06_eth_idr` (isolation-forest anomaly gate, `tree_ensemble_json_v1`); `M03_<pair>` (random-forest regime gate on a stated forward-return regime label, P(bull) is the veto score); `M05_<pair>` (meta-label TAKE/SKIP filter trained on C02's own trade outcomes; gates only C02); `M02_btc_idr`, `M02_eth_idr`, `M02_sol_idr` (the trained v2 XGBoost files converted, not retrained, `xgboost_ubj_v1`); with `train_first_models.py --dl`, `D03_<pair>` (the repo's ResNet-LSTM converted to `onnx_v1`) | M01/M06 trained from the real 1h candles (train 2021-2023, 2024 calibration, **2025 sealed**; M01 BTC AUC about 0.54, ETH about 0.51: weak, reported as is); M02 from `models/artifacts` with parity vectors from real feature rows |

Not registered, and why (see the Models page, or `GET /research/catalog`, which now says `RUNNABLE`, `REGISTERED_NOT_RUNNABLE`, `CONVERTIBLE_NOT_REGISTERED` or `NOT_CONVERTED` per artifact): the v2 `d03`/`d04` pair checkpoints (weights only; architecture and preprocessing unrecorded, reported AUC not replicated) and every pickled checkpoint; `m02_xgboost_omni_cross_asset_v2` (no sidecar with its features); M04 (a quantile pair: risk and sizing input, never a veto); R01 (a feasibility spike that its own contract forbids from export or live execution); the strategies below that need inputs the bar replay does not have: C04, C11, C12 (rank several pairs; the runtime replays one), C08 (daily/4h EMA periods undefined in its spec), C10 (needs a causal regime source; C07 abstains for the same reason), S01/S04/S05/S07/S08 (order book, depth or spread), S03 (a pump-manipulation flag with no governed source), S06 (listing age and bar completeness context). `GET /research/catalog` names the blocker of each. First launch also publishes `pipe_<pair>_<component>_<model>` gated pipelines for every runnable veto model of the two original technical strategies (C02, C07); M05 gates only C02 (its manifest binds `base_strategy: C02` and the plan compiler refuses it elsewhere). Any other strategy can be gated in the Composer with the other models.

**A registered model is executable as a veto** (ADR-015): put it on a pipeline as `TA -> gate_veto <- ml`, with the threshold in `ensemble_parameters.veto_threshold` (a soft-vote ensemble of two or more models uses its own `threshold`; first launch publishes `pipe_<pair>_<component>_<model>` pipelines for every runnable veto model). The gate can only remove the technical strategy's entries; it never adds one, never changes size and never gates exits. A missing or failing model, a feature-schema mismatch, a model slower than the inference budget or a bar inside the model's warmup produces no entry with a named reason (`MODEL_GATE_BLOCKED`, `MODEL_FEATURES_WARMUP`, `VETOED`, `RUNTIME_MODEL_OVER_BUDGET`...), never a silent technical-only entry; every decision is kept as `gate_audit` in the run's evidence. Models read a long causal window (400 bars for the tabular features, 800 for the legacy XGBoost ones: recursive indicators differ from the training values by 5e-2 at 60 bars and 2e-9 at 400), so a gated run is about 1.7x to 2.1x slower than a technical-only one.

**Model isolation and incident escalation.** Long-lived agents run their models in a worker process under a 250 ms per-call deadline and a 512 MiB resident-memory ceiling (`MODEL_ISOLATION=off`, `MODEL_DEADLINE_MS`, `MODEL_MEMORY_MB`); a breach is a named block with no entry. Incidents the console observes (reconciliation mismatch, kill switch, halt, unknown orders, degraded venue or market data, risk limit) are escalated through the approvals Telegram bot when it is configured: from `CRITICAL` (`INDODAX_INCIDENT_MIN_SEVERITY`) they are sent once to the allow-listed chats with an acknowledge button, re-sent every 10 minutes (`INDODAX_INCIDENT_ESCALATE_AFTER_MIN`) up to 3 times (`INDODAX_INCIDENT_MAX_ESCALATIONS`) while open and unacknowledged, and followed by one closing message when the condition clears (`INDODAX_INCIDENT_ESCALATION=off` disables it). Delivery and acknowledgement are stored as evidence and shown per incident in the Incident Center; no email service is used. The demo stack never escalates its seeded incidents; the live stack does.

Measured on the real BTC/IDR 1h Q4 2025 window with C02 (technical only: 162 orders): `M01_btc_idr` gives 159 / 34 / 0 orders at thresholds 0.01 / 0.40 / 0.55; the converted `M02_btc_idr` 141 / 14 / 0 at 0.01 / 0.40 / 0.45; the repo-trained `D03_btc_idr` (ONNX, 24-bar sequences) 152 / 101 / 4 at 0.01 / 0.35 / 0.45. The lowest threshold still loses the entries that fall inside a model's warmup. Sealed-2025 AUC is only about 0.51 to 0.56, so this shows the mechanism works, not that a veto improves results.

The Workbench graph is interactive: pick a node or a palette item to open its inspector, start from EXPERIMENT (name, seed, cash).
