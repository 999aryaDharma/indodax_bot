# QA-03 AC6 unattended 12 h qualification — preregistration (committed before launch)

Owner-approved 2026-12-07 (owner: arya, session "lanjutkan semuanya": ASUS baseline + AC6 12 h).
Fills the AC6 table of `docs/runbooks/QA03-HOST-QUALIFICATION-RUNBOOK.md`. Host tooling only, in
`/srv/storage/qa03/` (supervisor `ac6_supervisor.sh`, driver `soak_agent.py`, `drill_diskfull.py`);
repo checkout `9378ed3`. No credentials, no Indodax network, no training, no Docker change, no
co-tenant touched.

## Host profile (changed)

ASUS now reports MemTotal ≈ 11 GiB (was 3.7 GiB for every AC4 sample), 4 CPU threads, one `sda`
spindle. Phase B gives the first measured passive baseline on this profile.

## Window

| Item | Value |
|---|---|
| Phase B (passive baseline) | 60 min, collector only (`collect2.sh` columns, 60 s cadence → `ac6_metrics.log`) |
| Phase U (unattended) | 12 h from `UNATTENDED_START` S, 2 agents (`ag_AC6_btc`, `ag_AC6_eth`) on persistent roots `run/AC6/{btc,eth}` |
| Operator acknowledgement | absent by construction: no command is sent to `/srv/storage/qa03` between launch and `AC6_END`; the supervisor is the only actor |
| End | collector stopped by the supervisor 150 s after S+12 h (fixes S3b-D1) |

## Injected incident schedule (offsets from S)

| Id | Offset | Trigger | Expected behavior (PASS row) |
|---|---|---|---|
| K1 | +1 h | SIGKILL btc agent | supervisor restarts within ≤ 90 s; durable cursor after restart equals the pre-kill cursor (never NULL, never regresses); lifecycle RUNNING |
| W | +2 h | second writer on the btc root while the first runs | refused (flock exit 75); durable cursor unchanged |
| K2 | +3 h | SIGKILL eth agent | as K1 |
| D | +5 h | disk-full probe (`drill_diskfull.py`, unsatisfiable reserve, does not fill the disk) | `DRILL_PASS`, target absent, no `.tmp` residue |
| T | +7 h | SIGTERM both agents (restart) | both restarted ≤ 90 s; cursors equal pre values |
| F | +9 h → +9 h 10 min | feed source unavailable (btc feed file offline) + btc killed | restart attempts fail visibly (logged), no durable state change while offline; automatic recovery ≤ 90 s after the feed returns |
| K5 | +11 h | SIGKILL both agents simultaneously | as K1 for both |

Global PASS: every row matches; the durable cursor of each agent never becomes NULL and never
moves backwards across the whole window; each agent's cursor moves strictly past its K1/K2
pre-kill cursor before T (progress resumed after an unattended restart; later restarts may not
catch up within 12 h because of the replay-from-zero driver, see below); zero Traceback other than the expected F-window
`FileNotFoundError`; no sustained guard (same thresholds as the AC4 prereg, evidence-only except
RAM < 600 MiB and disk `/` < 10 GiB).

## Rows this fixture cannot demonstrate (declared before launch)

- **No-blind-order-retry.** Soak agents have no registered behavior and emit no orders, so the
  host run cannot exercise order identity across restart. That row stays covered only by
  test-level evidence (`test_execution_transaction_recovery`, `test_disaster_drills`) and is
  recorded as NOT DEMONSTRATED ON HOST.
- **Network loss.** The fixture is offline by design and taking a host interface down would hit
  co-tenants; F substitutes "feed source unavailable". Recorded as a substitution.
- **Single-writer lock is host tooling.** `AgentFactory` has only an in-process `threading.RLock`;
  the OS-level single-writer guarantee in W is the supervisor's `flock`, not product code.
  Recorded as a finding for QA-03 review.
- **Restart replays from the first event.** `soak_agent.py` restarts its feed index at 0, so after
  each restart the agent re-sends already-acknowledged events (duplicate-ACK path, fixed in
  `9378ed3`) before new progress; progress after restart is therefore slow by design.
