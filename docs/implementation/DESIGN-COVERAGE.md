# Design coverage: `dashboard.pen` ↔ frontend ↔ backend

Status as of 2026-10-02 (fifth pass: Kumo component layer, Factors, Live Operations, Qualification, Candidate Exit, Backtest metrics), from code search and a live run (not memory). `dashboard.pen` was only read. "Slicing" here means a real route/component backed by a real endpoint; a layout over invented data does not count.

Legend: **DONE** real data end to end · **LIMITED** built, but named fields are `UNAVAILABLE` because the backend does not provide them · **BLOCKED** needs a backend capability that does not exist (Change Request / spec first, per `AGENTS.md`) · **OPEN** buildable, not built yet.

## Summary

| Class | Desktop frames |
|---|---|
| DONE | 01 Overview, 02 Orders, 05 Manual Approval (as the Approvals page, dashboard + Telegram), 12 Positions, 13 Portfolio, 17 Strategies, 19 Models, 20 Dataset Lab, 21 Experiments, 24 Candidates, 26 Tournament (now two per-pair arenas), 27 Agent Detail, 28 Portfolio Shadow, 16/16b Workbench, 16c Validation Failed, 29/29b Promotion Request, 30 First Run, 31 Feed Stale, 38 Command Palette, 39 Kill Switch Reset (evidence-gated) |
| LIMITED | 02b Order Detail, 03 Risk, 04/04b Reconciliation, 08 Infrastructure, 09 Release, 10 Audit, 14 Indodax (observed request health only), 15 Market Data, 22 Backtests (gross metrics), 23 Compare, 32–36 Settings, 37 Service Logs, 41 Global Search, 06 Readiness Gates, 07 Incidents, 11 Live Operations, 18 Factors (technical only), 25 Qualification, 40 Candidate Exit (read-only plan) |
| BLOCKED | none |
| ADDED beyond the .pen frames | Environment toggle (Main / Research), Live Agents (per pair, by analysis stack) |
| OPEN | none |

Mobile frames (Production P01–P17, Research 01–18, Settings `-m`) are served by the responsive layout of the same pages; they were checked at 500 px, not pixel-matched one by one.

## Frame by frame

| Frame | Route / component | Backend | Status | What is missing |
|---|---|---|---|---|
| 01 System Overview (+DARK) | `/production/overview`, Dashboard | `GET /production/snapshot` | DONE | equity history, backup time, qualification scores are `UNAVAILABLE` (no source) |
| (added) Live Agents | `/production/agents` | `GET /production/agents` | DONE | kind (TA/TA+ML/TA+DL/TA+ML+DL) known only from the agent's plans or a catalog; real registry enforces exclusive pair ownership (ADR-010) |
| 02 Orders | `/production/orders` | `GET /production/orders/page` | DONE | needs the execution store wired (see Composition) |
| 02b Order Detail | drawer in Orders, `?order=` | orders + `GET /production/fills/page` | LIMITED | limit price, average fill price, age, strategy: the OMS read model does not carry them |
| 03 Risk Monitor | `/production/risk` | `GET /production/risk` | LIMITED | limits, equity, drawdown, mode progression: `RiskView` has status and kill switch only |
| 04 / 04b Reconciliation | `/production/reconciliation` | `GET /production/reconciliation` | LIMITED | run detail and per-check deltas |
| 05 Manual Approval | `/production/approvals` | `GET /production/approvals`, `POST /production/commands/approvals/decide`, Telegram bridge | DONE | plan comes from the agent (`TradePlan` on the proposal); proposals without a plan show UNAVAILABLE. Not wired to a real agent runtime or production composition yet |
| — Ledger (no frame, owner request 2026-12-19) | `/production/ledger` | `GET /production/ledger` | DONE | read-only bot ledger: round trips (flat to flat) after fees, cash movements, bot equity; newest 200 rows; UNAVAILABLE outside the trader process |
| 06 Readiness Gates | `/production/readiness` | `GET /production/readiness` | LIMITED | G0–G7 come from a sign-off registry file; a gate with no recorded evidence is `NOT_VERIFIED`; sign-off itself is outside this console |
| 07 Incidents | `/production/incidents` | `GET /production/incidents` | LIMITED | incidents are detected from observed reconciliation/feed/risk transitions since this console started observing; history before that is not invented |
| 08 Infrastructure | `/system/infrastructure` | `GET /system/infrastructure` | LIMITED | host, feeds, backups need authoritative sources |
| 09 Release Details | `/production/releases` | `GET /production/release` | LIMITED | lineage, runtime verification checks, config hash, host: `ReleaseView` has id and verified only |
| 10 Logs & Audit | `/production/audit`, `/system/audit` | `GET /production/audit`, `GET /system/audit` | LIMITED | only the last event for Production; chain-integrity and export |
| 11 Live Operations | `/production/live` | existing reads: reconciliation, positions, valuation, audit log | LIMITED | heartbeat, held positions and the audit trail as the live feed (10 s refresh, pausable). The per-pair scan, score and shadow-signal panels belong to the legacy flat bot (no API) and are shown as UNAVAILABLE |
| 12 Positions | `/production/positions` | `GET /production/positions` | DONE | needs execution store wired |
| 13 Portfolio | `/production/portfolio` | `GET /production/portfolio` | DONE | equity/drawdown series `UNAVAILABLE` |
| 14 Indodax | `/production/indodax` | `GET /production/venue-health` | LIMITED | request count/errors/latency are what this process observed; key permission scope is UNAVAILABLE (Indodax does not expose it) |
| 15 Market Data | `/system/market-data` | `GET /system/market-data` | LIMITED | feed health depends on a source |
| 17 Strategies / 19 Models / 20 Dataset Lab | `/research/...` | `GET /research/{collection}`, `GET /research/catalog` | DONE | Models lists every artifact on disk with `RUNNABLE`, `REGISTERED_NOT_RUNNABLE`, `CONVERTIBLE_NOT_REGISTERED` or `NOT_CONVERTED` and the exact reason (ADR-015) |
| 18 Factors | `/research/factors` | `GET /research/factors` | LIMITED | lists the versioned technical feature registries through the strict loader (formula, availability, lag, lookback, missing policy, digest). Fundamental and on-chain have no registry and are UNAVAILABLE |
| 21 Experiments | `/research/experiments` | experiments CRUD/run/results | DONE | |
| 22 Backtests | `/research/backtests` | projection of finished experiments + gross metrics | LIMITED | gross return, drawdown (realized-equity curve), win rate, profit factor from closed trades; net return appears (marked ≈) only once the fee schedule in force is evidence-verified — today `indodax_idr_2026_current_*` is `evidence_verified: false`, so it is UNAVAILABLE with that reason; Sharpe (gross, annualized daily realized returns over the run window) is AVAILABLE for windows of 30 days or more with bar-timed trades, otherwise UNAVAILABLE with the reason |
| 23 Compare | panel in Experiments | `POST /research/experiments/compare` | LIMITED | reproducibility checks only; no metrics table or equity chart (no metrics read model) |
| 24 Candidates | `/research/candidates` | candidates + `POST .../transition` | DONE | |
| 25 Qualification | `/research/qualification` | `GET /research/arenas` (forward days, closed trades), qualify route | LIMITED | forward age n/90 and closed trades n/100 with the request-blocked state; incidents and restart/recovery come from the agent's durable record (recorded incident refs; recovery count and last outcome); fee/slippage and regime evidence have no source and are UNAVAILABLE |
| 26 Tournament | `/research/tournament` (arenas), `?view=registry` | `GET /research/arenas`, cohort/leaderboard routes | DONE | per-pair boards; Experiments arena is gross PnL (fees UNKNOWN) |
| 27 Agent / 28 Portfolio Shadow | `/research/...` | agents/portfolio-shadow routes | DONE | |
| 16 / 16b Workbench, 16c | `/research/workbench` | pipeline drafts | DONE | |
| 29 / 29b Promotions | `/research/promotions` | promotions routes | DONE | |
| 30 First Run | guide on an empty Experiments page | existing collections (datasets/pipelines counts) | DONE | steps derive from real counts; `UNKNOWN` when a count cannot be read |
| 31 Tournament Feed Stale | stale state | freshness evidence | DONE | |
| 32–36 Settings | `/system/settings?section=…` | `GET /production/session`; `GET /system/settings` | LIMITED | Console, the identity subset and the approvals Telegram channel (configuration read from a System API source) are real; Email, in-app alert feed, escalation, API keys and Security factors/sessions have no backend (identity service, key registry, notifier) |
| 37 Service Logs | `/system/logs` | `GET /system/logs` | LIMITED | source-dependent |
| 38 Command Palette | Ctrl/Cmd+K overlay | client | DONE | navigation and lookup only |
| 39 Kill Switch Reset | button in Operations while HALTED | `POST /production/commands/kill-switch/reset` | DONE | gates: fresh healthy reconciliation, zero UNKNOWN orders, verified mode journal and risk state; single-use token; never resumes. BLOCKED in local `live` (no reconciliation authority) |
| 40 Candidate Exit | `/production/candidate-exit` | existing reads (release, positions, valuation, reconciliation, overview, risk) | LIMITED | read-only drain plan and evidence checklist with typed confirmation; the mutation stays in the guarded Operations drain workflow. Per-pair fee is UNAVAILABLE |
| 41 Global Search | `/search?q=` | existing read endpoints | LIMITED | seven kinds; Incidents are reported unavailable; Orders limited to the first 200 |
| Guarded Dialog | Operations confirm dialog | commands | DONE | typed `HALT` for the kill switch |

## Backend readiness

> **Correction (2026-10-02):** a reviewed composition root already exists (`src/indodax_lab/runtimes/production/control_plane.py`, API-07/08). The statements below that no composition root exists are wrong; see `docs/implementation/FEATURE-AUDIT.md`.

| Surface | Routes | State |
|---|---|---|
| Production | 29 (reads incl. `command-state`, `adoption`, `session`, `agents`, `approvals`, `venue-health`; 11 commands incl. `approvals/decide`, `kill-switch/reset`) | **Ready in code, not wired**: there is no production composition root (`create_app(` is only called by the dev scripts). Without it every Production read is `UNAVAILABLE` and commands are not enabled |
| System | 6 reads | ready; most sources `UNAVAILABLE` by design |
| Research | 36 (adds `arenas`) | ready (restored from the APP-12/13 branch, uncommitted) |

### Composition root: required wiring before Production data is real

execution store (orders, positions), reconciliation reader, release reader, fills reader, audit reader, mode store, risk engine, adoption store, durable command store + audit, identity resolver (Tailscale), view-only venue key. Only after that do 02, 03, 04, 09, 10, 12 show live data.

## Contracts a BLOCKED / LIMITED frame needs (proposals, not decisions)

| Need | Sketch | Unblocks |
|---|---|---|
| Risk limit snapshot | extend `RiskView` with limits, utilization, equity, peak, drawdown, with freshness | 03, 01 |
| Release lineage and checks | extend `ReleaseView` with lineage, runtime-verification checks, config hash | 09 |
| Order fields | add limit price, average fill price, created/updated time, strategy id to the OMS read model | 02b |
| Experiment metrics | read model computed from the result artifact: equity curve, return, drawdown, ratios, fees, turnover | 22, 23 |
| Incidents | event/incident store with severity, subsystem, timeline, raw detail; `GET /production/incidents` | 07, 41 |
| Readiness gates | G0–G7 gate store with evidence refs and sign-off | 06, 25 |
| Approvals | proposal queue with TTL and policy | 05 |
| Kill-switch reset | reviewed reset command with the four evidence checks and audit | 39 |
| Experiment fees | bind a cost schedule to trial results so the Experiments arena can rank on NET PnL and show fees | 22, 23, 26 |
| Same-pair agents | ADR-010 forbids overlapping pair ownership; the owner's intent (several agents per pair, each with its own stack) needs a new ADR defining sub-position and fill arbitration before the Production lifecycle may allow it | Live Agents |
| Approval runtime | the agent runtime that produces proposals with a plan, plus the production composition of the approval store and Telegram bridge | 05 |
| Factor registry | new capability with point-in-time handling | 18 |
| Notifier / key registry / identity service | external services | 32, 35, 36 |

Each of these is a new capability or a material contract change: route it through a CR (and an ADR where needed) before implementation.
