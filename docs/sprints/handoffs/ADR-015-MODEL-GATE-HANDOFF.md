# Handoff: ADR-015 model veto gate, model formats, Lenovo -> ASUS packages

Status: implemented on `dev` (local commits `acd2587`..HEAD, nothing pushed or deployed). Not independently reviewed yet: AGENTS.md requires a reviewer other than the owner of this work before merge. Owner approved ADR-015 on 2026-10-03 and allowed a read-only look at `asus-server`.

## What changed

| Area | Result | Where |
|---|---|---|
| Stability | an experiment left RUNNING by a lost worker is resumed once its lease lapses (service, startup sweep, `POST /research/experiments/{id}/recover`, Resume button) | `evaluation/experiment_service.py`, `web/research_*.py`, `ResearchPages.tsx` |
| Click audit | real-browser crawler over all 38 routes (desktop and 390 px), read-only | `scripts/ui_audit.mjs` (needs `playwright-core`, system Chrome/Edge) |
| Gate | `TA -> gate_veto <- ml/dl/ensemble`; veto only; exits never gated; named reasons; per-decision audit in the run evidence | `runtime/model_gate.py`, `runtime/candidate.py`, `runtime/kernel.py`, `evaluation/plan_compiler.py`, `pipelines/validation.py` |
| Formats | `xgboost_ubj_v1`, `tree_ensemble_json_v1` (RF, isolation forest, quantile GBR), `onnx_v1`, all hash- and parity-checked, no pickle | `models/xgb_bundle.py`, `tree_bundle.py`, `tree_export.py`, `onnx_bundle.py`, `onnx_export.py`, `models/registry.py` |
| Feature sets | `tabular_bar_v1` (registry) and `legacy_shadow_v2` (held equal to the legacy engine by a test) | `runtime/feature_providers.py` |
| Models registered at first launch | M01, M06 (new), M02 (converted v2), D03 with `--dl` | `scripts/train_first_models.py`, `models/legacy_import.py` |
| Packages | build/verify on Lenovo, install into a Research root with parity and evidence | `operations/model_packages.py`, `scripts/package_models.py`, `scripts/install_models.py`, `docs/runbooks/model-promotion-lenovo-to-asus.md` |
| Research evidence | Sharpe, market-timed fills and window, agent recovery record, Qualification reads them | `evaluation/trade_metrics.py`, `experiment_service_reports.py`, `paper/agents.py`, `QualificationPage.tsx` |
| Data | SOL 1h derived from 5m (complete hours only) | `data/resample.py`, `scripts/bootstrap_first_launch.py` |
| Speed | 4.9x faster replay, decisions identical | see `380182c` |
| UI | composer builds valid veto manifests, Models page states and reasons, favicon 404 fixed | `composerManifest.ts`, `CatalogPanels.tsx`, `catalog_reader.py` |

## Rulings made (cost if wrong)

- Fee boundary test: only the current interval (>= 2026-09-21) is evidence-verified, so the blanket "not verified" assert became an assert on that interval alone (older intervals are no longer guarded against being marked verified).
- Veto threshold lives in `ensemble_parameters.veto_threshold` for a single model (the ensemble `threshold` for soft vote); the validator accepts it without an ensemble node (a wrong threshold changes which entries pass).
- Models read a 400-bar (tabular) or 800-bar (legacy) causal window while technical features keep their 50-bar window, so a gated run decides the same entries as the technical-only run (recursive indicators differ from training values by 5e-2 at 60 bars and 2e-9 at 400). Cost: gated runs are 1.7x to 2.1x slower.
- The v2 `d03/d04` pair checkpoints are not converted (see FEATURE-AUDIT); cost: the deep models the reports praise are unavailable until retrained with the repo's trainers.
- Replay scratch stores use `synchronous=OFF` (replay-durability); a host crash may lose the last commits of a replay, which is simply re-run. Live and shadow stores keep `FULL`.
- `plan.ordered_feature_names` is a plain union of strategy and model names (some collide, e.g. `bb_z`); the strategy family is chosen by strategy id once a gate exists.
- Default veto thresholds at first launch: 0.5 for the anomaly gate (scores 0/1), 0.40 for probability models; editable in the Composer.
- Environment: `onnx==1.17.0` and `onnxruntime==1.20.1` were installed in the `ML` conda env (protobuf kept at 4.25.9, which `streamlit` there already expected to be incompatible with numpy 2.5).

## Verification evidence

- Backend gate (unit, integration, architecture, security) on Python 3.12: 2707 passed / 7 skipped before the last two commits; the later commits were re-verified with the affected suites (1958 passed). Frontend vitest 318 passed. `tsc` clean. The 7 skips are Windows symlink/`/proc` limits.
- Real data (BTC/IDR 1h Q4 2025, C02): technical only 162 orders; M01 159/34/0, M02 141/14/0, D03 152/101/4 at rising thresholds; replay 75.6 s to 15.5 s with identical order ids.
- Round trip: package 7 models on Lenovo, install into a second Research root, all RUNNABLE with parity PASS (M01 reports HASH_ONLY: its format has no vectors).

## Open

1. Independent review of the whole range.
2. Measure latency and memory on `asus-server` (needs a runtime there; nothing was installed).
3. C04, C08, C10, C11, C12 and S01, S03-S08 are not executable (reasons per strategy in `GET /research/catalog`: cross-pair ranking, order-book/spread inputs, undefined parameters, no regime or manipulation source).
4. The statusline needs an owner choice; email, in-app alerts and escalation have no source.
5. R01 is a feasibility spike its own contract forbids from export; M04 is not a veto.
6. Update `docs/sprints/sprint-manifest.json` only through a sprint owner; this work was done outside a manifest sprint.

## Independent review (opus) and fix pass

Verdict: "Ready to merge: with fixes". Fixed (tests RED→GREEN, full gate 2741 passed / 7 skipped, vitest 318):
- #1 agents dropped `required_window` and the gate audit for gated candidates (forwarded now, audit bounded at 5000).
- #3/#4/#10 tabular warmup of 200 bars, context features refused at build, gap checks (`MODEL_FEATURES_GAP`).
- #5 install root guard is fail-closed (`NAMESPACE_UNMARKED`, refuses a root related to `PRODUCTION_STATE_ROOT`).
- #6 install is two-phase and writes `deployments/failed-<hash>.json` on refusal.
- #8 ONNX graph check (external data, foreign op domains, node cap) when `onnx` is importable; CI now installs onnx/onnxruntime/xgboost.
- #9 `order_times`/`window` evidence changes result digests of ALL runs: digests recorded before this change are not comparable.
- #11 `ui_audit.mjs` aborts and reports any non-GET `/api` call.
- #7 ADR amended: only a load-time ONNX latency check exists; memory ceiling, per-bar deadline and subprocess isolation are NOT implemented and gate marking DL RUNNABLE on ASUS.

The earlier deferred minors are now done (explicit runnable set, Resume outcome message, fee-test guard, streaming perturbation test, resample `available_at` and lineage, RF leaf/row-sum validation and total-node cap, corrected fee-timing note). A host with only onnxruntime skips the graph check (reported as `SKIPPED_ONNX_UNAVAILABLE`).

## Phase 5 additions

- Strategies C01/C03/C05/C06/C09/S02 runnable; catalog blockers for the rest; M03 and M05 trained and registered; Notifications source; CSS scale test; `labels/base_trades.py` and `labels/forward_regime.py` define the M05 and M03 labels (both stated in each bundle's provenance, neither is a governed spec: owner review of those two definitions is advised).
- Real-data measurements: see `docs/implementation/FEATURE-AUDIT.md`, seventh pass.
