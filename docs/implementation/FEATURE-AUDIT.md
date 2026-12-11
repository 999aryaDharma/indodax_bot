# Feature audit: docs and manifest → code → running system

Date: 2026-10-02. Method: `docs/sprints/sprint-manifest.json` (the status authority) was read mechanically (148 sprints), every file a sprint names was checked for existence, the full test suites were run (backend 2494 passed / 6 skipped, frontend 305 passed / 32 skipped), entry points and service units were searched for what actually *runs*, and the research API was driven end to end on a seeded temporary root. Nothing was read from `.env`, no order was placed, and `asus-server` was not touched.

> **Correction 2026-12-10 (audit, read-only ASUS inspection).** Several "not built / not running"
> statements below are no longer true; they are kept as the 2026-10-02 record. Now true:
> the Production agent runtime exists (`runtimes/production/{live,trader}.py`, sprint PM-10,
> status REVIEW, no independent merge review) and composes closed bar → candidate → Risk Policy
> sizing → proposal → owner approval → `TradingPipeline` → Indodax venue → ledger/OMS/reconciliation.
> It is deployed on ASUS (`deploy/phase1/docker-compose.trading.yml`) in MANUAL_APPROVAL and was in
> RECOVERY (never resumed) from 2026-12-07 at the audit. The L2 shadow feed runs on ASUS
> (`docker-compose.shadow.yml`, 26 agents) with 1 closed forward trade fleet-wide. The bare-metal
> `deploy/lab-*.service` units were deleted 2026-12-10 (superseded by `deploy/phase1`). None of
> this is "production ready": no candidate has shown an edge after fees, G3 is not met, the venue
> facts (J4) are unproven and the trader is in RECOVERY.

## Verdict in one paragraph

The **libraries are real and tested**: the manifest's 145 DONE sprints are backed by code and passing tests. What does **not** exist is the long-running system that wires them together. There is no process that runs strategy agents against a live feed, turns signals into approval proposals, and (after approval) sends orders through the Production pipeline. So "feature X works" is true as a tested component, but the end-to-end behaviours the owner described (24/7 agents, Telegram approval of a real signal, live shadow wallets, a live tournament) are **not running anywhere**. Research on historical data does run end to end.

## Evidence by area

Legend: **Component** = code + tests exist and pass. **Wired** = something starts it and connects it to the next stage. **UI/API** = reachable from the console.

| Area (sprints) | Component | Wired / runs as a process | UI/API |
|---|---|---|---|
| Market data: collector, bars, quality, dataset registry (market-data 7, bars, universe, APP-08/09) | yes | `cli/collect_market_stream.py` has a `main`. `deploy/lab-collector.service` points at `indodax_lab.cli.collector`, **which does not exist** | datasets read API/UI |
| Features, labels, strategies C01–C12, S01–S09 (30 sprints) | yes | used by backtests and agents; no live runner | strategies read UI |
| Models M01–M06, R01, ML-01…04, DL/D/F/G (20 sprints) | yes (`m01…m06`, `dl/`, trainer, tuning) | training is offline (Lenovo). **Since 2026-10-03 (ADR-015) registered models run**: M01/M06/M02 (and D03 with `--dl`) are registered at first launch and veto technical entries in experiments (`runtime/model_gate.py`); formats `portable_bundle_json_v2`, `tree_ensemble_json_v1`, `xgboost_ubj_v1`, `onnx_v1`; M03 (forward-return regime label, stated in `labels/forward_regime.py`) and M05 (C02's own trade outcomes, `labels/base_trades.py`) are trained and registered at first launch; M04 is a risk input, not a veto; R01 stays unexported by its own contract | models read UI (RUNNABLE / REGISTERED_NOT_RUNNABLE / NOT_CONVERTED per artifact) |
| Backtest / simulation / experiments (simulation 6, RW3-01, APP-07/11/12) | yes | **works end to end locally**: a validated experiment was run through the API and reached SUCCESS | Experiments, Backtests, Compare (gross PnL; fees unknown) |
| Candidates, promotion bridge (RW4-01, RW9-01) | yes | works through the API on the seeded root | Candidates, Promotions |
| Shadow agents (RW5-01, SHADOW-01…03, RP-01…05) | yes: isolated durable agents, kernel, shared-capital reconciliation | **bounded live feed only [corrected 2026-10-05; prior "no live run" wording was stale]**: `cli/shadow.py` has `list`/`show`/`replay` plus a bounded `run` (`src/indodax_lab/cli/shadow.py:85-98`) feeding public closed bars into `AgentFactory.process`; a run without `--max-cycles`/`--max-seconds`/`--max-requests` is refused (`FEED_UNBOUNDED`, exit 2; `shadow.py:193-199`). Research-only, polled, no credentials/orders. `lab-shadow.service` fixed 2026-10-04 to run bounded `run` (see GAP-REGISTER H1); still no unsupervised 24/7 service | Agents, Portfolio Shadow, Tournament arenas (read) |
| Tournament and qualification (RW5-02) | yes | evidence is recorded by hand/seed; no feed produces it | Tournament per pair (new), cohort registry |
| Jobs and scheduling (JOB-01…03) | yes: leased queue, admission, DAG policy | `ResearchWorker` has **no `__main__`**, so `deploy/lab-worker.service` (`-m indodax_lab.orchestration.worker`) does nothing; `JOB-03` names `cli/schedule_research.py`, absent | none |
| Production core: gate, atomic state, recovery mode, OMS/venue semantics, release provenance (PM-01…05) | yes | `TradingPipeline` is referenced only by its own module and tests: **no service composes pipeline + trading venue + risk + approvals**. A real trading venue client exists (`execution/indodax_trading.py`) but is not started anywhere | Orders/Positions only if an execution store is wired |
| Adoption, allocation, exits, draining (PM-07…09, API-04, UI-03) | yes | guarded commands exist; command store is in memory, audit is a log call | Operations workflows |
| Production read API and Tailscale composition (API-00…03, 07, 08, UI-00…02, UI-09) | yes | **a reviewed composition root already existed**: `runtimes/production/control_plane.py` (CR-20260930). It serves reads only; its operational readers are optional and none is provided | all Production read pages |
| Ops: host profiles, snapshot restore, retention (OPS-01…03) | yes (libraries and scripts) | `deploy/` units are stale (see above); no host has them installed | none |
| CI/security/release evidence (PM-06) | **PLANNED**, not done | n/a | n/a |
| Reporting and Telegram status (REPORT-01/02) | yes: read-only reporter | no sender process; my approval bridge is separate | none |
| Legacy flat bot (`src/main.py`, `ibs.service`) | **removed 2026-12-11** (owner decision) | deleted with its tests, `run_shadow_bot.py` and the old `LiveShadowEngine` | none |

## Manifest hygiene

- 145 DONE, 2 REVIEW, 1 PLANNED (PM-06). 10 sprints list file names that do not exist; most are naming drift (`m03.py` vs `m03_rf_regime.py`), but `UI-01` (`Shell.tsx`, `ContextSwitcher.tsx`), `ML-04`'s `trainer.py`/`train_model.py`, `JOB-03`'s `schedule_research.py` and `SHADOW-01/02`'s `runner.py`/`reconciliation.py` should be reconciled with what really shipped.
- `validate_planning.py` still reports 44 old diagnostics; APP-12/13 code was missing from `dev` until this session and the manifest has not been repaired.
- None of this session's work is independently reviewed (AGENTS.md requires it).

## Corrections to what I said earlier

1. I wrote that there was **no production composition root** and that `create_app(` is only called by dev scripts. That was wrong: `runtimes/production/control_plane.py` is the reviewed composition (API-07/08). I then added a **second, duplicate** one (`api/production_runtime.py` + `cli/production_api.py`) with different environment variable names. It carries two fixes the reviewed one lacks (read-only execution/mode handles, trading-key refusal), but two entry points for the same job is a defect. Recommended: keep `control_plane.py`, port those fixes into it, delete the duplicate. This is not done yet.
2. The homelab plan's gap B1 and `DESIGN-COVERAGE.md` describe the composition root as missing; read them with this correction.
3. The deploy units are not just "assume other layouts"; two of the three reference code that does not exist or does nothing.
4. I wrote that `cli/shadow.py` has no live run (only `list`, `show` and `replay`). Corrected 2026-10-05: a bounded `run` subcommand exists (`src/indodax_lab/cli/shadow.py:85-98`, bound enforced at `shadow.py:193-199`) and `lab-shadow.service` was fixed 2026-10-04 to use it (GAP-REGISTER H1). What remains missing is the supervised long-running service, not any live feed at all.

## Historical scope note (2026-10-05, GAP-REGISTER N3)

The 35-task crosswalk ordering, Task15 WIP notes and superseded Lenovo/ASUS host wording found in older planning files are **[HISTORIS]** provenance, not the current implementation inventory: do not treat them as missing-code lists or as host authority. Current authority is the sprint manifest plus `docs/production/FROZEN-SYSTEMS.md` (see AGENTS.md).

## What it would take to make the owner's described system real

In dependency order; each needs a CR or ADR first (AGENTS.md):

1. A **live feed runner** that feeds the canonical market feed into shadow agents continuously (fixes `lab-shadow.service`, makes wallets, tournament evidence and approvals meaningful).
2. A **Production runtime** that composes agents → signal → plan → approval store → `TradingPipeline` → trading venue → ledger/reconciliation, with a durable command store and audit. This is the largest missing piece and it handles real money.
3. A **worker entry point** and corrected `deploy/` units (collector, shadow, worker, Production API).
4. **Fee binding** for experiments so the Experiments arena can rank on net PnL.
5. ADR for several agents on one pair (ADR-010 currently forbids it).
6. ~~The four BLOCKED frames~~ built (fifth pass) with honest UNAVAILABLE panels: Readiness Gates, Incidents, Live Operations, Factors. What stays open inside them: the scan-loop feed (legacy bot), fundamental and on-chain factor registries, G0–G7 sign-off workflow.
7. PM-06 CI/security evidence, the manifest repair, and an independent review of this session's commits.

## Fifth pass addendum (2026-10-02)

- **Component layer**: the console is built on Cloudflare Kumo (Button, Badge, LayerCard, Table, Tabs, Select, Input, Checkbox, Radio, Banner, Collapsible, Sidebar, Empty) behind `components/{Button,Notice,primitives}.tsx`. Native elements that remain on purpose: `<dl>` fact lists, `<kbd>`, a few row-trigger buttons that carry rich layout, and the crash-screen button in `main.tsx` (the error boundary must not depend on the UI library).
- **Sidebar**: Research is one always-open menu without the System group; Production keeps System. Collapsed Production shows one icon per parent group.
- **New pages**: Factors, Live Operations, Qualification, Candidate Exit (read-only plan), Promotion Request panel (forward-evidence gating).
- **Backtest metrics read model**: `evaluation/trade_metrics.py`; gross only, fees and Sharpe UNAVAILABLE by design.
- Still not independently reviewed; nothing pushed or deployed.

## Sixth pass addendum (2026-10-03, ADR-015)

- **Model veto gate**: `TA -> gate_veto <- model`. A model can only remove technical entries; exits are never gated; an unavailable model, a schema mismatch, a model over the inference budget or a warmup bar yields no entry with a named reason, never a silent technical-only entry. Measured on the real BTC/IDR 1h Q4 2025 window with C02 (162 orders without a model): M01 159/34/0, converted M02 141/14/0, D03 (ONNX, 24-bar sequences) 152/101/4 orders at rising thresholds. Sealed-2025 AUC is only about 0.51-0.56, so the mechanism is proven, not the value of the veto.
- **Formats and feature sets**: four allowlisted loaders (no pickle), two reproducible feature sets (`tabular_bar_v1`, `legacy_shadow_v2`, the latter held equal to the legacy engine by a test). Each non-trivial format carries reference vectors and replays them on every load (`PARITY_FAILED` refuses).
- **Honest exclusions**: the v2 `d03`/`d04` pair checkpoints are weights only; their architecture and preprocessing are unrecorded and the reported AUC could not be replicated from the repo's definitions (best candidate 0.5457 against 0.5472 reported), so they are not converted. Pickled checkpoints are never loaded.
- **Lenovo -> ASUS**: `scripts/package_models.py` / `scripts/install_models.py`, runbook `docs/runbooks/model-promotion-lenovo-to-asus.md`. Read-only check of `asus-server` (2026-10-03): Ubuntu 22.04, Python 3.10.12 without pip, i3-6006U (4 cores, AVX2), 3.8 GB RAM with about 1.9 GB free, no research runtime installed; wheels for onnxruntime and xgboost exist for cp310. Nothing was installed or changed there; latency and memory budgets on that host are still unmeasured (OPS-01/QA-03).
- **Research evidence**: Sharpe is now computed (gross, annualized daily realized returns over the experiment window, UNAVAILABLE under 30 days or without bar times); fills and the window carry market time; agents record recoveries durably and Qualification reads incidents and recovery from the record. Regime coverage, fee/slippage samples and per-candidate incident history remain UNAVAILABLE (no producer exists).
- **Replay**: 4.9x faster (75.6 s to 15.5 s for the same 2208 bars, same 162 orders, identical order ids): replay-durability scratch stores, per-bar digest cache, array indexing, single-pass decision frame, numpy true range, all pinned by golden tests. SOL now has a 1h dataset derived from 5m by a managed resample (complete hours only).
- **Seventh pass (2026-10-03, Phase 5)**: C01, C03, C05, C06, C09 and S02 now run in the Research runtime through a generic feature builder (`backtest/feature_replay.py: STRATEGY_FEATURE_COLUMNS`), governed manifests and seeded per pair; on the real BTC/IDR 1h Q4 2025 window they place 95, 1043, 63, 429, 0 and 16 orders (C02 162); C09's zero is the strategy's own result (no bar had a VWAP deviation of -2% with a non-falling EMA). The catalog names the blocker of every strategy that cannot run (cross-pair ranking, order-book inputs, undefined parameters, no regime or manipulation source). M03 and M05 are trained (sealed-2025: M03 P(bull) AUC 0.55 BTC / 0.50 ETH; M05 AUC 0.56 BTC / 0.54 ETH on C02 signals computed over the runtime's own 51-bar window, base C02 win rate 24-26% and negative mean return, and the filter does not make it positive) and gate real runs (162 orders without a model, 19 with M03 at 0.40, 15 with M05 at 0.30). Settings > Notifications reads the approvals Telegram channel (configuration only, no secrets, no delivery claim) from a System API source. Spacing and radius are on one scale, enforced by a test. Replay speed stays at 4.9x (the stated target was 5x; the remaining cost is the per-decision logic-hash integrity check, state restore and per-bar frame building, none of which can be removed without weakening a guarantee or an architectural rewrite). Statusline: needs an owner choice, nothing changed. The Phase 5 range was independently reviewed once (verdict: with fixes). Fixed with tests: strategies that read their latest eligible row could replay an older bar when the event bar's row was ineligible (the runtime now emits no entry then); M05 was trained on full-history C02 signals instead of the runtime-window ones (retrained; a test pins the equality and shows the populations differ); a model bound to a base strategy (M05 -> C02, `runtime_requirements.base_strategy`) is refused at compile for any other strategy (`MODEL_BASE_STRATEGY_MISMATCH`; roots trained before this change carry no binding); M03 training rows are purged 24 h before 2024. Deferred minors: ADX is computed on the 50-bar window like C07 (not converged; `adx_14_1h` is not the registry feature despite the name); C01/C05/C06/C09 have no gap check; M03/M05 horizons count bars not hours across holes; the scale test skips negatives, `var()`/`calc()` and inline styles; the notifications reader reads this process's environment and counts any non-empty chat token; C07 is listed runnable though it abstains without a regime source; AUC in the training report ignores ties.

- **Eighth pass (2026-10-03, sandbox, escalation, ASUS)**: model inference can run in a worker process under a per-call deadline and a resident-memory ceiling (`runtime/model_sandbox.py`, default for long-lived agents); incidents are escalated through the approvals Telegram bot (`control/incident_escalation.py`: first send, interval escalation, ack button, closing message, durable evidence shown in the Incident Center and in Settings > Notifications; email is not offered). Latency and memory were measured on ASUS with a self-contained kit that installed nothing: all 12 models within the 250 ms / 512 MiB budget (runbook, `docs/research/evidence/asus-model-runtime-2026-10-03.json`). Still open: the independent review of this pass; OPS-01/QA-03 qualification of the host.
