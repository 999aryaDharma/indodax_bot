# Feature audit: docs and manifest → code → running system

Date: 2026-10-02. Method: `docs/sprints/sprint-manifest.json` (the status authority) was read mechanically (148 sprints), every file a sprint names was checked for existence, the full test suites were run (backend 2494 passed / 6 skipped, frontend 305 passed / 32 skipped), entry points and service units were searched for what actually *runs*, and the research API was driven end to end on a seeded temporary root. Nothing was read from `.env`, no order was placed, and `asus-server` was not touched.

## Verdict in one paragraph

The **libraries are real and tested**: the manifest's 145 DONE sprints are backed by code and passing tests. What does **not** exist is the long-running system that wires them together. There is no process that runs strategy agents against a live feed, turns signals into approval proposals, and (after approval) sends orders through the Production pipeline. So "feature X works" is true as a tested component, but the end-to-end behaviours the owner described (24/7 agents, Telegram approval of a real signal, live shadow wallets, a live tournament) are **not running anywhere**. Research on historical data does run end to end.

## Evidence by area

Legend: **Component** = code + tests exist and pass. **Wired** = something starts it and connects it to the next stage. **UI/API** = reachable from the console.

| Area (sprints) | Component | Wired / runs as a process | UI/API |
|---|---|---|---|
| Market data: collector, bars, quality, dataset registry (market-data 7, bars, universe, APP-08/09) | yes | `cli/collect_market_stream.py` has a `main`. `deploy/lab-collector.service` points at `indodax_lab.cli.collector`, **which does not exist** | datasets read API/UI |
| Features, labels, strategies C01–C12, S01–S09 (30 sprints) | yes | used by backtests and agents; no live runner | strategies read UI |
| Models M01–M06, R01, ML-01…04, DL/D/F/G (20 sprints) | yes (`m01…m06`, `dl/`, trainer, tuning) | training is offline (Lenovo); the seeded local root holds **0 trained models**, so no hybrid TA+ML/DL pipeline ran here | models read UI |
| Backtest / simulation / experiments (simulation 6, RW3-01, APP-07/11/12) | yes | **works end to end locally**: a validated experiment was run through the API and reached SUCCESS | Experiments, Backtests, Compare (gross PnL; fees unknown) |
| Candidates, promotion bridge (RW4-01, RW9-01) | yes | works through the API on the seeded root | Candidates, Promotions |
| Shadow agents (RW5-01, SHADOW-01…03, RP-01…05) | yes: isolated durable agents, kernel, shared-capital reconciliation | **no live loop**: `cli/shadow.py` only supports `list`, `show` and `replay` of a feed *file*; nothing streams live events into `AgentFactory.process`. `deploy/lab-shadow.service` runs `cli.shadow` with no subcommand and would exit | Agents, Portfolio Shadow, Tournament arenas (read) |
| Tournament and qualification (RW5-02) | yes | evidence is recorded by hand/seed; no feed produces it | Tournament per pair (new), cohort registry |
| Jobs and scheduling (JOB-01…03) | yes: leased queue, admission, DAG policy | `ResearchWorker` has **no `__main__`**, so `deploy/lab-worker.service` (`-m indodax_lab.orchestration.worker`) does nothing; `JOB-03` names `cli/schedule_research.py`, absent | none |
| Production core: gate, atomic state, recovery mode, OMS/venue semantics, release provenance (PM-01…05) | yes | `TradingPipeline` is referenced only by its own module and tests: **no service composes pipeline + trading venue + risk + approvals**. A real trading venue client exists (`execution/indodax_trading.py`) but is not started anywhere | Orders/Positions only if an execution store is wired |
| Adoption, allocation, exits, draining (PM-07…09, API-04, UI-03) | yes | guarded commands exist; command store is in memory, audit is a log call | Operations workflows |
| Production read API and Tailscale composition (API-00…03, 07, 08, UI-00…02, UI-09) | yes | **a reviewed composition root already existed**: `runtimes/production/control_plane.py` (CR-20260930). It serves reads only; its operational readers are optional and none is provided | all Production read pages |
| Ops: host profiles, snapshot restore, retention (OPS-01…03) | yes (libraries and scripts) | `deploy/` units are stale (see above); no host has them installed | none |
| CI/security/release evidence (PM-06) | **PLANNED**, not done | n/a | n/a |
| Reporting and Telegram status (REPORT-01/02) | yes: read-only reporter | no sender process; my approval bridge is separate | none |
| Legacy flat bot (`src/main.py`, `ibs.service`) | n/a | this is the only thing in the repo that was ever a live signal bot; docs plan to decommission it after parity | none |

## Manifest hygiene

- 145 DONE, 2 REVIEW, 1 PLANNED (PM-06). 10 sprints list file names that do not exist; most are naming drift (`m03.py` vs `m03_rf_regime.py`), but `UI-01` (`Shell.tsx`, `ContextSwitcher.tsx`), `ML-04`'s `trainer.py`/`train_model.py`, `JOB-03`'s `schedule_research.py` and `SHADOW-01/02`'s `runner.py`/`reconciliation.py` should be reconciled with what really shipped.
- `validate_planning.py` still reports 44 old diagnostics; APP-12/13 code was missing from `dev` until this session and the manifest has not been repaired.
- None of this session's work is independently reviewed (AGENTS.md requires it).

## Corrections to what I said earlier

1. I wrote that there was **no production composition root** and that `create_app(` is only called by dev scripts. That was wrong: `runtimes/production/control_plane.py` is the reviewed composition (API-07/08). I then added a **second, duplicate** one (`api/production_runtime.py` + `cli/production_api.py`) with different environment variable names. It carries two fixes the reviewed one lacks (read-only execution/mode handles, trading-key refusal), but two entry points for the same job is a defect. Recommended: keep `control_plane.py`, port those fixes into it, delete the duplicate. This is not done yet.
2. The homelab plan's gap B1 and `DESIGN-COVERAGE.md` describe the composition root as missing; read them with this correction.
3. The deploy units are not just "assume other layouts"; two of the three reference code that does not exist or does nothing.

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
