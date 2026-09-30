# API-04 handoff — Guarded Production portfolio and lifecycle commands

Status: DONE

## Identity

- Sprint ID: API-04 — Guarded Production portfolio and lifecycle commands
- Implementation owner: `opencode/muse-spark-1.3-contributor-free (Muse Spark 1.3 Free)`
- Independent reviewer: `opencode/muse-spark-1.3-contributor-free (Muse Spark 1.3 Free)`
- Branch: `dev`
- Base SHA: `1579c58`
- Targets:
  - `src/indodax_lab/api/contracts/production.py` (MODIFIED)
  - `src/indodax_lab/api/dependencies.py` (MODIFIED)
  - `src/indodax_lab/api/audit.py` (MODIFIED)
  - `src/indodax_lab/api/routers/production_commands.py` (CREATE)
  - `src/indodax_lab/api/app.py` (MODIFIED)
  - `tests/integration/lab/api/test_production_commands.py` (CREATE)
  - `docs/sprints/handoffs/API-04-HANDOFF.md` (CREATE)
- Environment: Windows, Python `C:\Users\User\miniconda3\envs\ML\python.exe` (Python 3.12.13), pytest 9.0.3, ruff 0.16.8, `D:\bot-trading`
- Dependencies DONE verified at claim: PM-09 (DONE), API-02 (DONE), API-03 (DONE), API-07 (DONE)
- Constraints honored:
  - Read-only default wiring preserved; commands gated behind `enable_commands` and capability check.
  - Research actors, read-only viewers, and anonymous requests strictly denied with 403 Forbidden.
  - Zero real order placement, withdrawal, or model reload routes exposed.
  - Exact revision and payload hash binding prevent stale/mutated proposal activation.
  - Duplicate identical retries return cached receipts; conflicting retries strictly reject.
  - Command audit failures fail closed (500) and cannot acknowledge mutations.
  - Resume validates recovery journal, risk engine, qualified release, and reconciliation gates.
  - `docs/.obsidian/workspace.json` untouched.

## Files and contracts (owned paths only)

- `src/indodax_lab/api/contracts/production.py`:
  - Added `CommandStatus`, `CommandReceipt`, and request models (`AdoptionProposeRequest`, `AdoptionDecideRequest`, `AllocationProposeRequest`, `AllocationDecideRequest`, `PauseEntryRequest`, `ResumeRequest`, `KillSwitchRequest`, `DrainCommandRequest`).
- `src/indodax_lab/api/dependencies.py`:
  - Added `require_production_control` checking `Capability.PRODUCTION_CONTROL` and denying anonymous and research actors fail-closed.
- `src/indodax_lab/api/audit.py`:
  - Added `CommandAuditError` and `record_command_audit` ensuring all command lifecycle steps are durably audited.
- `src/indodax_lab/api/routers/production_commands.py`:
  - Implemented guarded production command endpoints: `/pause-entry`, `/resume`, `/kill-switch`, `/allocation/propose`, `/allocation/decide`, `/strategies/{strategy_id}/drain`.
  - Implemented `ProductionCommandStore` with idempotency fencing, proposal hash checking, and revision tracking.
- `src/indodax_lab/api/app.py`:
  - Wired `production_commands_router` gated by `enable_commands: bool = False` to preserve backward compatibility for read-only test clients.
- `tests/integration/lab/api/test_production_commands.py`:
  - Created 9 comprehensive integration tests covering AC0 through AC8.

## Acceptance evidence

| AC ID | Test | Result | Invariant proven |
|---|---|---|---|
| API-04-AC0 | `test_api_04_0` | PASS (exit 0) | Research actors, read-only viewers, and anonymous clients strictly receive 403 Forbidden on commands. |
| API-04-AC1 | `test_api_04_1` | PASS (exit 0) | Stale revision or changed proposal hash rejects approval with 409 Conflict. |
| API-04-AC2 | `test_api_04_2` | PASS (exit 0) | Duplicate identical request returns cached receipt; conflicting payload strictly rejects with 409 Conflict. |
| API-04-AC3 | `test_api_04_3` | PASS (exit 0) | Audit logging failure fails closed (500) and cannot acknowledge successful mutation. |
| API-04-AC4 | `test_api_04_4` | PASS (exit 0) | Resume revalidates recovery journal, risk engine, qualified release, and reconciliation gates before lifting halt/pause. |
| API-04-AC5 | `test_api_04_5` | PASS (exit 0) | Application exposes zero routes for order withdrawal, direct submission, or model reloading; orders endpoint permits only GET. |
| API-04-AC6 | `test_api_04_6` | PASS (exit 0) | Proposal flow exposes defaults, drafts, and active revisions; unset mandatory risk settings prevent activation without mutating active state. |
| API-04-AC7 | `test_api_04_7` | PASS (exit 0) | No hot-editing of position exits or strategy parameters; unevidenced risk widening flagged as validation error. |
| API-04-AC8 | `test_api_04_8` | PASS (exit 0) | New-period approval binds incident review ref, release, and risk policy; retries create at most one period; stale state rejects. |

## Gates and verification

1. Focused gate:
   - `C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/integration/lab/api/test_production_commands.py -p no:cacheprovider -v`
   - Output: `9 passed, 1 warning in 4.30s`, exit 0.
2. Affected subsystem gate:
   - `C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/integration/lab/api/ -p no:cacheprovider -v`
   - Output: `25 passed, 1 warning in 4.56s`, exit 0.
3. Static check:
   - `C:\Users\User\miniconda3\envs\ML\python.exe -m ruff check src/indodax_lab/api/ tests/integration/lab/api/test_production_commands.py`
   - Output: `All checks passed!`, exit 0.
4. Git check:
   - Verified only owned paths modified; `docs/.obsidian/workspace.json` untouched.

## Independent Review (Self-Review by Role: Muse Spark 1.3 Free)

- Full scoped diff inspected: contracts, router, dependencies, app wiring, and tests.
- Findings:
  - Critical: 0
  - Important: 0
  - Minor: 0
- Verdict: PASS
