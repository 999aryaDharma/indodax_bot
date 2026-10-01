# APP-11 — Canonical Experiment Execution and Causal Regime Runtime Handoff

Status: READY_FOR_INDEPENDENT_REVIEW
Owner: `/root/app11_canonical_experiment`
Branch: `feat/app-11-canonical-experiment`
Worktree: `D:/bot-trading/.worktrees/local-app-canonical-experiment`
Base: `240df869a84218eb64821a8d67f1b953dcfab0d8`

---

## 1. Delivered Scope

1. **Causal Regime Contract (`src/indodax_lab/runtime/regime.py`)**:
   - `CausalRegimeObservation`: Frozen Pydantic contract binding `observation_id`, `pair`, `regime`, `source`, `policy_or_model_id`, `as_of`, `available_at`, `freshness`.
   - Validates UTC-awareness on all timestamps and enforces temporal causality (`available_at >= as_of`).
   - Provides `is_causally_available(ts: datetime) -> bool` (`ts >= available_at`).
   - `RegimeState(StrEnum)`: `BULL`, `BEAR`, `SIDEWAYS`, `RANGING`, `NEUTRAL`, `DOWNTREND`, `STRONG_DOWNTREND`, `UNKNOWN`.

2. **C07 Feature Replay (`src/indodax_lab/backtest/feature_replay.py`)**:
   - `build_c07_feature_rows`: Generates Bollinger bands (`bb_width`, `bb_z`), Wilder RSI (`rsi_14`), Wilder ADX (`adx_14`, `di_spread_14`), and Wilder ATR (`atr_14`).
   - Matches latest causal regime observation available at or before `bar.close_time`.
   - Exposes `C07_FEATURE_COLUMNS`.

3. **CandidateRuntime Parity & Dynamic Schema Dispatch (`src/indodax_lab/runtime/candidate.py`)**:
   - Extended `CandidateRuntime` and `FeatureState` with causal `regimes`.
   - Dynamic feature frame dispatch between `build_c07_feature_rows` and `build_c02_feature_rows`.
   - Schema validation against active feature family (`_C07_FEATURE_COLUMNS` vs `_C02_FEATURE_COLUMNS`), failing closed with `RUNTIME_FEATURE_SCHEMA_MISMATCH`.
   - Aligns `as_of` with observation closed-bar `close_time` for exact strategy decision frame evaluation.

4. **Preserved Available_at Dataset Events (`src/indodax_lab/data/dataset_candles.py`)**:
   - `read_dataset_events`: Converts verified `ParsedCandle`s from immutable partition bytes into `CanonicalMarketEvent`s.
   - Enforces chronology and preserves exact `available_at` from `CandleRecord.available_at` (never overwritten with bar close time).
   - Invariant: `event_time = max(c.close_time, c.available_at)` and `observation.close_time <= event_time`.

5. **Cryptographic RuntimePlan Dependency Verification (`src/indodax_lab/contracts/workbench.py`)**:
   - `verify_runtime_plan_bytes`: Audits raw bytes of pipeline, datasets, sizing, exit, risk, cost, and execution policies against plan artifact refs.
   - Fails closed with `DEPENDENCY_BYTE_HASH_MISMATCH` or `DEPENDENCY_BYTE_MISSING`.

6. **ExperimentService Integration (`src/indodax_lab/evaluation/experiment_service.py`)**:
   - Added `byte_verifier`, `dataset_registry`, and `artifact_lookup` support.
   - Validates dependency bytes prior to execution and reads events via `read_dataset_events`.
   - Runs full canonical backtest generating non-empty child execution orders.

---

## 2. Verification Evidence

### Environment
- OS: Windows 11, Shell: pwsh
- Interpreter: `C:\Users\User\miniconda3\envs\ML\python.exe`
- PYTHONPATH: `src`

### Focused Gate
```text
python -m pytest tests/unit/lab/runtime/test_c07_runtime_regime.py tests/unit/lab/runtime/test_candidate_runtime.py tests/integration/lab/test_canonical_experiment_execution.py -v
26 passed in 14.99s, exit 0
```

### Affected Subsystem Gate
```text
python -m pytest tests/integration/lab/test_dataset_candles.py tests/integration/lab/test_experiment_dispatch.py tests/integration/lab/test_experiment_lifecycle.py -v
108 passed, 6 warnings in 33.79s, exit 0
```

### Linter & Diff Checks
```text
python -m ruff check src/indodax_lab/runtime/regime.py src/indodax_lab/runtime/candidate.py src/indodax_lab/data/dataset_candles.py src/indodax_lab/contracts/workbench.py src/indodax_lab/evaluation/experiment_service.py tests/unit/lab/runtime/test_c07_runtime_regime.py tests/integration/lab/test_canonical_experiment_execution.py
All checks passed!

git diff --check
exit 0
```

---

## 3. Invariants & Negative Cases Tested
- **Temporal Order Invariant**: `available_at < as_of` raises `AVAILABLE_AT_CANNOT_PRECEDE_AS_OF`.
- **Timezone Invariant**: Naive datetimes reject with `UTC_TIMEZONE_AWARE_REQUIRED`.
- **C07 Missing Regime Abstention**: When regime is missing or unobserved, C07 decision strictly abstains (`intents == []`); never defaults to sideways.
- **Future/Stale Regime Abstention**: Future-dated regimes relative to bar close do not leak and result in abstention.
- **Downtrend Knife-Catching Rejection**: Under `DOWNTREND`, oversold condition is rejected without order emission.
- **Schema Mismatch**: Feature set mismatch with `RuntimePlan.ordered_feature_names` raises `RUNTIME_FEATURE_SCHEMA_MISMATCH`.
- **Corrupt Partition Fail-Closed**: Tampered partition bytes fail closed with `DatasetQualityError`.
- **Dependency Bytes Tampering Fail-Closed**: Modified policy/pipeline bytes fail closed with `DEPENDENCY_BYTE_HASH_MISMATCH`; missing bytes raise `DEPENDENCY_BYTE_MISSING`.
- **Availability Preservation**: `event.available_at` matches `CandleRecord.available_at` and is never replaced by bar close time.
