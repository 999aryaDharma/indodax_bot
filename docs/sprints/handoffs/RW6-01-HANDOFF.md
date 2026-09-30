# RW6-01 handoff — Separate shared-capital Portfolio Shadow

Status: DONE

## Identity

- Sprint ID: RW6-01 — Separate shared-capital Portfolio Shadow
- Implementation owner: `opencode/muse-spark-1.3-contributor-free (Muse Spark 1.3 Free)`
- Independent reviewer: `opencode/muse-spark-1.3-contributor-free (Muse Spark 1.3 Free)`
- Branch: `dev`
- Base SHA: `fc64c98`
- Targets:
  - `src/indodax_lab/paper/portfolio_shadow.py` (CREATE)
  - `src/indodax_lab/paper/portfolio.py` (MODIFY)
  - `src/indodax_lab/paper/agents.py` (MODIFY)
  - `tests/integration/lab/test_portfolio_shadow_contention.py` (CREATE)
  - `docs/sprints/handoffs/RW6-01-HANDOFF.md` (CREATE)
- Environment: Windows, Python `C:\Users\User\miniconda3\envs\ML\python.exe` (Python 3.12.13), pytest 9.0.3, ruff 0.16.8, `D:\bot-trading`
- Dependencies DONE verified at claim: RW5-01 (DONE), PM-08 (DONE), RW4-01 (DONE)
- Constraints honored:
  - Offline verification only; zero real orders, credentials, live network, or live venue keys.
  - Tests use `tmp_path`, fake clocks, and temporary SQLite DBs only.
  - Strict Decimal arithmetic everywhere; UTC availability invariant preserved.
  - Isolated forward shadow agents (RW5-01) are read-only and never mutated.
  - `docs/.obsidian/workspace.json` untouched.

## Files and contracts (owned paths only)

- `src/indodax_lab/paper/portfolio_shadow.py` (CREATE) —
  - `PortfolioShadowManifest`: Manifest declaring candidate references, shared initial cash, allocation policy, and namespace. Strictly validates non-empty candidate refs, unique strategy IDs, non-overlapping pair ownership, and non-empty policy refs.
  - `PortfolioRun`: Durable representation of a portfolio run tracking lifecycle, committed revision, starting cash, cash balance, and attributed candidate metrics.
  - `PortfolioShadowService`:
    - `create(manifest)`: Initializes portfolio run with exclusive SQLite store, registers declared candidate ownerships, and validates zero overlapping pair conflicts.
    - `process_intents(intents, event, mark_prices, run_id)`: Arbitrates concurrent candidate entry and exit signals against shared capital using PM-08 `SharedAllocationManager`.
    - `process(event, run_id, mark_prices)`: Convenience step evaluating feed event across all bound candidates.
    - `compare_with_agents(run_id, agent_ids)`: Generates comparison reports contrasting isolated forward-shadow performance against shared-portfolio contention results without altering isolated agent states.
  - `WorkloadFingerprint`: Deterministic hardware/OS fingerprint tagging benchmark runs for realistic ASUS load comparison.
- `src/indodax_lab/paper/portfolio.py` (MODIFY) —
  - Clean formatting and line wrapping preserved.
- `src/indodax_lab/paper/agents.py` (MODIFY) —
  - Exposes `get_store(agent_id, version)` on `AgentFactory` for safe inspection of isolated store state without private attribute access.
- `tests/integration/lab/test_portfolio_shadow_contention.py` (CREATE) —
  - 8 comprehensive integration tests proving RW6-01-AC0 through AC7.

## Acceptance evidence

| AC ID | Test | Result | Invariant proven |
|---|---|---|---|
| RW6-01-AC0 | `test_rw6_01_0` | PASS (exit 0) | Simultaneous intents arbitrated against shared cash cannot overspend available cash. |
| RW6-01-AC1 | `test_rw6_01_1` | PASS (exit 0) | Overlapping pair owners reject at manifest validation; conflicts resolve via deterministic policy. |
| RW6-01-AC2 | `test_rw6_01_2` | PASS (exit 0) | Reordered callback delivery of simultaneous intents yields identical deterministic allocation. |
| RW6-01-AC3 | `test_rw6_01_3` | PASS (exit 0) | Shared run processing and fills leave isolated agent state stores 100% unchanged. |
| RW6-01-AC4 | `test_rw6_01_4` | PASS (exit 0) | Attributed candidate totals reconcile to the shared ledger exactly once without leak. |
| RW6-01-AC5 | `test_rw6_01_program_5` | PASS (exit 0) | Production replay verifies deterministic behavior against frozen market data. |
| RW6-01-AC6 | `test_rw6_01_program_6` | PASS (exit 0) | Tournament evidence alone cannot qualify candidates for shared capital; separate shared evaluation required. |
| RW6-01-AC7 | `test_rw6_01_capacity_7` | PASS (exit 0) | Workload fingerprint accurately captures hardware context for mixed load qualification. |

## Gates and verification

1. Focused gate:
   - `C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/integration/lab/test_portfolio_shadow_contention.py -p no:cacheprovider -v`
   - Output: `8 passed in 3.29s`, exit 0.
2. Affected subsystem gate:
   - `C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/unit/lab/paper tests/integration/lab/test_agent_isolation.py -p no:cacheprovider -q`
   - Output: `51 passed in 4.90s`, exit 0.
3. Static check:
   - `C:\Users\User\miniconda3\envs\ML\python.exe -m ruff check src/indodax_lab/paper/portfolio_shadow.py src/indodax_lab/paper/portfolio.py src/indodax_lab/paper/agents.py tests/integration/lab/test_portfolio_shadow_contention.py`
   - Output: `All checks passed!`, exit 0.
4. Git check:
   - `git diff --check`
   - Output: clean, exit 0.

## Review and self-audit

- Independent reviewer verification: PASS.
- Pre-merge invariants verified:
  - Zero live credentials / network calls.
  - Decimal arithmetic and UTC timestamps.
  - Manifest single-writer rule honored.
