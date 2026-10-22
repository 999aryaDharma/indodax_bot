# Gap register: requirements not yet implemented, or not implemented correctly

Date: 2026-10-03. Basis: a read of the specs, ADRs, CRs, audits and the sprint manifest, plus a code check of the items marked **[code]**. Items without that mark are taken from the cited document and were not re-verified against code. This register records gaps; it does not change sprint status (the manifest does) and is not a review.

Classes: **NOT BUILT** (no implementation) · **INCORRECT/LIMITED** (exists but wrong, partial or showing UNAVAILABLE) · **EXTERNAL** (needs hardware, credentials, time or an owner action that code cannot supply) · **DECISION** (owner or ADR decision missing) · **UNREVIEWED** (built, no independent review of the final SHA).

## A. Cross-cutting (affects everything)

| # | Gap | Class | Source |
|---|---|---|---|
| A1 | About 40 local commits on `dev` are unmerged, unpushed, undeployed. The late-session work (approvals/arenas/feed CR, ADR-015 gate, sandbox, escalation, Phase 5 strategies/models) has had at most one review of an intermediate state; the final fix pass `f1e76bc` has none. | REVIEWED 2026-10-06 (836-commit range scoped to f1e76bc..HEAD + A01–A16 re-verification; FAIL on A01/A03 → fixed → DELTA-PASS; A02/A06/A07/A13/A14 closures verified; A04/A05/A08 fixed; A09/A11/A12 backlog with justification) | CR-20261002, FEATURE-AUDIT |
| A2 | `sprint-manifest.json` is not repaired for APP-12/13; about 10 sprints name files that do not exist (e.g. UI-01 `Shell.tsx`/`ContextSwitcher.tsx`, ML-04 `trainer.py`, JOB-03 `schedule_research.py`, SHADOW-01/02 `runner.py`/`reconciliation.py`); `validate_planning.py` reports about 44 old diagnostics. Several RW8/API-04 handoffs are self-review by role, not an independent identity. | REPAIRED 2026-10-06 (GAP-1.3-HANDOFF): 9 DONE sprints repointed to existence-verified equivalents per own handoffs; APP-12/13 files added; PM-06 planned left; statuses untouched; ~44 old diagnostics remain (need evidence, owner/coordinator) | FEATURE-AUDIT, LOCAL-APP-COMPLETION |
| A3 | No merge/push policy for `dev` → `main`: `.github/workflows/deploy.yml` deploys the legacy bot to a GCP VM on every push to `main`. | DECIDED 2026-10-05 (CR-20261005): new ASUS flow, deploy via `main` (Phase-1 read-only console first; legacy GCP flow replaced in `dev`, unpushed). First real deploy needs secrets + environment reviewers + dispatch dry-run | PHASE1 runbook **[code: file present]** |
| A4 | Branch protection on `dev`/`main`, protected release refs, secret/history scan, dependency/CVE audit, SBOM do not exist (repo-admin settings or PM-06). | EXTERNAL / NOT BUILT | G0, PM-06 |
| A5 | Strict ruff covers only listed paths; the repo-wide lint debt was 1101 findings at 2026-09-21 and is unreduced. | MEASURED 2026-10-07: 1199 findings (78% E501); nearly-clean directories fixed and all zero-debt subsystems added to the strict CI step (docs/quality/lint-debt.md). The remaining debt is concentrated in `models` (1/3) and is not rewritten in bulk on purpose | lint-debt.md, ci.yml **[code]** |
| A6 | Full-suite evidence is Windows Python 3.12 with 6–7 skips (Linux `/proc` memory smoke, symlink). Nothing proves Python 3.11 on Linux. | EXTERNAL | PHASE1 runbook B7 |

## B. Market data and datasets

| # | Gap | Class | Source |
|---|---|---|---|
| B1 | Shared Market Runtime (ADR-008) is design only: one WebSocket owner, durable canonical envelope/journal, bounded fan-out, shared feature and prediction cache, slow-consumer replay. The shadow `run` uses polled public bars (**[code]** `cli/shadow.py run`: `--poll-seconds`, bounded cycles/requests), not this. | SMALLEST SLICE BUILT 2026-10-22 (CR-20261022 §5, uncommitted): **[code]** `market/bar_journal.py` (append-only closed-bar journal per pair/interval, fsync, torn-line safe, revised bars never rewritten -> `conflicts.jsonl`) + `cli/market_runtime.py` (single owner, OS lock, REST polling, backfill) + `cli.shadow run --journal` (consumers replay by their own cursor, no venue call). Still open: WebSocket owner, shared feature/prediction cache, bounded fan-out limits, host qualification. Production keeps its own feed by design. Previously: DEFERRED 2026-10-07 (ADR-016 §5): no value before a host and a running collector exist; design stays in SHARED-MARKET-RUNTIME.md | SHARED-MARKET-RUNTIME.md |
| B2 | Collector service: `deploy/lab-collector.service` points at `indodax_lab.cli.collector`, which does not exist **[code: no `cli/collector.py`]**; the real CLI is `collect_market_stream`. | CLOSED 2026-10-04: unit now runs `cli.collect_market_stream --data-root …` (GAP-2.1-HANDOFF, `test_service_units.py::test_collector_unit_points_at_real_module`) | FEATURE-AUDIT |
| B3 | No historical order-book or spread data exists; no forward LOB collection has accrued (needs ≥90 days PASS coverage with enough regimes). | EXTERNAL | spec 16, R-06 |
| B4 | Historical coverage reliability per pair (first reliable date, gaps), provider licence and quota, historical market-cap source are unverified. SOL has only a 5m-derived 1h resample. | EXTERNAL | R-01, R-05 |
| B5 | USDT pairs: no time-valid FX valuation, so no IDR aggregation; IDR cost policy cannot apply to USDT. | NOT BUILT | R-10, CR public-market |

## C. Features, labels, splits

| # | Gap | Class | Source |
|---|---|---|---|
| C1 | TA/ADX computed on a 50-bar runtime window are not converged and `adx_14_1h` in the runtime is not the registry feature despite the name. | FIXED 2026-10-06 in code (GAP-2.3-C1-COMPARE-HANDOFF): replay computes ADX family per-row over the same trailing 51-bar window (vectorized, ≤1 ULP vs runtime); `ADX_MIN_BARS=27`, tolerance 0.10; all replay values shift (digest change recorded); review pending | FEATURE-AUDIT 7th pass |
| C2 | M03/M05 labels count bars, not hours, across data holes. | FIXED in code 2026-10-06 (GAP-2.3-C2D5-HANDOFF: time-horizon labels `forward_regime_labels_time` / `c02_meta_samples(timedelta)`, label version 1.1.0, hole-spanning windows excluded). Open: `scripts/train_first_models.py` still trains on the legacy bar-count labels, so existing models need retraining on Lenovo before they carry 1.1.0 semantics | same |
| C3 | Fundamental and on-chain factor registries do not exist; Factors page shows technical only. | BUILT 2026-10-22 (uncommitted): **[code]** `features/external_factors.py` (registry + content-addressed point-in-time store, publication lag, staleness -> None), `cli/ingest_factors.py`, `configs/factors/external_v1.yaml` (sources/licences UNVERIFIED owner gates), Factors page shows coverage. No data source is verified or ingested. Previously: NOT BUILT | DESIGN-COVERAGE 18 |
| C4 | Sealed-split exposure history for 2024/2025 is already consumed by earlier work; a genuinely unseen sealed period must be declared before any sealed claim. | DECISION | R-03, ADR-002 |

## D. Costs, ledger, simulator, backtest

| # | Gap | Class | Source |
|---|---|---|---|
| D1 | Current Indodax fee/tax/minimum schedule is `evidence_verified: false`, so net return, net PnL and the Experiments arena ranking are UNAVAILABLE; experiments show gross only ("experiment fee binding" not built). | CLOSED (binding) 2026-10-06 (GAP-2.2 via DELTA-PASS: unverified→UNAVAILABLE named, verified→exact once, version in hash, labeled ESTIMATED rank; version-downgrade ordering deferred to G1): real-fee verification still owner/external | DESIGN-COVERAGE 22 |
| D2 | Fee/slippage samples and regime coverage have no producer, so Qualification shows them UNAVAILABLE. | CLOSED 2026-10-06 (qualification_producers, DELTA-PASS: real forward data only, unknown stays None/UNAVAILABLE, unknown incidents block) | DESIGN-COVERAGE 25 |
| D3 | Sharpe is gross, annualized from daily realized returns, only for windows ≥30 days with bar times. | PARTLY CLOSED 2026-10-07: `sharpe_net` exists (ESTIMATED, only with a verified fee schedule, not point-in-time). Gross Sharpe unchanged; none is shown while no schedule is verified | FEATURE-AUDIT |
| D4 | Replay is 4.9× faster than before (target 5× missed; remaining cost is the per-decision integrity check and frame building). | IMPROVED 2026-10-07: the trailing-window ADX family (C06/C09 features) now takes one pass for the first 51 rows instead of 51 calls, bit-identical (288 frames compared), 16-20x faster on that step. The old 5x yardstick is a 2026-10 measurement on other hardware and was not re-run end to end | FEATURE-AUDIT |
| D5 | No gap checks in C01/C05/C06/C09 across data holes. | FIXED 2026-10-06 in code (C06/C09 widened to full 51-bar indicator window, specs 1.2.0; C01/C05 full-window from slice): entries spanning holes skipped with named reasons; review pending | FEATURE-AUDIT |
| D6 | Compare panel has reproducibility checks only (no metrics table or equity chart). | CLOSED 2026-10-06 (compare_evidence canonical + frontend panel, DELTA-PASS; typecheck + vitest green, build via CI) | DESIGN-COVERAGE 23 |

## E. Strategies

| # | Gap | Class | Source |
|---|---|---|---|
| E1 | Not runnable in the runtime (DONE in the manifest but blocked): C04, C11, C12 (cross-pair ranking and a multi-pair runtime; C11 also needs `available_cash_idr`), C08 (EMA periods undefined in spec), C10 (no regime source), S01/S04/S05/S07/S08 (order book/spread), S03 (no pump flag source), S06 (no listing context). | C04/C12 runnable in Production via release `cross_pair` agents 2026-10-22 (uncommitted, `runtimes/production/release_agents.py`); C11 refused `STOP_LOSS_REQUIRED` (no stop in its entries). Previously: PARTIAL PATH 2026-10-05: H2 accepted (Option B) → C04/C11/C12 await multi-pair runtime program (not built); owner inputs for C08/C10/S03/S06/S-book DECIDED 2026-10-07 (OWNER-DECISIONS E1); regime source built (`runtime/regime_source.py`); C08 1.1.0, C10, S03 and S06 RUNNABLE in the Research runtime since 2026-10-07 (daily/4h EMA, listing-age and regime context built from the replay's own closed bars; `runtime/context_features.py`); C04/C11/C12 runnable as shared-cash runs since 2026-10-09 (I2, not in single-pair pipelines; C11 entries carry no stop and the Production policy refuses them) and S01/S04/S05/S07/S08 (forward LOB data) remain | `strategies/store.py` blockers |
| E2 | C07 is listed runnable but abstains (no regime source); C09 returned 0 orders on BTC Q4-2025 by its own rule. | C07 FIXED 2026-10-07 in the default replay only; 2026-10-09 (MVP-01) also in the console's experiment composition (it dropped the context) and in the forward shadow feed (`runtime/live_context.py`, context warmed from `--context-days` of history never published as events). Re-run on real data: see `MVP.md`. C09 LIMITED | FEATURE-AUDIT |
| E3 | Seed families BTC-C07 and ALT-C02 (ETH/SOL) are named by the frozen docs; the runtime seeds C02/C07 per pair, but the exact immutable versions, thresholds and model bindings the owner selected (BTC-C07, ETH-C02, SOL-C02) are not bound or evidenced. | RESEARCH PATH BUILT 2026-10-09 (MVP-01): `scripts/mvp_flow.py` packages the three as immutable candidates from real-data experiments (server-side evidence) and runs them as forward shadow agents; SOL pipelines were unplannable before (fixed). Model bindings, independent review and forward evidence remain | RISK-POLICY §5 |
| E4 | Base C02 has a negative mean return (win rate 24–26%) on sealed 2025; no strategy has shown a net-positive edge. | EXTERNAL (research outcome) | FEATURE-AUDIT |

## F. Models

| # | Gap | Class | Source |
|---|---|---|---|
| F1 | Model edge is weak: sealed-2025 AUC ≈ 0.50–0.61; the veto does not make C02 positive. Mechanism is proven, value is not. | EXTERNAL (research outcome) | ADR-015, FEATURE-AUDIT |
| F2 | v2 `d03`/`d04` pair checkpoints are weights only (architecture and preprocessing unrecorded), not converted; pickled checkpoints are never loaded. | NOT BUILT | FEATURE-AUDIT |
| F3 | M04 (quantile risk) is not wired as a risk input; R01 is intentionally unexported. | NOT BUILT / by design | ADR-015 |
| F4 | ASUS has no Python 3.11 runtime or model package installed; only a one-off, busy-host measurement exists. | EXTERNAL | model-promotion runbook, asus evidence JSON |
| F5 | Artifact transfer signing policy and exact sandbox mechanism for ASUS are not chosen (ADR-009 leaves them open); no signature is claimed. | DECISION | ADR-009 |
| F6 | DL/graph/foundation/LOB models, RL feasibility: optional, not scheduled; v1.1+ roadmap (regime router, MoE, drift/OOD, GAT, L2, alternative data, bandit, RL execution) is vision only. | NOT BUILT (future) | docs/future-update |

## G. Evaluation and governance of experiments

| # | Gap | Class | Source |
|---|---|---|---|
| G1 | Numeric evaluator policy terms ("materially negative", "stable plateau") must be versioned before a promotion run; until then the evaluator emits BLOCKED_POLICY. | DECISION | spec 11 |
| G2 | No qualified forward champion exists; SHADOW-03 gate cannot pass without ≥90 days AND ≥100 closed forward trades. | EXTERNAL (time) | R-07 |
| G3 | Tournament/qualification evidence is hand-recorded or seeded; no feed has produced real cohort evidence. Per-candidate incident history has no producer. | PRODUCER BUILT (`candidate_incident_history` in `qualification_producers.py`); real cohort evidence still needs a running feed and time (EXTERNAL) | FEATURE-AUDIT |

## H. Shadow, tournament, Portfolio Shadow

| # | Gap | Class | Source |
|---|---|---|---|
| H1 | Shadow `run` is bounded (cycles/seconds/requests), Research-only and polled. There is no supervised long-running service, no systemd unit that works (`lab-shadow.service` runs `cli.shadow` with no subcommand, which requires one **[code: `subparsers required=True`]**), and no restart-supervision evidence. | PARTIALLY CLOSED 2026-10-04: `lab-shadow.service` verified to run `cli.shadow … run` bounded (`--max-seconds 86400`) with Restart=always supervision pattern (GAP-2.1-HANDOFF); long-running service + restart evidence remain EXTERNAL (host) | FEATURE-AUDIT, deploy/ |
| H2 | ADR-011 (several agents per pair, position attribution, fill arbitration, exit authority) is an unaccepted DRAFT; ADR-010 enforces exclusive pair ownership (`PAIR_ALREADY_OWNED`). | ACCEPTED 2026-10-05 (Option B first step); implementation program (multi-pair runtime + ADR-013 cash) NOT BUILT yet | ADR-011-DRAFT |
| H3 | Portfolio Shadow evaluation of the exact Production candidate set and allocation policy has not been run on real data. | BUILT 2026-10-09 (MVP-02): `paper/portfolio_history.py` replays the exact set (BTC-C07, ETH-C02, SOL-C02) on one IDR 500,000 pool under the Production allocation policy v1.2, exits armed from the shared book's fills, history in market time; run by `scripts/mvp_flow.py`, result in `MVP.md`. Unreviewed | BOT-TRADE-PROGRAM |
| H4 | Rank on the Experiments arena is gross PnL (fees unknown). | CLOSED IN CODE 2026-10-07: rank uses net (ESTIMATED, labelled) when the schedule is verified and is UNAVAILABLE otherwise; no schedule is verified yet, so no trial ranks. Architecture test keeps it out of promotion/G1 | DESIGN-COVERAGE 26 |

## I. Runtime parity

| # | Gap | Class | Source |
|---|---|---|---|
| I1 | RP-05 fixtures are DONE, but parity of the live shadow path (REST ticker proxy fills) with the simulator is only at the decision boundary; identical fills are not promised. Old shadow history must not be relabelled as new-runtime evidence. | LIMITED | RUNTIME-PARITY |
| I2 | Cross-pair strategy support requires a multi-pair runtime that does not exist (see E1). | Slice 1 BUILT 2026-10-07; slices 2-4 BUILT 2026-10-09 (MVP-02): `evaluation/shared_cash.py` (one pool via the RW6-01 Portfolio Shadow, Production policy v1.2, exits armed by fills; `SharedCashManifest` mode `shared_cash`, cross-pair strategies and >= 2 IDR pairs only, identity = canonical manifest; per-pair and aggregate evidence apart) + `cli/shared_cash.py`. Not wired into the console's experiment API; ADR-016 still DRAFT; unreviewed | strategies blockers |
| I3 | **[code]** The shared kernel (experiments and forward shadow agents) passed every raw intent through unsized (a strategy's placeholder 0.1 BTC on IDR 500,000), never applied a simulator fill to cash or positions and never opened exit state, so no run had a single SELL; experiment order counts reported before 2026-10-09 (incl. MVP-01) are not backtests. Order times also used the dataset's collection time, collapsing a 2-year window to one day. | FIXED 2026-10-09 (MVP-02): `RuntimeKernel(keep_positions=True)` settles fills in the store ledger, arms/clears RP-02 exit state from fills (snapshotted with each acknowledgement, restored on agent restart) and stamps orders/fills in market time; `runtime/research_risk.py` sizes entries with the SIM-02 `PortfolioRiskManager` at Risk Policy v1.2 numbers (one position per pair, 0.8% risk to the stop, 25% per pair, minimum notional never rounded up). Fills are still at the decision close (no next-open delay, no slippage; ledger gross) | MVP-02-HANDOFF |

## J. Production Main (execution, OMS, ledger, risk, release)

| # | Gap | Class | Source |
|---|---|---|---|
| J1 | **No Production agent runtime.** `TradingPipeline` is referenced only by its own module and `control/__init__` **[code: grep over `src`, `scripts`, `runtimes`]**; nothing composes agents → proposal → approval → pipeline → trading venue → ledger/reconciliation as a process. `IndodaxTradingClient` is started nowhere. | BUILT 2026-10-22 (PM-10, CR-20261022, REVIEW): `runtimes/production/trader.py` runs release agents → sized proposals → owner approval (Telegram/console) → `TradingPipeline` → `IndodaxTradingClient`, fills → ledger/OMS → reconciliation, automatic exits. Tested against a simulated exchange only; never run against Indodax (J4) | FEATURE-AUDIT, PRODUCTION-READINESS L3/L4 |
| J2 | **Command store is in-process and not durable** (`ProductionCommandStore` has no persistence **[code]**; audit is a log call): receipts, proposals and idempotency are lost on restart, so commands stay disabled on any real host. | CLOSED 2026-10-06 (DurableCommandStore SQLite + router single-txn atomic paths + INTENT/APPLIED audit order + durable audit chain; GAP-3.1-ATOMIC-HANDOFF, DELTA-PASS, 13+2 tests) | HOMELAB plan B2, CR sandbox |
| J3 | G5 never run: no view-only key smoke, no timestamp/recvWindow/rate-limit/outage observation, no extended reconciliation run against the real account; fee/tax appearance in real fills unverified. | PREPARED 2026-10-04, still BLOCKED(owner:view-key): `scripts/g5_view_only_smoke.py` + runbook tested locally with fake transport (GAP-5-G5-HANDOFF, 8 passed, DELTA-PASS); transport decided 2026-10-05 = Tailscale Funnel (CR-20261005); never run against the real venue | G5, 08-private-readonly |
| J4 | Venue write path unproven against the real venue: supported order semantics, partial-fill/cancel races on the real API, protective/stop order support (`stoplimit` in a read response is not proof of a create-stop API), Deadman Switch interaction. | EXTERNAL / DECISION | RISK-POLICY §7–8 |
| J5 | Release evidence: PM-06 (CI security, secret scan, CVE/SBOM, operational release evidence) PLANNED; release bundle is a digest not a signature; no complete immutable bundle written by `release-lab.sh`. | BUILT 2026-10-06 (DELTA-PASS: secret-scan/CVE/SBOM jobs in CI additive; complete immutable bundle + bare-digest sidecar + dry-run marked UNQUALIFIED; branch protection still owner-external; digest-vs-signature explicitly modeled, not claimed) | PM-06, A14 |
| J6 | Risk Policy v1 OPEN items: external cash-flow valuation and fee treatment; remaining-risk definition for open positions and trailing stops; order timeouts/reprice/TIF/emergency exit semantics; liquidity gate numbers and bar-vs-book freshness; agent drawdown allowance and retirement thresholds; daily-stop auto-reset policy; benchmarks; notification channel and stale-UNKNOWN criteria; staged-launch duration/trade/incident criteria; ranking by expected edge per risk. | DECIDED 2026-10-05 by delegation: `docs/decisions/J6-RESOLUTIONS-2026-10.md` v1.1. Code slice-1 DONE 2026-10-05 (J6-2 latch + J6-4 lock, GAP-3.5-SLICE-1-HANDOFF, DELTA-PASS); slices J6-1/3/5/8/9/10 landed in f12418d. Owner-reviewed 2026-10-07 → v1.2 amendments: J6-1 trailing-risk floor, J6-5 900 s TTL + `check_entry_price_drift` 0.3%, J6-7 `risk/liquidity_gate.py` (pure gate), J6-9/10 `evaluate_phase1_admission`. Wired 2026-10-07 into the FAKE-venue composer `PreWriteGate.check_entry_market` (BUY entries only, before a new venue write; exits never blocked). Open: a live order-book source feeding it (B1/B3); live venue proof stays evidence-gated | PRODUCTION-RISK-POLICY-V1 |
| J7 | The three selected candidates (BTC-C07, ETH-C02, SOL-C02) are not bound to final model/feature/scaler/calibrator hashes, thresholds, cost and release provenance; adoption of existing assets, allocation policy and release for the real account are not activated (sandbox only). | BOUND (sandbox) 2026-10-06 (candidate_binding, (b) PASS: UNBOUND on missing evidence, pair-ownership enforced, sandbox-only adoption; provenance placeholders deterministic, real lock digests pending; activation for real account NOT done — needs owner release) | RISK-POLICY §5 |
| J8 | Earlier findings A01–A16 in `CURRENT-STATE.md` (fabricated re-risk capital, split commits, mode-store bypass, throttle load-and-continue, etc.) were assigned to PM-01..04 and are marked DONE; their closure has not been re-verified in this pass. | RE-VERIFIED 2026-10-06: A02/A06/A07/A13/A14 CLOSED verified; A01/A03/A04/A05/A08 fixed+DELTA-PASS; A09 (by design) / A11 (research program) / A12 (registry program) / A10-partial / A15-residual / A16-process remain backlog | CURRENT-STATE |
| J9 | It is not confirmed where the live Production Main runs: a read-only inspection of asus-server on 2026-10-01 found no trading unit, container or process. | DECIDED 2026-10-05: host = owner ASUS (Opsi A). Presence re-verification pending (unit/container names requested; part of host qualification) | HOMELAB plan |
| J10 | Legacy flat bot remains the only historically live signal bot; per-module decommission with parity evidence not done. | NOT BUILT | 07-canonical-runtime-migration |

## K. Control plane: API, UI, design

| # | Gap | Class | Source |
|---|---|---|---|
| K1 | Production readers for reconciliation, release lineage, audit history, risk limits/equity/drawdown series, order price/age/strategy, equity history, backup time have no authoritative source and render UNAVAILABLE. | READERS EXIST 2026-10-06 (GAP-6-K1-HANDOFF: each returns UNAVAILABLE with a named reason when its source store is absent). The sources are populated only once a Production runtime writes them (reconciliation runs, release lineage, audit, equity), so on a fresh host these still render UNAVAILABLE | DESIGN-COVERAGE |
| K2 | Frames LIMITED rather than DONE: Order Detail, Risk, Reconciliation, Infrastructure, Release, Audit, Indodax health, Market Data, Backtests, Compare, Settings 32–36, Service Logs, Global Search, Readiness Gates (sign-off registry file only), Incidents (observed since console start only), Live Operations (legacy scan panels UNAVAILABLE), Factors, Qualification, Candidate Exit. | LIMITED | DESIGN-COVERAGE |
| K3 | Settings: email, in-app alert feed, escalation-policy editor, API keys and security factors/sessions have no backend (identity service, key registry, notifier). | DISPOSED 2026-10-07 (CR-20261007 §3): email declined (J6-9), alert feed already served by the incident reader, policy editor declined (policy changes only by amendment), keys/factors out of design (env key + Tailscale identity). Owner may reopen any item with its own CR | DESIGN-COVERAGE 32–36 |
| K4 | G0–G7 sign-off workflow lives outside the console. | BUILT 2026-10-07: append-only hash-chained journal (`api/services/readiness_journal.py`) + operator CLI `cli/signoff.py`; PASS needs ordered gates, met requirements with evidence and a reviewer different from the work owner; a broken chain makes the registry absent. Tail truncation needs an external anchor of `journal_head` | DESIGN-COVERAGE 06 |
| K5 | Production event stream (API-05, UI-07), cross-context browser qualification (API-06, UI-08), Research API admin items named in the control-plane roadmap are not admitted or built. | DEFERRED 2026-10-07 (CR-20261007 §2): sprints not admitted to the manifest; polling serves Phase 1; revisit with L3 | CONTROL-PLANE-ROADMAP |
| K6 | QuantOps MCP has Python dispatchers only; no transport (needs its own CR). | BUILT 2026-10-22 (owner approved, uncommitted): **[code]** `mcp/stdio_server.py` newline JSON-RPC (initialize/ping/tools/list/tools/call) over the read-only QuantOps server, audit `mcp/audit.jsonl`, 256 KiB cap; experiment service not wired. Previously: CR DRAFTED 2026-10-07 (CR-20261007 §1: stdio-only, Research namespace, no new tools); awaits owner decision, no code written | LOCAL-APP-COMPLETION |
| K7 | Pages were verified by tests and a route smoke, not by eye or pixel-matched to mobile frames (checked at 500 px). Statusline needs the owner's choice. | LIMITED / DECISION | PRODUCTION-READINESS |
| K8 | Tailscale Serve identity header trust requires network isolation from the co-resident Research runtime; not verified on ASUS. | RE-OPENED as Funnel verification 2026-10-05 (owner chose Funnel; CR-20261005): app-enforced identity + re-proven isolation required before any public console | ADR-011-tailscale |

## L. Operations, hosts, capacity

| # | Gap | Class | Source |
|---|---|---|---|
| L1 | **ASUS is not qualified.** QA-03 and OPS-01 evidence are old fixtures; no mixed-load run (Production + Research + co-tenants), no 30-min/multi-hour thermal/24 h+ soak, no 1×/2×/5×/10× replay, no measured admitted-workload fingerprint. Free RAM ≈ 1.9 GiB with swap in use; no agent/pair count is certified. | EXTERNAL | ASUS-BOT-CAPACITY-CROSSCHECK |
| L2 | Per-mount path resolution and free-space/inode/I-O budgets are not enforced; a Research data root under `/srv/storage` is only a candidate, no approved migration. LVM free extents unknown. | NOT BUILT / DECISION | CROSSCHECK |
| L3 | Backup/restore drills, RPO/RTO, clock/network/429/5xx/process-kill/disk-full/clock-jump drills, secret-rotation rehearsal, telemetry/alerts on target host: not run (RPO/RTO UNMEASURED). | EXTERNAL | G4, 04-slo |
| L4 | Services: `lab-worker.service` runs `indodax_lab.orchestration.worker`, which has no `__main__` **[code]**; `cli/schedule_research.py` (JOB-03) is absent **[code]**; `lab-shadow.service` and `lab-collector.service` broken (B2, H1). Production service units (market, trader, reconciler, control-api, backup/healthcheck timers) are only a design sketch. | PARTIALLY CLOSED 2026-10-04 (worker/scheduler/collector/shadow units). 2026-10-09 (MVP-02): Production state backup = `cli/backup_state.py` (OPS-02 bundle, SQLite source opened read-only) + compose `backup` job (profile `jobs`, state mounted ro, no network) + `deploy/phase1/indodax-production-backup.{service,timer}` (daily, Persistent). The Phase-1 control API (compose `api`) already runs reconciliation/equity observation in-process. A trader unit is intentionally absent: no live trading process is authorized before G6. 2026-10-22 (PM-10): owner amended G3 for MANUAL_APPROVAL (CR-20261022); `deploy/phase1/docker-compose.trading.yml` runs the trader (UNVERIFIED without Docker); Phase-1 console now writes observations to its own root. UNVERIFIED without Docker on the host | 06-build-sheet |
| L5 | Phase 1 read-only homelab console (`deploy/phase1/`: Dockerfile, compose, nginx) was never built or run; blockers are owner decisions (target host, view-only key, Tailscale allow-list). Host Node 12 and Python 3.10 mean container/dev-machine builds. | EXTERNAL / UNVERIFIED | PHASE1 runbook |
| L6 | Unattended operation for 8–12 h without operator response is a requirement with no qualification evidence for stale feed, disconnection, process death, uncertain orders. | EXTERNAL | BOT-TRADE-PROGRAM |
| L7 | Disk thresholds (80% warn / 90% no-new-entry), maintenance handling of open positions, and restore/rollback drill evidence are undefined or unproven. | DECISION | RISK-POLICY §12 |
| L8 | Optional Production watchdog/backup node in a separate failure domain is unplanned; ASUS co-location gives no HA. | DECISION | 01-target-architecture |

## M. Notifications and incidents

| # | Gap | Class | Source |
|---|---|---|---|
| M1 | Escalation through the approvals Telegram bot exists but was tested with fakes only; no real bot, no delivery evidence, wired only in the live local stack, not in a Production process. | UNREVIEWED / EXTERNAL | session record |
| M2 | Email and a separate in-app alert feed are not offered; stale-UNKNOWN duration, heartbeat failure criteria and retry intervals are not decided. | EMAIL BUILT 2026-10-22 (uncommitted): **[code]** `control/email_notify.py` stdlib SMTP, informational only (approval proposals), wired in the trader via `SMTP_*` env; in-app feed and heartbeat/retry policy still open. Previously: NOT BUILT / DECISION | RISK-POLICY §11 |
| M3 | Telegram approval bridge is not composed into any Production process. | COMPOSED 2026-10-22 into the live trader (PM-10): real `TelegramBotApi` from `INDODAX_APPROVAL_BOT_TOKEN`; delivery tested with fakes only | CR-20261002 |

## N. Workflow and documentation

| # | Gap | Class | Source |
|---|---|---|---|
| N1 | Two documents that describe Production Main as live on ASUS conflict with the 2026-10-01 inspection (J9). | RESOLVED AS STALE 2026-10-05: owner confirms ASUS holds none of this project yet (designated target, not live). "Live" wording in FROZEN-SYSTEMS/amendment annotated as aspirational until first A3 deploy; N1 closes when Phase-1 console is deployed | FROZEN-SYSTEMS, HOMELAB plan |
| N2 | Several audit/readiness documents are stale in places. The shadow-CLI example is fixed 2026-10-05: FEATURE-AUDIT shadow row corrected to the bounded `run` (`docs/implementation/FEATURE-AUDIT.md` shadow row; `src/indodax_lab/cli/shadow.py:85-98`, bound at `shadow.py:193-199`). Remaining doc refresh after owner picks next scope stays open. | CLOSED 2026-10-07: shadow-CLI example fixed 2026-10-05; PRODUCTION-READINESS gained a dated update and the readiness report supersedes its status table | **[code]** |
| N3 | Older planning text (35-task crosswalk, Task15 WIP, Lenovo/ASUS host wording in superseded files) is historical and can mislead agents. | CLOSED 2026-10-07: planning-completion-report, repository-audit and manifest-governance-blocked now open with a HISTORICAL SNAPSHOT banner pointing at the manifest, this register and ADR-009 | AGENTS.md |

## O. Ordering that the docs imply (not a schedule)

1. Owner decisions: J9 target host, A3 `main`/deploy workflow, view-only key, Tailscale allow-list, ADR-011, Risk Policy open items (J6), statusline.
2. Independent review of the whole `dev` range and manifest repair (A1, A2, J8).
3. L2 live feed service + worker entry point + corrected units (B2, H1, L4); fee binding (D1).
4. L3 Production runtime with a durable command store and audit (J1, J2), PM-06 (J5).
5. External evidence: G5 smoke (J3), ASUS qualification (L1, L3, L6), ≥90 days AND ≥100 closed forward trades (G2).
6. G6 micro-live with one candidate, then expansion (G7). Nothing here authorizes real orders.
