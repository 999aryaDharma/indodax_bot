# Handoff MVP-01 — Research → forward shadow, end to end on real data

Implementer: Claude session 2026-10-09 (owner goal: "lanjutkan sampai MVP"). **Not independently
reviewed** (AGENTS.md: the owner/implementer cannot approve its own work). Manifest status is not
changed by this handoff.

## Why

Reading the code path the owner's three candidates (Risk Policy v1 §5: BTC-C07, ETH-C02, SOL-C02)
would actually take, from real candles to a forward shadow agent, showed that none of them could
reach forward evidence (G3) as built:

| # | Defect (found by running the path, not by reading docs) | Effect |
|---|---|---|
| 1 | The live shadow feed gave candidate runtimes no daily regime / MTF / first-seen context (`CandidateBehaviorResolver` passed none). | BTC-C07 (and C08/C10/S06) abstain on every forward bar: G3 evidence could never accrue. |
| 2 | The Research server built experiment runtimes with its own `candidate_factory`, which dropped the causal replay context that the default path builds (E1/E2 fix only worked in the default path). | In the console, C07/C08/C10/S06 experiments abstained on every bar. |
| 3 | `_build_ta_pipeline` allowed only `btc_idr`/`eth_idr`, so every first-launch `pipe_sol_*` refused `sol_idr/1h`. | SOL-C02 could not be planned at all. |
| 4 | The server's candidate resolver returned a pipeline object, not bytes; `package` hashed `bytes(obj)` → `EVIDENCE_MISSING`. The route also trusted a client-supplied `artifact_path`, plan and digest. | Packaging a real experiment over the API failed; a client could name any host file as evidence. |
| 5 | No API to register a shadow agent from a candidate; the server's agents had no behavior resolver (no-op). | The candidate → agent step existed only in seed scripts with fabricated tournament evidence. |
| 7 | The public `history_v2` endpoint returns at most ~649 rows (the most recent); 30-day context chunks (720 h) left a 3-day hole each. Found by the live run. | Daily regime never warmed up live; fixed with 500-bar chunks (`CONTEXT_CHUNK_BARS`). |
| 6 | `build_c07_feature_rows` tested every regime of the whole history for every row of every window (~0.12 s per decision on a 2-year replay). | A 2-year C07 experiment took > 30 min. |

## Changes

- `runtime/live_context.py` (new): `CausalContextHistory` keeps the closed bars seen per pair and
  derives exactly the replay context (`regimes_for_intraday_bars`, `build_mtf_context`, earliest
  first-seen), cached per new bar, bounded window (400 days of 1h).
- `runtime/candidate.py`: optional `context_provider(pair)` read per event, added to the static
  context; feature builders still drop anything not yet available.
- `paper/live_feed.py`: optional `context` + `context_days` (+ chunk size). Context is warmed once
  per pair from history that is **never published as events**; warmup requests count against
  `max_requests`; a pair whose warmup did not finish is not processed (no half-built context);
  each published bar enters the context before any agent decides on it.
- `cli/shadow.py run`: `--context-days` (default 240: EMA200 needs 200 contiguous daily bars) when
  composed from `--research-root`; warmup requests are 500 bars each (venue row cap).
- `paper/research_composition.py`: `artifact_bytes_resolver` shared by packaging and every later
  verify; `build_agent_factory(..., candidates=, context_provider=)`.
- `evaluation/experiment_service.py`: `runtime_dependencies(plan)` injects pipeline / strategy
  resolver / models while keeping the replay context; `scripts/dev_research_server.py` uses it.
- `web/research_api.py` + `research_services.py`: `POST /research/candidates/package` takes evidence
  from the server's own experiment record (re-resolved plan must equal the run's plan digest;
  client values that differ → `EXPERIMENT_EVIDENCE_MISMATCH`); `POST /research/agents` registers a
  shadow agent from a candidate admitted to shadow (route exists only on a lifecycle-enabled app,
  so the read API keeps 405, RW8-01-AC4) (`CANDIDATE_NOT_ADMITTED_TO_SHADOW`, pair must be
  in the candidate universe, interval must be its timeframe).
- `backtest/feature_replay.py`: regimes pre-filtered once per window to those that can match any
  row (same per-row rule); ~8× faster per C07 decision, identical rows (test).
- `scripts/seed_local_research.py`: TA pipelines accept `sol_idr/1h`. Existing local roots keep
  their old immutable `pipe_sol_*`; a fresh root (or a new pipeline version) is needed there.
- `scripts/bootstrap_first_launch.py`: `windows=` override. `scripts/mvp_flow.py` (new): one
  command from real `lab-data-*` partitions to three candidates, three running shadow agents and
  one cohort per pair, over the same Research API the console uses; writes `mvp_report.json`.
  No tournament or forward evidence is written.
- CI: strict ruff on `runtime/live_context.py` and its test.

## Tests (RED → GREEN each)

`test_regime_source.py` (composed dependencies keep context; regime scan bounded and identical),
`test_c07_runtime_regime.py` (live provider), `test_live_context.py` (parity with replay context,
bounded window), `test_live_feed.py` (warmup not published, context grows before decisions,
warmup within request bound), `test_agent_behavior_composition.py` (composed agents get the
provider), `test_compose_to_run.py` (experiment → candidate → agent over the API, forged evidence
refused, unadmitted candidate refused), `test_first_launch.py` (every strategy pair accepts its
dataset). Evidence of the full suite and the real-data run: see `docs/implementation/MVP.md`.

## Not done / limits

- Portfolio Shadow over the exact candidate set on historical data (H3): needs evaluators that keep
  exit state like the kernel does; not built (post-MVP).
- Listing first-seen in forward shadow is the earliest candle held since the process started
  (same lower-bound semantics as replay; a restart lowers it to the warmup start).
- The live feed still publishes its `--warmup-bars` most recent closed bars as events on first
  sight of a pair (pre-existing behavior).
