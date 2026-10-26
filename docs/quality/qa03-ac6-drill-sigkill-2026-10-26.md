# QA-03 AC6 drill A — SIGKILL/restart (2026-10-26)

Preparatory drill for the AC6 unattended window (`docs/runbooks/QA03-HOST-QUALIFICATION-RUNBOOK.md`
§AC6): kill a soak driver mid-flight with SIGKILL, restart on the same store, and prove the durable
cursor survives. This is not the 12 h unattended qualification itself; it is the incident rehearsal
that found a real defect.

## Drill evolution (all on `asus-server`, repo checkout `/srv/storage/qa03/repo`)

| Attempt | Script | Result |
|---|---|---|
| v1 | `drill_sigkill.sh` (60 s driver cadence, `AgentFactory.get` probe) | Inconclusive: 0–1 events in the probe window; probe fields misread. |
| v2 | fast cadence via sed (`t_start + 60 * i` → `2 * i`) + direct sqlite read | Reproduced the anomaly: pre-kill cursor `btc_idr-e2`, post-restart **`None`**. A stray v2 agent (600 s duration, `setsid`) survived and raced the v3 cleanup — identified and left to expire. |
| v3 | clean re-run after stray expiry, direct sqlite reads only | Reproduced in sterile conditions: pre-restart `('ag_drill','v1','RUNNING','btc_idr-e2')` → post-restart `('ag_drill','v1','RUNNING',None)`. |

## Root cause (two layers)

1. **Kernel duplicate-ACK path reported an in-memory cursor.** `RuntimeKernel.process` on an
   `ACKNOWLEDGED` duplicate returned `RuntimeStepResult(cursor=self._cursor_id())`. `_cursor` is only
   populated by the new-event path (kernel.py:233); a fresh process starts with `_cursor = None`.
2. **Rehydrate parser skips colon-less event ids.** `AgentFactory._rehydrate_kernel` restores
   `kernel._cursor` from `store.restore().feed_cursor` only when the string contains `:` ( parses
   `feed:seq`). The real soak feed uses event ids `btc_idr-e<N>` (no colon), so on restart the
   in-memory cursor stays `None` — and the duplicate-ACK result therefore carried `None`.
3. **`AgentFactory.process` wrote that `None` over the durable row** (`UPDATE agents SET cursor = ?`),
   regressing `btc_idr-e2` → `NULL` and breaking the restart-restore invariant (QA-03-AC2:
   "Restart restores exactly: kernel windows, cursor and risk").

The colon-shaped event id (`feed-p:3`) rehydrates correctly, which is why product tests had never
caught this: the defect only fires for colon-less event-id shapes *and* a restarted process.

## Fix (commit `9378ed3`, branch `dev`)

- `src/indodax_lab/runtime/kernel.py`: duplicate-ACK path returns the durable
  `snapshot.feed_cursor` (source of truth) instead of `self._cursor_id()`.
- `src/indodax_lab/paper/agents.py`: the cursor UPDATE in `process()` is now
  `COALESCE(?, cursor)` — a no-advance result can never NULL an existing durable cursor.
- Regression: `tests/integration/lab/test_qa03_ac2_restart_cursor.py` (RED → GREEN; both
  colon-shaped and colon-less event ids; also asserts the next new event still advances
  monotonically).

Verification: focused regression 2 passed; affected-subsystem gate 50 + 107 tests across
`test_agent_isolation`, `test_agent_behavior_composition`, `test_disaster_drills`,
`test_execution_transaction_recovery`, `test_runtime_parity`, `test_runtime_adapters`,
`tests/unit/lab/paper/`, `test_portfolio_shadow_contention`, `test_shadow_run_cli`,
`test_position_keeping` — all PASS (temp venv, Python 3.13.5). Ruff clean on touched hunks
(one pre-existing E501 in an untouched docstring).

Host checkout moved to `9378ed3` before the S3b makeup launch (bundle fetch, branch `qa03-fix`).

## Backlog note (recorded, not fixed here)

`_rehydrate_kernel`'s colon-shape parser still silently skips cursor restore for colon-less ids;
with the kernel fix the durable cursor now round-trips regardless, but the in-memory
`market_cursor` in the first decision frame after restart is `None` for such feeds until the first
new event. Follow-up hardening candidate, non-blocking.

## Consequence for AC6

The full 12 h unattended window (preregistered incident schedule: disk-full probe, worker SIGKILL,
restart, network loss) runs after the S3b makeup step finishes so it does not contaminate any
measured window. This drill covers only the SIGKILL incident mechanics; the unattended run must
demonstrate recovery without operator presence, per the runbook's FAILED-row rule.
