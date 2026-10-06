# Handoff — GAP-3.5 Slice-3 (J6-8, J6-9, J6-10)

Branch: `dev`. No git add/commit/push performed. No forbidden paths touched
(GAP-REGISTER.md, sprint-manifest.json, dashboard.pen, main, .github/workflows,
portfolio/allocation.py, execution/oms.py).

## New source files (pure versioned policy evaluation, Risk Policy v1.1)

- `src/indodax_lab/risk/agent_drawdown_policy.py` (J6-8, policy `risk-agent-drawdown/1.1.0`):
  allowance IDR 30000 (`exceeds_allowance`, strict `>`), rolling-30 diagnostic
  (net expectancy, observed vs modelled slippage totals, calibration hit-rate),
  slippage >2x model → `SLIPPAGE_ABOVE_2X_MODEL` review flag (no auto action),
  auto return-to-shadow iff 2 consecutive negative months AND complete-window
  negative rolling-30 expectancy, full retirement always approval-gated
  (`request_full_retirement` raises `APPROVAL_REQUIRED` without ref).
- `src/indodax_lab/control/feed_health.py` (J6-9, `risk-feed-health/1.1.0`):
  feed age >120 s → UNKNOWN; UNKNOWN >30 min → CRITICAL `UnknownIncident`
  carrying `default_escalation_policy()` which IS `EscalationPolicy()` defaults
  (CRITICAL, 10 min, ≤3 — reused, not duplicated); `HeartbeatMonitor` fails on
  3 consecutive misses; `ACK_OPENS_GATES is False` documents handle_ack semantics.
- `src/indodax_lab/operations/capacity_launch_policy.py` (J6-10, `risk-ops-launch/1.1.0`):
  `evaluate_mount` with warn 80% (`DISK_WARN_80_PCT`), no-new-entry 90%
  (`DISK_NO_NEW_ENTRY_90_PCT`), 5 GiB absolute floor (`DISK_MIN_FREE_5GIB`);
  staged-launch gates as versioned data (`staged-launch/1.1.0`, 3 phases) +
  `evaluate_staged_phase` (p1: ≥30d+≥30 trades+0 Critical; p2: +30d & dd<50000
  strict; p3: totals ≥90d & ≥100 trades). No changes to `staging.py` (transfer
  staging) or `recovery.py` (callers supply numbers).

## Tests (temp data only, no files/DB)

- `tests/unit/lab/risk/test_agent_drawdown_policy.py` (17 tests)
- `tests/unit/lab/control/test_feed_health.py` (7 tests)
- `tests/unit/lab/operations/test_capacity_launch_policy.py` (8 tests)

## Evidence

- RED: new tests collected against not-yet-existing modules (import errors);
  modules created → GREEN.
- New suites: 32 passed (`ML` conda env, `PYTHONPATH=src`; system python lacks
  yaml/pandas — pre-existing env gap, recorded).
- Related suites (risk + incident_escalation + operations): 135 passed.
- `ruff check` clean; `ruff format` applied to 2 source files; re-ran GREEN.

## Findings / follow-ups

- No 30000/expectancy/2-month/slippage-2x thresholds existed before; nothing
  retired from lifecycle.py/agents.py — new modules are additive. Wiring
  return-to-shadow into `paper/agents.py` lifecycle and mount numbers from
  `recovery.py` into `evaluate_mount` is deferred to the owning slices.
- Full retirement approval is enforcement-by-API (`approval_ref` required);
  durable retirement rows remain owned by lifecycle/agents stores.
