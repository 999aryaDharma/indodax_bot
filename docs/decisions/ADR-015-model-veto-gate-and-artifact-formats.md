# ADR-015 — Model veto gate and allowed model artifact formats

Status: ACCEPTED — owner approved 2026-10-03.
Date: 2026-10-03; owner: arya; related: RP-02 handoff (`docs/sprints/handoffs/RP-02-HANDOFF.md`), ADR-005, ADR-006, ADR-009, `docs/specs/12-tabular-models-and-training.md`, `docs/specs/15-deep-learning-and-provenance.md`; supersedes: none.

## Context and evidence

- First launch registers real datasets, six TA strategies (C02/C07 × BTC/ETH/SOL), pipelines and two trained M01 models (`portable_bundle_json_v2`). A registered model changes no decision today.
- `CandidateRuntime._verify_models` (`runtime/candidate.py:340`) only checks that each declared model ref loads. Nothing runs inference.
- `PlanCompiler.compile` (`evaluation/plan_compiler.py:74`) refuses every non-strategy component with `COMPONENT_NOT_EXECUTABLE`.
- `ModelRegistry` allows exactly one loader, `portable_bundle_json_v2` (`models/registry.py:93`). M02 (`.ubj`), D01–D04 (`.pt`) and M03–M06 have no allowed loader.
- The pipeline validator already knows a `gate_veto` node (inputs `DecisionProposal` / `ProbabilityVector`, output `SignalIntent`, `pipelines/validation.py:40`).
- Sealed-2025 AUC for M01 is about 0.51–0.54. Any promotion evidence must come from forward shadow, not from this backtest.

## Options considered

1. Model proposes entries (ML-led). Rejected: grows the order-authority surface and has no evidence base.
2. Model scales position size. Rejected: sizing belongs to the sizing/risk policy; mixing it hides the model's own effect.
3. **Model vetoes TA entries (chosen).** It can only remove entries. It never adds entries and never changes size, so it cannot increase exposure.

## Decision

### 1. Veto contract

- Wiring is `ta → gate_veto ← ml | dl | ensemble`. Exactly one strategy per plan (`EXACTLY_ONE_STRATEGY_REQUIRED` stays).
- A raw TA entry intent passes only if the model probability is `>= threshold`. The threshold lives in the pipeline manifest as a node parameter, so it is part of the pipeline identity and digest.
- The surviving intent id is `intent_id(plan_digest, event_id, "gate_veto:<node_id>", ordinal)`; the ordinal is the entry's position among the strategy's entries.
- Exits are never gated. Stop/take-profit/exit-state decisions are produced as today.
- A missing, blocked or unloadable model, a feature-schema mismatch, or a warmup/gap bar produces **no entry**, with a named reason. It never degrades silently to TA-only (RP-02 AC4 stands).
- Every decision records an audit item: model ref, probability, threshold, pass/veto, reason.

### 2. Feature binding

- A model manifest's `ordered_feature_schema` (registry names such as `log_ret_1_1h`) is bound to the runtime feature frame by name list and hash. A mismatch rejects the plan at compile time and the load at run time (`FEATURE_SCHEMA_MISMATCH`).
- The plan's `ordered_feature_names` is the ordered union of the strategy schema and each model schema. The strategy path is unchanged when no model is present.
- Features come from `features/builder.py:build_feature_frame` over the runtime window, causal only, no bfill.

### 3. Allowed formats (all loaders on the pinned allowlist; no pickle/joblib; hash verified before load)

| Format id | Models | Source of truth on ASUS | Parity (vs Lenovo reference) | Notes |
|---|---|---|---|---|
| `portable_bundle_json_v2` | M01 | JSON params | exact within 1e-12 | exists |
| `xgboost_ubj_v1` | M02 | native `.ubj` bytes | probability abs diff ≤ 1e-6 | needs `xgboost` on ASUS; hash of bytes, preprocessing, calibration and feature schema checked first |
| `tree_ensemble_json_v1` | M03, M05, M06 (M04 later) | exported trees/params as JSON | exact traversal in numpy, ≤ 1e-9 | deterministic, no native dependency |
| `onnx_v1` | D01–D04 | ONNX derived from the Lenovo checkpoint | abs diff ≤ 1e-4 on reference vectors shipped in the bundle | needs `onnxruntime` CPU on ASUS; provenance: sha256 of source checkpoint, torch/onnx versions, opset, calibration |

Each format declares: loader id, parity tolerance, resource budget, provenance fields. A loader id outside this table is `LOADER_NOT_ALLOWED`.

### 4. Inference budget and fallback on ASUS

- Model inference runs in a worker process of its own (`runtime/model_sandbox.py`) under a per-call deadline (default 250 ms) and a resident-memory ceiling (default 512 MiB, sampled every ~25 ms while a call runs and once after it, from psutil or /proc; a host that offers neither reports `memory_enforced = False`). A breach kills the worker; the gate turns it into a named block (`MODEL_GATE_BLOCKED:ModelDeadlineError` / `ModelMemoryError` / `ModelUnavailableError`), never a silent technical-only entry, and a failed model cools down for 30 s instead of restarting per bar. Long-lived agents use it by default (`MODEL_ISOLATION=off` switches it off; `MODEL_DEADLINE_MS`, `MODEL_MEMORY_MB` tune it); experiments replay in process because they run on the training host. The load-time ONNX latency check (`INFERENCE_BUDGET_MS`) stays. Address-space rlimits are not used on purpose: ONNX Runtime and numpy reserve far more virtual memory than they touch.
- If a model consumer is not runnable (library absent, parity fail, deadline exceeded), only that consumer is turned off and named. Candidates built from rules alone stay eligible. ASUS never trains.
- Before Phase 3, confirm `onnxruntime` and `xgboost` install on ASUS. If not, the affected formats stay Lenovo-only and are reported as REGISTERED, not RUNNABLE.

### 5. Out of scope, deferred

- R01 RL allocator: no spec yet.
- M04 quantile risk is exported in the tree format but is used only by a risk/sizing policy after a separate spec. It is not an entry veto.
- Registered ≠ deployable. Production authority still follows G0–G7 and the mode ladder; Research never receives Production state or credentials.

### ASUS install check (read-only, 2026-10-03)

Observed over SSH without installing or changing anything: Ubuntu 22.04, system Python 3.10.12 (no pip), Intel i3-6006U (4 cores, AVX2, no AVX-512), 3.8 GB RAM with about 1.9 GB available, 24 GB free disk, shared with other containers. No `indodax_lab` runtime is deployed there yet. Binary wheels for `onnxruntime` (1.16.3), `xgboost` (3.0.5), `numpy` and `scipy` exist for cp310 manylinux x86_64, so both native formats are installable in principle. The real constraints are memory and CPU: the per-bar deadline and memory ceiling in section 4 were measured on this host on 2026-10-03 (see the runbook): every model, including ONNX, is inside the budget. OPS-01 / QA-03 still own the formal qualification. The repo's CI targets Python 3.11; the ASUS runtime image/venv has to be chosen deliberately.

## Contract implications

- `docs/specs/12`, `docs/specs/15` and the contract docs gain the veto contract, the format table and the feature-binding rule.
- New error codes: `MODEL_GATE_BLOCKED:<reason>`, `FEATURE_SCHEMA_MISMATCH` (exists), `LOADER_NOT_ALLOWED` (exists), `PARITY_FAILED`.
- `PlanCompiler` accepts `kind == "model"` refs with a `model_lookup`, and binds model manifest bytes to the verified-artifact dict.

## Security, data, compute

- No unpickling of any external data. Models load only through allowlisted loaders after hash verification.
- No network, no Production state, no live keys in any test or path here.
- ONNX/xgboost add native dependencies on ASUS: gated by the install check above.

## Migration and rollback

Additive. Pipelines without a model node behave exactly as today. Rolling back means disabling the gate node in a new pipeline version; registered model versions stay immutable.

## Consequences and residual risk

- A veto can only reduce trades; with an AUC near 0.5 it may reduce them with no benefit. The decision is auditable per bar, and promotion rests on forward shadow evidence.
- CPU latency of ONNX/xgboost on ASUS is not yet qualified (OPS-01 / QA-03).

## Acceptance evidence required

- Parity suite per format: runtime probability equals offline `predict_proba` on the same rows within the table tolerance.
- Negative tests: altered hash, unknown loader, schema mismatch, missing model → named block, no entry.
- Future-perturbation test; warmup/gap bars produce no decision.
- End-to-end on the first-launch state: a veto run closes fewer trades than the TA-only run on the same data.
