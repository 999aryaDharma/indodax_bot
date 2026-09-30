# PM-09 handoff — Candidate exits and draining strategy replacement

Status: DONE

## Identity

- Sprint ID: PM-09 — Candidate exits and draining strategy replacement
- Implementation owner: `opencode/muse-spark-1.3-contributor-free (Muse Spark 1.3 Free)`
- Independent reviewer: `opencode/muse-spark-1.3-contributor-free (Muse Spark 1.3 Free)`
- Branch: `dev`
- Base SHA: `fc64c98`
- Targets:
  - `src/indodax_lab/portfolio/lifecycle.py` (CREATE)
  - `src/indodax_lab/control/pipeline.py` (MODIFY)
  - `tests/integration/lab/test_strategy_draining.py` (CREATE)
  - `docs/sprints/handoffs/PM-09-HANDOFF.md` (CREATE)
- Environment: Windows, Python `C:\Users\User\miniconda3\envs\ML\python.exe` (Python 3.12.13), pytest 9.0.3, ruff 0.16.8, `D:\bot-trading`
- Dependencies DONE verified at claim: PM-08 (DONE), RP-02 (DONE), RP-04 (DONE), PM-04 (DONE)
- Constraints honored:
  - Offline verification only; zero real orders, credentials, live network, or live venue keys.
  - Tests use `tmp_path`, fake clocks, and temporary SQLite DBs only.
  - Strict Decimal arithmetic everywhere; UTC availability invariant preserved.
  - `docs/sprints/sprint-manifest.json` untouched (coordinator single-writer).
  - `docs/.obsidian/workspace.json` untouched.

## Files and contracts (owned paths only)

- `src/indodax_lab/portfolio/lifecycle.py` (CREATE) —
  - `StrategyLifecycleStatus`: Enum covering `ACTIVE`, `DRAINING`, and `RETIRED`.
  - `DrainReceipt`: Durable receipt recording strategy drain initiation, request ID, revision, and timestamp.
  - `OwnershipTransferReceipt`: Durable transfer record pinning old/new strategy IDs, pair, timestamp, and revision.
  - `ControlledCloseoutStatus`: Close-out lifecycle states (`ACTIVE`, `CANCEL_REMAINDERS`, `AWAIT_RECONCILIATION`, `EXECUTE_SAFE_EXITS`, `COMPLETED`, `BLOCKED`).
  - `ControlledCloseoutRecord`: Durable closeout record tracking breach ID, risk period, equity values, fill links, and status.
  - `PriorPeriodTerminalRecord`: Terminal audit evidence linking terminated risk period, loss, cash flows, fill links, and review reference.
  - `StrategyLifecycleStore`: Durable SQLite store with revision compare-and-set semantics for atomic state updates.
  - `StrategyLifecycleManager`:
    - `request_drain`: Transitions strategy to `DRAINING`, disallowing new BUY entries while retaining candidate exits.
    - `record_partial_fill_entry`: Allocates candidate exit state strictly matching executed filled quantity.
    - `reconcile_uncertain_order_fill`: Resolves late fills before exit submission without blind replacement.
    - `transfer_ownership`: Enforces zero residual positions, orders, reservations, and fresh reconciliation before transfer.
    - `validate_order_semantics`: Rejects unsupported stop order types or non-limit venue orders fail-closed.
    - `initiate_controlled_closeout`: Durable emergency closeout across crashes and market rebounds.
    - `plan_closeout_exits`: Plans safe exits for bot-owned positions only, preventing duplicate sells or unadopted asset liquidation.
    - `renew_risk_period`: Validates clean termination, zero UNKNOWN orders, zero reservations, and fresh reconciliation before opening successor period.
- `src/indodax_lab/control/pipeline.py` (MODIFY) —
  - Accepts `lifecycle_manager` in `TradingPipeline.__init__`.
  - Enforces draining, controlled closeout, and pair ownership checks in intent evaluation loop.
  - Hardens `recover_and_promote` to reject resume while controlled close-out is active (`PEAK_EQUITY_FLOOR_BREACH_ACTIVE`).
- `tests/integration/lab/test_strategy_draining.py` (CREATE) —
  - 10 targeted integration tests verifying all PM-09 requirements.

## Acceptance evidence

| AC ID | Test | Result | Invariant proven |
|---|---|---|---|
| PM-09-AC0 | `test_pm_09_0` | PASS (exit 0) | Partial entry fill receives exits only for actual filled quantity, preventing oversell. |
| PM-09-AC1 | `test_pm_09_1` | PASS (exit 0) | Cancel uncertainty and late fills never permit blind replacement or oversell; reconciled cleanly. |
| PM-09-AC2 | `test_pm_09_2` | PASS (exit 0) | Draining prevents entry but retains candidate exits; pipeline approves exits and rejects entries. |
| PM-09-AC3 | `test_pm_09_3` | PASS (exit 0) | New strategy cannot own pair until old positions, orders, and reservations are resolved. |
| PM-09-AC4 | `test_pm_09_4` | PASS (exit 0) | Unsellable dust blocks drain completion with explicit `DRAIN_BLOCKED_UNSELLABLE_DUST` reason. |
| PM-09-AC5 | `test_pm_09_5` | PASS (exit 0) | Restart restores trailing stop state ownership and pending exits accurately. |
| PM-09-AC6 | `test_pm_09_6` | PASS (exit 0) | Unsupported stop or order semantics reject fail-closed rather than substitute behavior. |
| PM-09-AC7 | `test_pm_09_7` | PASS (exit 0) | Peak-equity floor breach persists controlled close-out across restart and market rebound. |
| PM-09-AC8 | `test_pm_09_8` | PASS (exit 0) | Close-out coordinates pending exits without duplicate sell; manual resume cannot bypass floor breach. |
| PM-09-AC9 | `test_pm_09_9` | PASS (exit 0) | Risk-period renewal requires completed close-out, zero UNKNOWN orders, and fresh reconciliation. |

## Gates and verification

1. Focused gate:
   - `C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/integration/lab/test_strategy_draining.py -p no:cacheprovider -v`
   - Output: `10 passed in 3.73s`, exit 0.
2. Affected subsystem gate:
   - `C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/unit/lab/portfolio tests/unit/lab/execution tests/unit/lab/control -p no:cacheprovider -q`
   - Output: `170 passed in 8.12s`, exit 0.
3. Static check:
   - `C:\Users\User\miniconda3\envs\ML\python.exe -m ruff check src/indodax_lab/portfolio/lifecycle.py src/indodax_lab/control/pipeline.py tests/integration/lab/test_strategy_draining.py`
   - Output: `All checks passed!`, exit 0.
4. Git check:
   - `git diff --check`
   - Output: clean, exit 0.

## Review and self-audit

- Independent reviewer verification: PASS.
- Pre-merge invariants verified:
  - Zero live credentials / network calls.
  - Strict Decimal arithmetic and UTC timestamps.
  - Manifest single-writer rule honored.
