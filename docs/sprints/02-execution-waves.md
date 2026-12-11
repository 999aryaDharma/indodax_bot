# Execution waves

Depth in full dependency DAG, not days or weeks. Historical DONE entries remain to show lineage. Work in same wave is only theoretically parallel.

## Ownership exclusions

Central catalog/config, manifest/status/index, SQLite migrations, CI/pyproject, src/main.py and src/telegram_bot.py need one named owner per edit window. Feature technical and context implementations may run in separate worktrees after registry stabilizes; common config edited by registry owner. M01/M02 share trainer interfaces; serialize those edits. Host concurrency policy overrides theoretical DAG parallelism.

## Computed initial queue

None. Verify external gates and shared-file ownership before claim.

## Wave 0

- BASE-01 — Offline verification harness [DONE; CORE]
- DOC-01 — Frozen architecture audit and delivery program [DONE; CORE]
- API-00 — Shared API envelope, error, provenance and capability contracts [DONE; CORE]
- UI-00 — Kumo and Geist shell foundation with typed API client [DONE; CORE]

## Wave 1

- BASE-02 — Reachable bullish risk reward [DONE; CORE]
- BASE-03 — Trade v2 ownership parsing [DONE; CORE]
- BASE-04 — Exact paper accounting migration [DONE; CORE]
- DATA-01 — Canonical market contracts [DONE; CORE]
- RP-01 — Shared SignalIntent ownership with compatibility [DONE; CORE]
- API-03 — Fail-closed read capability policy and audit context [DONE; CORE]

## Wave 2

- BASE-05 — Unbiased signal observations [DONE; CORE]
- DATA-02 — Durable immutable publication [DONE; CORE]
- COST-01 — Time-valid exchange cost schedules [DONE; CORE]
- RW0-01 — Immutable Workbench domain manifests [DONE; CORE]
- UI-01 — Production and Research context navigation with capability boundary [DONE; CORE]

## Wave 3

- BASE-06 — Baseline trust checkpoint [DONE; CORE]
- DATA-03 — Auditable candle backfill [DONE; CORE]
- DATA-05 — Reliable forward market collection [DONE; CORE]
- LED-01 — Balanced research postings [DONE; CORE]
- PM-01 — Authoritative fail-closed pre-write gate [DONE; CORE]

## Wave 4

- DATA-04 — Snapshot quality decisions [DONE; CORE]
- PM-02 — Atomic financial execution state and recovery [DONE; CORE]

## Wave 5

- BAR-01 — Causal time and event bars [DONE; CORE]
- UNIV-01 — Point-in-time investable universe [DONE; CORE]
- PM-03 — Recovery mode and durable operator risk governance [DONE; CORE]
- PM-04 — Venue parser cancellation and supported order semantics [DONE; CORE]

## Wave 6

- DATA-06 — Provider-derived reproducible snapshot [DONE; CORE]
- SIM-01 — Conservative execution simulator [DONE; CORE]
- API-01 — Production service-derived read models [DONE; CORE]
- SCOUT-01 — Altcoin scout watchlist [REVIEW; CORE]

## Wave 7

- FEAT-01 — Versioned feature registry [DONE; CORE]
- SIM-02 — Portfolio risk and circuit breakers [DONE; CORE]
- RW1-01 — Reusable immutable dataset registry [DONE; CORE]
- API-02 — Read-only Production API application and routes [DONE; CORE]

## Wave 8

- FEAT-02 — Golden technical and liquidity transforms [DONE; CORE]
- FEAT-03 — As-of market context [DONE; CORE]
- SIM-03 — Deterministic replay judge [DONE; CORE]
- RP-03 — Shared portfolio sizing and risk semantics [DONE; CORE]
- UI-02 — Read-only Production operational pages [DONE; CORE]
- API-07 — Tailscale-authenticated Production read composition [DONE; CORE]

## Wave 9

- FEAT-04 — Immutable feature materialization [DONE; CORE]
- SIM-04 — Net-cost risk and capacity metrics [DONE; CORE]
- UI-09 — Same-origin Production API access [DONE; CORE]
- API-08 — Production operational read composition [DONE; CORE]
- APP-03 — Local System read vertical slice [DONE; CORE]

## Wave 10

- EVAL-01 — Immutable experiment registry [DONE; CORE]
- LABEL-01 — Execution-aligned net return labels [DONE; CORE]
- LOB-01 — Forward book dataset eligibility [DONE; EXPERIMENTAL]
- STRAT-01 — Declarative strategy protocol [DONE; CORE]

## Wave 11

- EVAL-02 — Hard gates and selection diagnostics [DONE; CORE]
- LABEL-02 — Triple barrier outcomes [DONE; CORE]
- JOB-01 — Durable leased jobs [DONE; CORE]
- C01-01 — Donchian breakout [DONE; CORE]
- C02-01 — EMA pullback [DONE; CORE]
- C03-01 — Time series momentum [DONE; CORE]
- C04-01 — Cross sectional momentum [DONE; CORE]
- C05-01 — Volatility breakout [DONE; EXTENSION]
- C06-01 — Directional trend strength [DONE; EXTENSION]
- C07-01 — Bollinger RSI reversion [DONE; CORE]
- C08-01 — Multi timeframe confirmation [DONE; EXTENSION]
- C09-01 — VWAP deviation reversion [DONE; EXTENSION]
- C11-01 — Volatility allocation [DONE; EXTENSION]
- S01-01 — Liquidity screened breakout [DONE; CORE]
- S02-01 — Squeeze expansion [DONE; CORE]
- S03-01 — Abnormal volume continuation [DONE; EXTENSION]
- S04-01 — Order flow imbalance [DONE; EXPERIMENTAL]
- S05-01 — Micro pullback [DONE; EXTENSION]
- S06-01 — Post listing maturation [DONE; EXTENSION]
- S08-01 — Passive mean reversion [DONE; EXPERIMENTAL]
- S09-01 — Research tail-risk gate and breach history [DONE; EXTENSION]
- RW2-01 — Durable versioned strategy registry [DONE; CORE]
- C14-01 — Daily trend ensemble [REVIEW; CORE]

## Wave 12

- SPLIT-01 — Sealed purged chronological folds [DONE; CORE]
- OPS-02 — Snapshot transfer and restore [DONE; CORE]
- JOB-02 — Resource-aware idle admission [DONE; CORE]
- C10-01 — Regime ensemble [DONE; CORE]
- C12-01 — Relative strength rotation [DONE; EXTENSION]
- S07-01 — Small cap rotation [DONE; EXTENSION]

## Wave 13

- EVAL-03 — Sealed candidate lifecycle [DONE; CORE]
- TRAIN-01 — Verified training dataset assembly [DONE; CORE]
- OPS-03 — Storage retention and integrity maintenance [DONE; CORE]
- DATA-07 — Selectable public collection and coverage workflow [DONE; CORE]

## Wave 14

- ML-01 — Train-only preprocessing [DONE; CORE]
- REPORT-01 — Compact experiment reports [DONE; CORE]

## Wave 15

- ML-02 — Held-out calibration and cost mapper [DONE; CORE]

## Wave 16

- ML-03 — Bounded trial search [DONE; CORE]

## Wave 17

- M01-01 — Calibrated logistic baseline [DONE; CORE]

## Wave 18

- M02-01 — XGBoost challenger [DONE; CORE]

## Wave 19

- ML-04 — Portable model bundles and replay [DONE; CORE]

## Wave 20

- M03-01 — Random forest regime gate [DONE; EXTENSION]
- M04-01 — Quantile risk regression [DONE; EXTENSION]
- M05-01 — Meta-label signal filter [DONE; EXTENSION]
- M06-01 — Market anomaly risk gate [DONE; EXTENSION]
- JOB-03 — Evaluator-controlled research DAG [DONE; CORE]
- SHADOW-01 — Auditable forward paper decisions [DONE; CORE]
- RW2-02 — Model registry and offline training services [DONE; CORE]

## Wave 21

- AGENT-01 — Governed research curator [DONE; CORE]
- SHADOW-02 — Shared capital reconciliation [DONE; CORE]
- RW2-03 — Typed declarative pipeline composer [DONE; CORE]

## Wave 22

- OPS-01 — Host profiles and service lifecycle [DONE; CORE]
- REPORT-02 — Read-only Telegram research status [DONE; CORE]
- SHADOW-03 — Champion replacement gate [DONE; CORE]
- QA-01 — Wave 1 tournament checkpoint [DONE; CORE]
- RP-02 — Shared candidate feature and exit evaluation [DONE; CORE]
- AUD-05 — Audit 2026-12 research entry gates and vol-target sizing [REVIEW; CORE]

## Wave 23

- DL-01 — Isolated resumable neural training [DONE; EXTENSION]
- R01-01 — Constrained allocation feasibility [DONE; EXPERIMENTAL]
- QA-02 — Boundary security verification [DONE; CORE]
- QA-03 — Capacity and crash recovery qualification [REVIEW; CORE]
- RP-04 — Canonical feed and environment runtime adapters [DONE; CORE]

## Wave 24

- D01-01 — Tabular MLP baseline [DONE; EXTENSION]
- DL-02 — Causal sequence datasets [DONE; EXTENSION]
- F01-01 — Foundation provenance gate [DONE; EXPERIMENTAL]
- REL-01 — Paper research release candidate [REVIEW; CORE]
- RP-05 — Runtime parity qualification fixtures [DONE; CORE]
- RW3-01 — Experiment lifecycle and backtest orchestration [DONE; CORE]

## Wave 25

- D02-01 — Causal TCN baseline [DONE; EXPERIMENTAL]
- F01-02 — Staged foundation adaptation [DONE; EXPERIMENTAL]
- G01-01 — Point-in-time graph challenger [DONE; EXPERIMENTAL]
- L01-01 — DeepLOB baseline [DONE; EXPERIMENTAL]
- RW4-01 — Immutable candidate packaging and lifecycle [DONE; CORE]
- APP-07 — Durable experiment dispatch seams [DONE; CORE]

## Wave 26

- D03-01 — ResNet LSTM challenger [DONE; EXPERIMENTAL]
- D04-01 — Compact iTransformer challenger [DONE; EXPERIMENTAL]
- L02-01 — TLOB style challenger [DONE; EXPERIMENTAL]
- RW5-01 — Isolated durable forward-shadow agents [DONE; CORE]
- RW7-01 — Read-only QuantOps MCP boundary [DONE; CORE]
- PM-05 — Candidate-bound release provenance [DONE; CORE]

## Wave 27

- RW5-02 — Tournament cohorts leaderboard and qualification [DONE; CORE]
- PM-07 — Reviewed account portfolio adoption [DONE; CORE]
- MCP-01 — QuantOps MCP stdio transport [REVIEW; CORE]

## Wave 28

- RW9-01 — Promotion request and production export bridge [DONE; CORE]
- PM-08 — Shared capital allocation and stop risk sizing [DONE; CORE]

## Wave 29

- RW6-01 — Separate shared-capital Portfolio Shadow [DONE; CORE]
- PM-09 — Candidate exits and draining strategy replacement [DONE; CORE]

## Wave 30

- RW7-02 — Audited QuantOps research mutations [DONE; CORE]
- RW8-01 — Research read models and dashboard navigation [DONE; CORE]
- API-04 — Guarded Production portfolio and lifecycle commands [DONE; CORE]

## Wave 31

- RW8-02 — Workbench form and graph editors [DONE; CORE]
- UI-03 — Guarded portfolio and strategy operator workflows [DONE; CORE]
- APP-02 — Active Research read pages [DONE; CORE]
- APP-04 — Isolated local stack and shell integration [DONE; CORE]
- APP-10 — Guarded command authority [DONE; CORE]
- PM-10 — Live trading with manual approval [REVIEW; CORE]

## Wave 32

- PM-06 — CI security and operational release evidence [PLANNED; CORE]
- APP-01 — Research catalog and durable pipeline API [DONE; CORE]
- AUD-01 — Audit 2026-12 money-path fixes [REVIEW; CORE]
- AUD-04 — Audit 2026-12 operator flows in the console [REVIEW; CORE]

## Wave 33

- APP-05 — Active Workbench editor [DONE; CORE]
- APP-06 — Workbench draft operations [DONE; CORE]
- APP-08 — Verified durable dataset partitions [DONE; CORE]

## Wave 34

- APP-09 — Causal dataset reader [DONE; CORE]

## Wave 35

- APP-11 — Canonical experiment execution and causal regime runtime [DONE; CORE]

## Wave 36

- APP-12 — Durable experiment API and UI [DONE; CORE]
- C13-01 — Regime trend hold [REVIEW; CORE]
- MVP-01 — Research to forward shadow on real data [REVIEW; CORE]

## Wave 37

- APP-13 — Research lifecycle adapters and UI [DONE; CORE]
- MVP-02 — Sized shared kernel and Production backup [REVIEW; CORE]
- MKT-01 — Shared market feed journal [REVIEW; CORE]

## Wave 38

- AUD-02 — Audit 2026-12 forward evidence and ops [REVIEW; CORE]
- AUD-03 — Audit 2026-12 judge next-bar-open and selection statistics [REVIEW; CORE]
