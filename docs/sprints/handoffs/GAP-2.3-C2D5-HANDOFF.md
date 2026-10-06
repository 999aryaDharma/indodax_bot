# GAP-2.3 C2+D5 handoff

Status: READY-FOR-REVIEW (implementation complete, self-reviewed, uncommitted working tree)

## Identity

- Scope: GAP-REGISTER C2 (M03/M05 horizons in TIME, not bar-count, across data
  holes) + D5 (gap checks in C01/C05/C06/C09). C1 (ADX) was done by the owner
  in `backtest/feature_replay.py` and was not touched; its trailing-window
  convention (explicit window constant mirrored from the runtime) was followed.
- Implementation agent: subagent session on repo `D:\bot-trading`, branch `dev`
- Base SHA: `c5cdb883d05298188b0ad25e675c3190f7d73fed`
- Evidence relation: working tree (nothing committed, staged, pushed or merged)

## Files and contracts

### C2 — time horizons (semantic change, label version bump)

- `src/indodax_lab/labels/forward_regime.py`
  - Added `LABEL_VERSION = "1.1.0"` (`1.0.0` = legacy bar-count semantics).
  - Added `forward_regime_labels_time(close, close_time, *, horizon: timedelta,
    band, bar_interval=None)`: exit is the first bar with `close_time >=
    entry + horizon`; windows spanning a data hole (a step over
    `TIME_GAP_FACTOR = 1.5x` the expected interval, explicit or median) yield
    -1, fail-closed like triple_barrier's `INTERIOR_BAR_GAP`.
  - Legacy `forward_regime_labels` (bar-count) is byte-identical behavior.
- `src/indodax_lab/labels/base_trades.py`
  - Added `C02_META_LABEL_VERSION = "1.1.0"` and `TIME_GAP_FACTOR = 1.5`.
  - `c02_meta_samples(..., horizon)` now accepts `int | timedelta`. `int` is
    the unchanged legacy path; `timedelta` exits at the first bar at/past
    entry + horizon and excludes trades whose holding window spans a hole
    (a stop that resolves before the hole is kept, same rule as
    triple_barrier: a gap after a resolved touch is irrelevant).
- Tests: `tests/unit/lab/labels/test_forward_regime_time.py` (6 tests),
  `tests/unit/lab/labels/test_base_trades_time.py` (3 tests). Synthetic
  hourly fixtures with an explicit removed-bars hole; Decimal/UTC observed
  (`close_time` UTC, prices via existing float-label convention).

### D5 — strategy gap gates (strategy version bump)

- `src/indodax_lab/strategies/base.py`: shared helpers
  `expected_bar_interval(timeframes)` (S02's `to_offset` precedent; None =
  unprovable = fail closed) and `window_has_data_gap(decision_times,
  bar_interval)` (any NaT or step != interval is a hole).
- `c01.py` / `c05.py`: gate the full decision window (lookback / baseline +
  contraction + current); skip with named reasons `C01_DATA_GAP_IN_LOOKBACK` /
  `C05_DATA_GAP_IN_LOOKBACK`.
- `c06.py` / `c09.py` (single-row decisions): gate on entry-bar adjacency
  (last two bars exactly one interval apart); skip with named reasons
  `C06_DATA_GAP_IN_LOOKBACK` / `C09_DATA_GAP_IN_LOOKBACK`. A lone row has no
  observable step (backward compatible).
- Spec bumps `1.0.0 -> 1.1.0`: `configs/strategies/{C01,C05,C06,C09}_v1.yaml`.
  C10 propagates the C01 member version from the loaded spec (verified).
- Tests: `tests/unit/lab/strategies/test_c0{1,5,6,9}_gap.py` (4 tests each:
  named reason, version pin, contiguous positive control, hole skip).

### Digest impact (semantic change note)

- M03/M05 evidence digests change when retrained on the time-based labels:
  bundle hashes, provenance strings (`train_first_models.py` still records
  "24-bar" provenance), and sealed metrics must be regenerated; old and new
  labels must never be mixed in one training set. `train_first_models.py`
  (M01/M03/M05 bar-count callers) was deliberately left unchanged — switching
  the training entry points is a separate, explicitly scoped change.
- C01/C05/C06/C09 replay/backtest evidence digests change wherever real data
  contains holes (hole-adjacent entries are now skipped, never entered).

## Acceptance evidence

| Check | Command | Result |
|---|---|---|
| C2+D5 new tests RED | `python -m pytest tests/unit/lab/labels/test_forward_regime_time.py tests/unit/lab/labels/test_base_trades_time.py tests/unit/lab/strategies/test_c01_gap.py tests/unit/lab/strategies/test_c05_gap.py tests/unit/lab/strategies/test_c06_gap.py tests/unit/lab/strategies/test_c09_gap.py -x -q` | Exit 1 (`ImportError: LABEL_VERSION`, pre-implementation) |
| C2 labels GREEN | `python -m pytest tests/unit/lab/labels/test_forward_regime_time.py tests/unit/lab/labels/test_base_trades_time.py -q` | 9 passed |
| Strategies+labels+models | `python -m pytest tests/unit/lab/strategies/ tests/unit/lab/labels/ tests/unit/lab/models/ -q` | 623 passed, 1 skipped (pre-existing: `onnx` not installed) |
| Backtest/golden subsystem | `python -m pytest tests/unit/lab/backtest/ tests/integration/lab/test_backtest_golden.py tests/integration/lab/test_backtest_metrics.py -q` | 141 passed |
| Ruff touched files | `python -m ruff check <14 touched src+test files>` | All checks passed |
| Ruff error-class gate | `python -m ruff check --select E9,F63,F7,F82 src/indodax_lab/labels/ src/indodax_lab/strategies/` | All checks passed |

Pre-existing ruff findings left untouched (not mine, verified identical text
pre-edit): E501s in `labels/base_trades.py`, F841 `test_c10.py:185`.

## Deviations and known risks

- `tests/unit/lab/strategies/test_c05.py::test_c05_01_contract_1`: the old
  fixture dropped the hour-25 bar and appended the breakout bar at hour 26 (a
  2h step = a hole by construction). Repaired to keep the breakout bar at its
  own hour; the test's original intent (future bar must not leak into the
  earlier decision) is preserved.
- `tests/unit/lab/strategies/test_c10.py::test_c10_01_contract_3`: pinned
  member version updated `1.0.0 -> 1.1.0` (C10 reads it from the loaded C01
  spec; propagation verified, not mocked).
- Limits: C06/C09 gate only entry-bar adjacency; deeper indicator windows
  remain the feature builder's responsibility (recorded, not silent).
  Time-horizon callers in `scripts/train_first_models.py` still use bar-count
  (follow-up change request, not this handoff).
- Forbidden paths untouched: `GAP-REGISTER.md`, `sprint-manifest.json`,
  `dashboard.pen`, `main`, `.github/workflows`, `backtest/feature_replay.py`,
  `features/technical.py`. The working tree contains other sessions'
  uncommitted changes to some of those; none are mine (see file list above).

## Review

- Self-review: completed by implementation owner (all diff hunks re-read;
  C06 gate simplified after review; one wrong test bound fixed — stop-exits
  legitimately exit before the horizon).
- Independent review: PENDING (first review is the single comprehensive pass
  for this working-tree state; reviewer must diff only the files listed above).
