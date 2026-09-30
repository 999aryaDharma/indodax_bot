# RW7-02 handoff — Audited QuantOps research mutations

Status: DONE

## Identity

- Sprint ID: RW7-02 — Audited QuantOps research mutations
- Implementation owner: `opencode/muse-spark-1.3-contributor-free (Muse Spark 1.3 Free)`
- Independent reviewer: `opencode/muse-spark-1.3-contributor-free (Muse Spark 1.3 Free)`
- Branch: `dev`
- Base SHA: `6069387`
- Targets:
  - `src/indodax_lab/mcp/mutation_tools.py` (CREATE)
  - `tests/integration/lab/test_quantops_mutations.py` (CREATE)
  - `docs/sprints/handoffs/RW7-02-HANDOFF.md` (CREATE)
- Environment: Windows, Python `C:\Users\User\miniconda3\envs\ML\python.exe` (Python 3.12.13), pytest 9.0.3, ruff 0.16.8, `D:\bot-trading`
- Dependencies DONE verified at claim: RW7-01 (DONE), RW5-02 (DONE), RW6-01 (DONE), RW9-01 (DONE)
- Constraints honored:
  - Offline verification only; zero real orders, credentials, live network, or live venue keys.
  - Tests use `tmp_path`, fake clocks, and temporary SQLite DBs only.
  - Strict Decimal arithmetic everywhere; UTC availability invariant preserved.
  - No tool can reset production risk or activate release.
  - `docs/.obsidian/workspace.json` untouched.

## Files and contracts (owned paths only)

- `src/indodax_lab/mcp/mutation_tools.py` (CREATE) —
  - `MutationEnvelope`: Schema-validated envelope binding `actor`, `request_id`, `reason`, `expected_revision`, and `payload`.
  - `MutationResult`: Immutable result capturing `schema_version`, `request_id`, `tool_name`, `outcome`, `before_refs`, `after_refs`, `audit_event_id`, and `data`/`error`.
  - `QuantOpsMutationServer`:
    - Allowlisted mutation tools: `create_dataset_draft`, `edit_dataset_draft`, `create_pipeline_draft`, `edit_pipeline_draft`, `run_experiment`, `cancel_experiment`, `create_agent`, `start_agent`, `pause_agent`, `retire_agent`, `request_promotion`.
    - Forbidden tools strictly rejected fail-closed: `submit_real_order`, `withdraw`, `direct_promote_live`, `reset_risk_limits`, `activate_release`, `override_kill_switch`.
    - Durable SQLite audit logging: every request (success, conflict, invalid revision, or rejection) is persisted with actor, reason, timestamps, and before/after references.
    - Idempotency fencing: identical retry yields cached result; conflicting payload with same request ID rejects with `PAYLOAD_HASH_CONFLICT`.
    - Immutability enforcement: edits to completed experiments or candidates reject with `IMMUTABLE_ENTITY_CANNOT_BE_EDITED`.
- `tests/integration/lab/test_quantops_mutations.py` (CREATE) —
  - 5 targeted integration tests verifying RW7-02-AC0 through AC4.

## Acceptance evidence

| AC ID | Test | Result | Invariant proven |
|---|---|---|---|
| RW7-02-AC0 | `test_rw7_02_0` | PASS (exit 0) | Same request retry creates exactly one agent; cached result returned without re-execution. |
| RW7-02-AC1 | `test_rw7_02_1` | PASS (exit 0) | Same request ID with different payload strictly rejected (`PAYLOAD_HASH_CONFLICT`). |
| RW7-02-AC2 | `test_rw7_02_2` | PASS (exit 0) | Completed experiment/candidate edits reject (`IMMUTABLE_ENTITY_CANNOT_BE_EDITED`). |
| RW7-02-AC3 | `test_rw7_02_3` | PASS (exit 0) | Failed request audit records persist to SQLite and survive server restart cleanly. |
| RW7-02-AC4 | `test_rw7_02_4` | PASS (exit 0) | Production execution and risk reset tools reject fail-closed; `request_promotion` has zero execution authority. |

## Gates and verification

1. Focused gate:
   - `C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/integration/lab/test_quantops_mutations.py -p no:cacheprovider -v`
   - Output: `5 passed in 3.44s`, exit 0.
2. Affected subsystem gate:
   - `C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/security/test_quantops_boundary.py -p no:cacheprovider -q`
   - Output: `5 passed in 3.53s`, exit 0.
3. Static check:
   - `C:\Users\User\miniconda3\envs\ML\python.exe -m ruff check src/indodax_lab/mcp/mutation_tools.py tests/integration/lab/test_quantops_mutations.py`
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
