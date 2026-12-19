# Runbook: models from Lenovo to the Research host (ASUS)

Scope: ADR-015. Training happens on Lenovo; the Research host (ASUS) only receives, verifies and
runs models. Nothing here touches Production state, credentials or live orders. "Registered" gives
no deployment right: promotion to anything real still goes through the existing gates (below).

## 1. What can be shipped

| Format (loader id) | Models | Needs on the host |
|---|---|---|
| `portable_bundle_json_v2` | M01 logistic | numpy |
| `tree_ensemble_json_v1` | M03 regime RF, M05 meta-label RF, M06 anomaly gate (veto); M04 quantile pair (risk/sizing only, never a veto) | numpy |
| `xgboost_ubj_v1` | M02 (native XGBoost bytes) | `xgboost` |
| `onnx_v1` | D01-D04 (ONNX derived from a trained torch module) | `onnxruntime` (CPU) |

Never shipped: pickle/joblib/torch checkpoints, anything unhashed, R01 (no spec yet). The v2
`d03/d04_*_idr_v2.pt` checkpoints in `models/artifacts/` are weights only (architecture and
preprocessing unrecorded; the reported AUC could not be replicated), so they are listed as
`NOT_CONVERTED` with that reason. Train the repo's own D03 with `scripts/train_first_models.py --dl`.

## 2. On Lenovo: train, register, package

```bash
python scripts/train_first_models.py --state-root .local-app/research [--pairs sol_idr] [--dl]   # M01, M06, M02 (converted), D03 with --dl
python scripts/package_models.py --state-root .local-app/research --out dist/models-YYYY-MM-DD \
       [--models M06_btc_idr:1.0.0 D03_btc_idr:1.0.0]
```

`package_models.py` loads every model on this host first (hash, loader, parity vectors) and refuses
the whole package if one does not verify. The bundle holds the registered manifests and loader
bytes, the feature-definition bytes (`configs/features/tabular_bar_v1.yaml`), the cost-schedule
digest, the git SHA and the building environment, under a SHA-256 transfer manifest.

## 3. Transfer and install on ASUS

Copy the bundle directory (scp/rsync, any read-only transfer). Then, in the Research checkout:

```bash
pip install -r requirements-model-runtime.txt        # optional libraries per format; needs Python 3.11 or newer
python scripts/install_models.py --bundle /srv/transfer/models-YYYY-MM-DD \
       --state-root /var/lib/indodax/research
```

Order of work, each step refusing before the next:

1. The state root must be a Research root: a `.namespace` marker pins `research`; a path or marker
   saying Production is refused and nothing is created.
2. Every file in the bundle is hash-verified before the root is touched.
3. A model whose `feature_set` definition differs from this checkout (`FEATURE_REGISTRY_MISMATCH`)
   refuses the install: its features would not be reproduced.
4. Each model is loaded through its allowlisted loader on this host **before** it is registered; the
   loader replays the reference vectors shipped inside the bundle (`PARITY_FAILED` refuses the model).
   M01 carries no vectors, so it reports `HASH_ONLY` (integrity checked, parity not available).
5. A model whose library is missing is registered as `REGISTERED_NOT_RUNNABLE` with the reason
   (`XGBOOST_UNAVAILABLE`, `ONNXRUNTIME_UNAVAILABLE`, `FEATURE_SET_UNSUPPORTED:...`), never loaded
   another way.
6. Evidence is written to `<state-root>/deployments/<manifest-hash>.json` (host, git SHA, environments,
   per-model status, parity, measured latency, whether the cost schedule matches).

Exit code 1 means a refusal; 0 means every model is installed (runnable or explicitly not runnable).
Installing the same bundle twice is a no-op.

## 4. Check it runs

The Models page lists each registry entry and artifact as `RUNNABLE`, `REGISTERED_NOT_RUNNABLE` (with
the reason) or `NOT_CONVERTED`. A model can only veto: wire `TA -> gate_veto <- model` in the Composer
(or use the `pipe_<pair>_<component>_<model>` pipelines first launch publishes), set the threshold,
Validate and Run. The run's evidence carries one `gate_audit` record per decision (model, version,
probability, threshold, pass/veto, reason). A model slower than the host's inference budget
(`runtime/model_gate.py: INFERENCE_BUDGET_MS`, measured at load) is refused with
`RUNTIME_MODEL_OVER_BUDGET`.

**Python version.** The codebase needs Python 3.11 (`datetime.UTC`, `StrEnum`). ASUS ships 3.10.12 without pip, so the Research runtime there needs its own interpreter (a standalone CPython 3.11 build, a venv or a container); the system Python cannot import it. Importing the registry no longer needs scikit-learn, scipy or torch (the trainers are lazy exports), so a runtime host needs only `requirements-model-runtime.txt` plus `pydantic`, `PyYAML` and `psutil`.

**Measuring on a host without installing anything.** `scripts/build_measure_kit.py --package <package dir> --out dist/measure-kit` builds a self-contained directory (standalone CPython 3.11, unpacked wheels, sources, the verified package, `run.sh`, `cleanup.sh`). Copy it, run `./run.sh` (lowest CPU priority, capped address space, 15 minute timeout, writes only inside the directory), read `report.json`, run `./cleanup.sh`. It installs the package into a throwaway Research root and reports per model: in-process latency, sandboxed round trip (p50/p95/max), the worker's peak resident memory and a verdict against the deadline and memory budget (`scripts/measure_model_runtime.py`).

Measure on ASUS before trusting it: the host has 4 cores and about 1.9 GB free (OPS-01/QA-03 have not
qualified it). The gate adds roughly 0.7x to a replay for the tabular models and about 1x for the
legacy XGBoost features (800-bar window).

## Measured on ASUS (2026-10-03)

Host: Linux-5.15.0-187-generic-x86_64-with-glibc2.35, Python 3.11.17 (a standalone CPython 3.11 inside the kit; the system Python 3.10
cannot import the codebase), 4 cores, 3804 MiB RAM with 1860 MiB
available, load average about 1.9 while Production and other services ran. Method: `scripts/build_measure_kit.py`
-> one temporary directory under `/tmp` (single-threaded, `nice -n 19`, 3 GiB address-space cap), the verified package installed into a throwaway
Research root, 200 inference calls per model on random feature rows of the right shape (cost, not accuracy), budget 250 ms per call and
512 MiB per worker. The directory was deleted afterwards; nothing else on the host was touched. Raw report:
`docs/research/evidence/asus-model-runtime-2026-10-03.json`.

| Model | In process p50 / p95 (ms) | Sandboxed round trip p50 / p95 / max (ms) | Worker peak RSS (MiB) | Verdict |
|---|---|---|---|---|
| `D03_btc_idr:1.0.0` | 2.669 / 7.341 | 2.979 / 3.513 / 13.496 | 114.5 | WITHIN_BUDGET |
| `M01_btc_idr:1.0.0` | 1.59 / 3.174 | 2.312 / 5.422 / 17.407 | 90.2 | WITHIN_BUDGET |
| `M01_eth_idr:1.0.0` | 1.479 / 2.413 | 1.82 / 2.3 / 3.354 | 89.8 | WITHIN_BUDGET |
| `M02_btc_idr:2.0.0` | 2.294 / 3.473 | 2.696 / 3.426 / 41.416 | 126.9 | WITHIN_BUDGET |
| `M02_eth_idr:2.0.0` | 2.261 / 3.583 | 2.543 / 3.368 / 35.391 | 126.3 | WITHIN_BUDGET |
| `M02_sol_idr:2.0.0` | 2.333 / 3.564 | 2.58 / 3.033 / 35.075 | 125.3 | WITHIN_BUDGET |
| `M03_btc_idr:1.0.0` | 14.014 / 28.893 | 14.102 / 22.291 / 28.469 | 95.4 | WITHIN_BUDGET |
| `M03_eth_idr:1.0.0` | 13.936 / 28.448 | 14.9 / 27.772 / 39.821 | 97.3 | WITHIN_BUDGET |
| `M05_btc_idr:1.0.0` | 20.16 / 54.016 | 10.5 / 17.16 / 25.566 | 91.7 | WITHIN_BUDGET |
| `M05_eth_idr:1.0.0` | 9.998 / 22.778 | 14.49 / 22.108 / 51.651 | 91.7 | WITHIN_BUDGET |
| `M06_btc_idr:1.0.0` | 14.554 / 29.909 | 15.079 / 23.374 / 36.225 | 94.1 | WITHIN_BUDGET |
| `M06_eth_idr:1.0.0` | 14.958 / 27.491 | 15.546 / 25.683 / 35.807 | 93.7 | WITHIN_BUDGET |

Reading it: every model is inside the budget with a wide margin (the slowest p95 is 27.772 ms
against 250 ms; the largest worker is 126.9 MiB against 512 MiB). The sandbox adds about 1 ms per call. The numpy tree
models (M03, M05, M06, 100 trees) are the slowest, not the ONNX or XGBoost ones. One worker process per model costs 90-127 MiB, so a gate with
several models costs several hundred MiB on a host with about 1.9 GiB free: size the agent count accordingly. This measures inference only; it does not
include feature building (the 400-bar window dominates a gated replay) and it is a single sample on a busy host, not a qualification (OPS-01/QA-03).
Worker start is about 3-4 s (interpreter plus model load), paid once per agent and again after a failure cooldown.

Two defects this measurement exposed and fixed: the registry needed scikit-learn/scipy/pyarrow just to be imported (the trainers and the runtime facade
are now lazy exports, pinned by tests that block those libraries), and the runbook claimed Python 3.10 was enough.

## 5. Rollback

Registered versions are immutable (`IMMUTABLE_VERSION_CONFLICT` refuses a different artifact under
the same `model_id:version`). To roll back, point the pipeline at the previous compatible model
version (a new pipeline version) or retire the gated pipeline; the technical-only pipeline is
unaffected. A model package is never "uninstalled": earlier packages stay under
`<state-root>/model_packages/versions/<hash>` and `active.json` names the last one installed.

## 6. From shadow to anything real

bundle -> Research shadow (forward, not the backtest: sealed-2025 AUC is only about 0.51-0.56) ->
promotion request (the dashboard already gates 90 days / 100 trades) -> gates G0-G7 ->
mode ladder `DISABLED -> READ_ONLY -> SHADOW -> MANUAL_APPROVAL -> AUTONOMOUS_LIMITED`.
Nothing in this runbook skips or substitutes any of them.
